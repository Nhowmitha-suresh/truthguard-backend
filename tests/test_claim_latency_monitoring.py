"""Tests for per-claim LLM latency and execution time monitoring."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.config import Settings, get_settings
from app.database.base import Base
from app.database.models.claim import ExtractedClaim
from app.database.models.document import Document, DocumentChunk, DocumentVersion
from app.database.models.evidence import EvidenceRecord
from app.database.session import create_engine_for_url, create_session_factory
from app.exceptions import LLMClientError
from app.llm.gemini_client import GeminiLLMClient
from app.schemas.enums import DocumentType, ExtractionMethod
from app.services.claim_extraction import (
    extract_and_persist_document_claims,
    extract_claims_from_evidence,
    list_claims_paginated,
)


class _TimedFakeModels:
    def __init__(
        self,
        delay_s: float = 0.03,
        fail_first: int = 0,
        raise_exc: Exception | None = None,
    ):
        self.delay_s = delay_s
        self.fail_first = fail_first
        self.raise_exc = raise_exc
        self.calls = 0

    def generate_content(self, *, model: str, contents: str, config: object):
        self.calls += 1
        time.sleep(self.delay_s)
        if self.raise_exc is not None:
            raise self.raise_exc
        if self.calls <= self.fail_first:
            return SimpleNamespace(text="not-json")
        payload = {
            "proposals": [
                {
                    "subject": "Employees",
                    "predicate": "in_office_days",
                    "value": "4",
                    "unit": "days_per_week",
                    "entity": "Employees",
                    "attribute": "in_office_days",
                    "valid_from": "2026-08-10",
                    "valid_to": None,
                    "supporting_text": "All full-time employees must work on-site 4 days per week.",
                    "confidence": 0.92,
                }
            ]
        }
        return SimpleNamespace(text=json.dumps(payload))


def _make_fake_genai_client(models_obj: _TimedFakeModels) -> SimpleNamespace:
    return SimpleNamespace(models=models_obj)


def test_gemini_client_measures_actual_latency_and_retries() -> None:
    models = _TimedFakeModels(delay_s=0.03, fail_first=1)
    client = GeminiLLMClient(
        api_key="test-key",
        model="gemini-3.5-flash-lite",
        max_retries=2,
        retry_backoff_seconds=0.0,
        genai_client=_make_fake_genai_client(models),
    )
    resp = client.propose_claims(
        "All full-time employees must work on-site 4 days per week.",
        {"document_id": "d1", "version_id": "v1"},
    )
    assert len(resp.proposals) == 1
    metrics = client.get_last_call_metrics()
    assert metrics is not None
    assert metrics["model_name"] == "gemini-3.5-flash-lite"
    assert metrics["status"] == "SUCCESS"
    assert metrics["retry_count"] == 1
    assert metrics["llm_latency_ms"] >= 45


def test_gemini_client_timeout_and_failure_do_not_report_success_latency() -> None:
    timeout_client = GeminiLLMClient(
        api_key="test-key",
        model="gemini-3.5-flash-lite",
        max_retries=1,
        retry_backoff_seconds=0.0,
        genai_client=_make_fake_genai_client(
            _TimedFakeModels(delay_s=0.01, raise_exc=TimeoutError("request timed out"))
        ),
    )
    with pytest.raises(LLMClientError) as exc_info:
        timeout_client.propose_claims("Policy text.", {})
    assert exc_info.value.details["status"] == "TIMEOUT"
    assert exc_info.value.details["retry_count"] == 1
    metrics = timeout_client.get_last_call_metrics()
    assert metrics is not None
    assert metrics["status"] == "TIMEOUT"
    assert metrics["llm_latency_ms"] is None


def test_concurrent_gemini_calls_keep_thread_local_metrics_isolated() -> None:
    class _PerThreadModels:
        def generate_content(self, *, model: str, contents: str, config: object):
            delay = 0.05 if "slow" in contents else 0.01
            time.sleep(delay)
            return SimpleNamespace(text=json.dumps({"proposals": []}))

    client = GeminiLLMClient(
        api_key="test-key",
        model="gemini-3.5-flash-lite",
        max_retries=0,
        max_concurrency=4,
        genai_client=SimpleNamespace(models=_PerThreadModels()),
    )

    def _run_call(tag: str) -> int:
        client.propose_claims(f"Passage {tag}", {})
        m = client.get_last_call_metrics()
        assert m is not None
        return int(m["llm_latency_ms"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_slow = pool.submit(_run_call, "slow")
        f_fast = pool.submit(_run_call, "fast")
        slow_ms = f_slow.result()
        fast_ms = f_fast.result()

    assert slow_ms >= 40
    assert fast_ms < slow_ms


def test_claim_extraction_persists_metrics_and_handles_legacy_claims(tmp_path: Path) -> None:
    db_path = tmp_path / "latency_test.db"
    settings = Settings(
        APP_ENV="testing",
        AUTH_REQUIRED=False,
        DATABASE_URL=f"sqlite:///{db_path.as_posix()}",
    )
    get_settings.cache_clear()
    engine = create_engine_for_url(settings.DATABASE_URL)
    session_local = create_session_factory(engine)
    Base.metadata.create_all(engine)

    with session_local() as db:
        doc_id = str(uuid4())
        ver_id = str(uuid4())
        chk_id = str(uuid4())
        ev_id = str(uuid4())
        legacy_id = str(uuid4())
        doc = Document(
            document_id=doc_id,
            filename="policy.txt",
            file_format="txt",
            file_size_bytes=120,
            sha256="a" * 64,
            document_type=DocumentType.ORIGINAL_POLICY.value,
            classification_confidence=0.9,
            classification_method="RULE",
            classification_evidence_span="policy",
            authority_rank=50,
            status="COMPLETED",
        )
        ver = DocumentVersion(
            version_id=ver_id,
            document_id=doc.document_id,
            version_label="v1.0",
        )
        chk = DocumentChunk(
            chunk_id=chk_id,
            document_id=doc.document_id,
            version_id=ver.version_id,
            filename="policy.txt",
            page_number=1,
            char_start=0,
            char_end=59,
            text="All full-time employees must work on-site 4 days per week.",
        )
        ev = EvidenceRecord(
            evidence_id=ev_id,
            document_id=doc.document_id,
            version_id=ver.version_id,
            chunk_id=chk_id,
            evidence_text="All full-time employees must work on-site 4 days per week.",
            evidence_sha256="c" * 64,
            evidence_category="POLICY_STATEMENT",
            page_number=1,
            start_offset=0,
            end_offset=59,
            extraction_method=ExtractionMethod.RULE_BASED.value,
            confidence_score=0.9,
        )
        # Legacy claim without execution_metrics
        legacy = ExtractedClaim(
            claim_id=legacy_id,
            document_id=doc.document_id,
            document_version_id=ver.version_id,
            evidence_id=ev.evidence_id,
            subject="Legacy Policy",
            predicate="rule",
            object_value="3 days",
            claim_text="Legacy text",
            claim_sha256="b" * 64,
            claim_type="POLICY_FACT",
            confidence=0.8,
            extraction_method=ExtractionMethod.RULE_BASED.value,
            claim_metadata={},
        )
        db.add_all([doc, ver, chk, ev, legacy])
        db.commit()

        fake_client = GeminiLLMClient(
            api_key="test-key",
            model="gemini-3.5-flash-lite",
            max_retries=0,
            genai_client=_make_fake_genai_client(_TimedFakeModels(delay_s=0.02)),
        )
        result = extract_and_persist_document_claims(
            db, doc.document_id, llm_client=fake_client, use_llm=True
        )
        assert result.saved_count >= 1
        assert result.performance_summary is not None
        assert result.performance_summary.wall_clock_duration_ms is not None
        assert result.performance_summary.avg_llm_latency_ms is not None

        for item in result.items:
            assert item.execution_metrics is not None
            assert item.execution_metrics.model_name == "gemini-3.5-flash-lite"
            assert item.execution_metrics.status == "SUCCESS"
            assert item.execution_metrics.llm_latency_ms is not None
            assert item.execution_metrics.claim_processing_time_ms is not None
            assert (
                item.execution_metrics.claim_processing_time_ms
                >= item.execution_metrics.llm_latency_ms
            )

        listed = list_claims_paginated(db, document_id=doc.document_id, limit=20)
        legacy_items = [i for i in listed.items if str(i.claim_id) == legacy_id]
        assert len(legacy_items) == 1
        assert legacy_items[0].execution_metrics is None

    # Failed LLM call during extraction records FAILED and llm_latency_ms=None
    fail_client = GeminiLLMClient(
        api_key="test-key",
        model="gemini-3.5-flash-lite",
        max_retries=0,
        genai_client=_make_fake_genai_client(
            _TimedFakeModels(delay_s=0.01, raise_exc=RuntimeError("boom"))
        ),
    )
    cands, ignored = extract_claims_from_evidence(ev, llm_client=fail_client, use_llm=True)
    assert not ignored
    assert len(cands) >= 1
    assert cands[0].metadata["execution_metrics"]["status"] == "FAILED"
    assert cands[0].metadata["execution_metrics"]["llm_latency_ms"] is None
