"""Tests for Google Gemini Flash integration across LLM factory, reasoning, and Q&A."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from google.genai import errors as genai_errors
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.database.base import Base
from app.database.session import get_db
from app.exceptions import LLMClientError
from app.llm.deterministic_client import DeterministicLLMClient
from app.llm.factory import create_llm_client
from app.llm.gemini_client import GeminiLLMClient
from app.llm.live_client import LiveQwenLLMClient
from app.main import create_app
from app.schemas.enums import ExecutionMode, VerificationDecision


class _FakeGeminiModels:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[dict] = []

    def generate_content(self, *, model: str, contents: str, config) -> SimpleNamespace:
        self.calls.append({"model": model, "contents": contents, "config": config})
        return self._handler(model=model, contents=contents, config=config)


class _FakeGeminiSDKClient:
    def __init__(self, handler) -> None:
        self.models = _FakeGeminiModels(handler)


def _make_isolated_app(tmp_path: Path, **overrides):
    tmp_path.mkdir(parents=True, exist_ok=True)
    cfg = Settings(
        APP_ENV="testing",
        AUTH_REQUIRED=False,
        DATABASE_URL=f"sqlite:///{tmp_path / 'gemini_test.db'}",
        CHROMA_PERSIST_DIR=tmp_path / "chroma",
        GRAPH_PERSIST_PATH=tmp_path / "processed" / "knowledge_graph.json",
        UPLOAD_DIR=tmp_path / "uploads",
        PROCESSED_DIR=tmp_path / "processed",
        REPORTS_DIR=tmp_path / "processed" / "reports",
        AI_LAB_DIR=tmp_path / "ai_lab",
        EMBEDDER_INIT_TIMEOUT_SECONDS=90.0,
        **overrides,
    )
    engine = create_engine(
        cfg.DATABASE_URL,
        connect_args={"check_same_thread": False, "timeout": 15.0},
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_connection, _record):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    session_local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _override_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app = create_app(cfg)
    app.dependency_overrides[get_db] = _override_db
    return cfg, engine, session_local, app


def test_factory_selects_gemini_live_qwen_or_deterministic(tmp_path: Path) -> None:
    det_cfg = Settings(APP_ENV="testing", LLM_MODE="deterministic", GEMINI_API_KEY="test-key")
    assert isinstance(create_llm_client(det_cfg), DeterministicLLMClient)

    gemini_cfg = Settings(
        APP_ENV="testing",
        LLM_MODE="live",
        LLM_PROVIDER="auto",
        GEMINI_API_KEY="test-gemini-key",
    )
    client = create_llm_client(gemini_cfg)
    assert isinstance(client, GeminiLLMClient)
    assert client.mode is ExecutionMode.LIVE_LLM
    assert client.model_name == "gemini-3.5-flash-lite"
    assert client.model_name == gemini_cfg.GEMINI_MODEL

    qwen_cfg = Settings(
        APP_ENV="testing",
        LLM_MODE="live",
        LLM_PROVIDER="openai",
        LLM_BASE_URL="http://localhost:11434/v1",
        LLM_MODEL="qwen3:8b",
    )
    assert isinstance(create_llm_client(qwen_cfg), LiveQwenLLMClient)

    missing_key_cfg = Settings(
        APP_ENV="testing",
        LLM_MODE="live",
        LLM_PROVIDER="gemini",
        GEMINI_API_KEY="",
    )
    with pytest.raises(LLMClientError) as exc_info:
        create_llm_client(missing_key_cfg)
    assert "GEMINI_API_KEY" in exc_info.value.message


def test_gemini_client_error_handling_never_leaks_api_key() -> None:
    secret_key = "AIzaSySecretKeyNeverExpose12345"

    def _raise_401(**_kwargs):
        raise genai_errors.APIError(
            401,
            {"error": {"message": f"API key not valid: {secret_key}"}},
        )

    bad_key_client = GeminiLLMClient(
        api_key=secret_key,
        model="gemini-3.5-flash-lite",
        max_retries=2,
        retry_backoff_seconds=0.0,
        genai_client=_FakeGeminiSDKClient(_raise_401),
    )
    with pytest.raises(LLMClientError) as exc_info:
        bad_key_client.generate_explanation(
            "What is the cap?",
            VerificationDecision.VERIFIED,
            {"quote": "USD 220"},
        )
    assert exc_info.value.details["error_category"] == "invalid_api_key"
    assert secret_key not in exc_info.value.message
    assert secret_key not in str(exc_info.value.details)
    assert len(bad_key_client._external_client.models.calls) == 1  # No retry on 401

    def _raise_timeout(**_kwargs):
        raise TimeoutError("Gemini request timed out")

    timeout_client = GeminiLLMClient(
        api_key=secret_key,
        model="gemini-3.5-flash-lite",
        max_retries=1,
        retry_backoff_seconds=0.0,
        genai_client=_FakeGeminiSDKClient(_raise_timeout),
    )
    with pytest.raises(LLMClientError) as timeout_exc:
        timeout_client.generate_explanation(
            "What is the cap?",
            VerificationDecision.VERIFIED,
            {"quote": "USD 220"},
        )
    assert timeout_exc.value.details["error_category"] == "timeout"
    assert len(timeout_client._external_client.models.calls) == 2


def test_reasoning_endpoint_invokes_gemini_with_retrieved_evidence_and_preserves_safety(
    tmp_path: Path,
) -> None:
    _, engine, session_local, app = _make_isolated_app(
        tmp_path,
        LLM_MODE="live",
        LLM_PROVIDER="gemini",
        GEMINI_API_KEY="mock-gemini-key",
        GEMINI_MODEL="gemini-3.5-flash-lite",
    )
    sdk_calls: list[dict] = []

    def _mock_generate_content(*, model: str, contents: str, config) -> SimpleNamespace:
        sdk_calls.append({"model": model, "contents": contents, "config": config})
        if '{"proposals"' in contents:
            return SimpleNamespace(text=json.dumps({"proposals": []}))
        if '{"explanation"' in contents:
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "explanation": (
                            "Based on temp_travel.txt, overnight hotel reimbursement cap is "
                            "USD 220 per night."
                        )
                    }
                )
            )
        # Extract one real evidence_id from the context prompt, plus try injecting a fake one
        import re

        ev_ids = re.findall(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
            contents,
        )
        real_ev_id = ev_ids[-1] if ev_ids else "00000000-0000-0000-0000-000000000001"
        payload = {
            "proposed_classification": "SUPPORTED",
            "summary": "Gemini confirmed overnight hotel reimbursement cap is USD 220 per night.",
            "semantic_interpretation": {
                "core_meaning": "Overnight hotel cap is USD 220 per night.",
                "modality": "permission",
                "scope_and_applicability": "Employees traveling overnight",
                "conditions_or_exceptions": [],
                "negation_or_reversal_detected": False,
                "quantitative_terms": ["USD 220"],
                "paraphrase_equivalences": [],
                "clause_references": ["Section 2.1"],
            },
            "evidence_relations": [
                {
                    "evidence_id": real_ev_id,
                    "stance": "SUPPORTING",
                    "directness": "DIRECT",
                    "relevance_explanation": "Directly states USD 220 hotel cap.",
                },
                {
                    "evidence_id": "99999999-9999-9999-9999-999999999999",
                    "stance": "SUPPORTING",
                    "directness": "DIRECT",
                    "relevance_explanation": "Hallucinated citation should be dropped.",
                },
            ],
            "supporting_evidence_ids": [real_ev_id],
            "contradicting_evidence_ids": [],
            "missing_information": [],
            "ambiguities_or_conflicts": [],
            "limitations": [],
            "temporal_assessment": "Effective 2025-01-01.",
            "authority_assessment": "Original policy authority rank 50.",
            "recommended_interpretation": "Overnight hotel cap is USD 220 per night.",
            "raw_llm_confidence": 0.91,
            "recommend_abstain": False,
            "recommend_human_review": False,
        }
        return SimpleNamespace(text=f"```json\n{json.dumps(payload)}\n```")

    fake_sdk = _FakeGeminiSDKClient(_mock_generate_content)
    try:
        with patch("app.llm.gemini_client.genai.Client", return_value=fake_sdk):
            with TestClient(app) as client:
                app.state.session_factory = session_local
                policy_bytes = (
                    b"GLOBAL TRAVEL POLICY | Document ID: POL-TRV-01 | "
                    b"Effective: 2025-01-01 | Authority: ORIGINAL_POLICY\n"
                    b"Approved by Governance Board on 2025-01-01.\n"
                    b"Section 2.1 Hotel Ceiling: Overnight hotel reimbursement cap is USD 220 "
                    b"per night.\n"
                )
                up = client.post(
                    "/api/v1/documents/upload",
                    files=[("files", ("travel.txt", policy_bytes, "text/plain"))],
                )
                assert up.status_code == 200, up.text
                doc_id = up.json()["items"][0]["document_id"]

                wf = client.post(
                    f"/api/v1/workflows/documents/{doc_id}/process?async_mode=false",
                    json={},
                )
                assert wf.status_code == 200, wf.text

                # 1. Grounded supported reasoning invokes Gemini with retrieved evidence
                res = client.post(
                    "/api/v1/reasoning/run",
                    json={
                        "query": "Overnight hotel reimbursement cap is USD 220 per night",
                        "document_ids": [doc_id],
                        "as_of_date": "2025-06-01",
                    },
                )
                assert res.status_code == 200, res.text
                body = res.json()
                assert body["execution_mode"] == "live"
                assert body["model_name"] == "gemini-3.5-flash-lite"
                reasoning_calls = [
                    c for c in sdk_calls if "proposed_classification" in c["contents"]
                ]
                assert len(reasoning_calls) >= 1
                assert "USD 220" in reasoning_calls[-1]["contents"]
                assert "<UNTRUSTED_DOCUMENT_PASSAGE" in reasoning_calls[-1]["contents"]
                # Hallucinated UUID must be rejected
                assert any(
                    "99999999-9999-9999-9999-999999999999" in lim
                    for lim in body["explanation"]["identified_limitations"]
                )

                # 2. Unsupported claim still blocked by deterministic safety policy even though
                # mock Gemini tried to propose SUPPORTED
                res_unsupported = client.post(
                    "/api/v1/reasoning/run",
                    json={
                        "query": "Employees receive a free helicopter commute stipend of USD 5000",
                        "document_ids": [doc_id],
                        "as_of_date": "2025-06-01",
                    },
                )
                assert res_unsupported.status_code == 200, res_unsupported.text
                u_body = res_unsupported.json()
                assert u_body["classification"] != "SUPPORTED"
                assert u_body["safety_override_applied"] is True
                assert u_body["abstained"] is True

                # 3. Temp session /ask invokes Gemini synthesis with retrieved quotes
                sess = client.post("/api/v1/temp-sessions", json={"title": "Gemini Q&A"}).json()
                sid = sess["session_id"]
                up_tmp = client.post(
                    f"/api/v1/temp-sessions/{sid}/upload",
                    files=[("files", ("temp_travel.txt", policy_bytes, "text/plain"))],
                )
                assert up_tmp.status_code == 200, up_tmp.text
                ask_resp = client.post(
                    f"/api/v1/temp-sessions/{sid}/ask",
                    json={
                        "question": "What is the overnight hotel reimbursement cap?",
                        "as_of_date": "2025-06-01",
                    },
                )
                assert ask_resp.status_code == 200, ask_resp.text
                ask_data = ask_resp.json()
                assert ask_data["classification"] == "SUPPORTED"
                assert len(sdk_calls) >= 3
                assert "USD 220" in sdk_calls[-1]["contents"]
                assert any(
                    "gemini-3.5-flash-lite" in step["stage"] for step in ask_data["reasoning_trace"]
                )
    finally:
        engine.dispose()


def test_reasoning_falls_back_cleanly_on_gemini_failure(tmp_path: Path) -> None:
    _, engine, session_local, app = _make_isolated_app(
        tmp_path,
        LLM_MODE="live",
        LLM_PROVIDER="gemini",
        GEMINI_API_KEY="mock-gemini-key",
        GEMINI_MODEL="gemini-3.5-flash-lite",
        LLM_MAX_RETRIES=0,
    )

    def _raise_quota(**_kwargs):
        raise genai_errors.APIError(429, {"error": {"message": "Quota exceeded"}})

    fake_sdk = _FakeGeminiSDKClient(_raise_quota)
    try:
        with patch("app.llm.gemini_client.genai.Client", return_value=fake_sdk):
            with TestClient(app) as client:
                app.state.session_factory = session_local
                policy_bytes = (
                    b"GLOBAL TRAVEL POLICY | Document ID: POL-TRV-01 | "
                    b"Effective: 2025-01-01 | Authority: ORIGINAL_POLICY\n"
                    b"Approved by Governance Board on 2025-01-01.\n"
                    b"Section 2.1 Hotel Ceiling: Overnight hotel reimbursement cap is USD 220 "
                    b"per night.\n"
                )
                up = client.post(
                    "/api/v1/documents/upload",
                    files=[("files", ("travel.txt", policy_bytes, "text/plain"))],
                )
                doc_id = up.json()["items"][0]["document_id"]
                client.post(
                    f"/api/v1/workflows/documents/{doc_id}/process?async_mode=false",
                    json={},
                )

                res = client.post(
                    "/api/v1/reasoning/run",
                    json={
                        "query": "Overnight hotel reimbursement cap is USD 220 per night",
                        "document_ids": [doc_id],
                        "as_of_date": "2025-06-01",
                    },
                )
                assert res.status_code == 200, res.text
                data = res.json()
                assert data["error_details"]["provider_fallback"] is True
                assert data["error_details"]["error_type"] == "LLMClientError"
                assert "Quota exceeded" in data["error_details"]["message"]
    finally:
        engine.dispose()


def _has_live_gemini_key() -> bool:
    return bool(Settings().GEMINI_API_KEY.strip())


@pytest.mark.skipif(
    not _has_live_gemini_key(),
    reason="Live GEMINI_API_KEY not configured in environment or .env.",
)
def test_live_gemini_smoke_if_key_configured() -> None:
    cfg = Settings()
    client = GeminiLLMClient(
        api_key=cfg.GEMINI_API_KEY,
        model=cfg.GEMINI_MODEL or "gemini-3.5-flash-lite",
        timeout=30.0,
    )
    draft = client.generate_explanation(
        "What is the hotel cap?",
        VerificationDecision.VERIFIED,
        {"filename": "travel_policy.txt", "quote": "Overnight hotel cap is USD 220 per night."},
    )
    assert "220" in draft.explanation
