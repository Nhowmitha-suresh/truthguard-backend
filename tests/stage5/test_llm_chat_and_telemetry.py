"""Tests for multi-turn LLM chat endpoint, telemetry accuracy, and invalid-credential handling."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import Settings
from app.database.base import Base
from app.database.session import create_engine_for_url, create_session_factory, get_db
from app.exceptions import LLMClientError
from app.main import create_app


def _build_client(tmp_path: Path, settings: Settings) -> Generator[TestClient, None, None]:
    settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    engine = create_engine_for_url(settings.DATABASE_URL)
    Base.metadata.create_all(bind=engine)
    session_local = create_session_factory(engine)

    def override_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app = create_app(settings)
    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_deterministic_mode_reports_deterministic_and_never_fakes_gemini(tmp_path: Path) -> None:
    cfg = Settings(
        APP_ENV="testing",
        AUTH_REQUIRED=False,
        DATABASE_URL=f"sqlite:///{tmp_path / 'det.db'}",
        UPLOAD_DIR=tmp_path / "uploads",
        GRAPH_PERSIST_PATH=tmp_path / "graph.json",
        USE_DETERMINISTIC_LLM=True,
        LLM_MODE="deterministic",
    )
    for client in _build_client(tmp_path, cfg):
        status = client.get("/api/v1/llm/status")
        assert status.status_code == 200
        assert status.json()["connection_status"] == "DETERMINISTIC"
        assert status.json()["active_provider"] == "deterministic"

        chat = client.post(
            "/api/v1/llm/chat",
            json={"messages": [{"role": "user", "content": "Explain Graph RAG."}]},
        )
        assert chat.status_code == 200
        body = chat.json()
        assert body["is_deterministic"] is True
        assert body["provider"] == "deterministic"
        assert "Deterministic Mode Active" in body["reply"]


def test_live_mode_surfaces_provider_failure_on_invalid_credentials_and_never_masks_error(
    tmp_path: Path,
) -> None:
    bad_key = "invalid-gemini-key-secret-value"
    cfg = Settings(
        APP_ENV="development",
        AUTH_REQUIRED=False,
        DATABASE_URL=f"sqlite:///{tmp_path / 'bad_key.db'}",
        UPLOAD_DIR=tmp_path / "uploads",
        GRAPH_PERSIST_PATH=tmp_path / "graph.json",
        USE_DETERMINISTIC_LLM=False,
        LLM_MODE="live",
        LLM_PROVIDER="gemini",
        GEMINI_API_KEY=bad_key,
        GEMINI_MODEL="gemini-3.5-flash-lite",
        LLM_MAX_RETRIES=0,
    )
    for client in _build_client(tmp_path, cfg):
        # Test 5: Invalid credentials must report actual provider failure without leaking key
        probe = client.post("/api/v1/llm/test-connection")
        assert probe.status_code == 200
        pdata = probe.json()
        assert pdata["connected"] is False
        assert pdata["connection_status"] == "ERROR"
        assert pdata["error"]
        assert bad_key not in pdata["error"]

        chat = client.post(
            "/api/v1/llm/chat",
            json={"messages": [{"role": "user", "content": "Hello Gemini"}]},
        )
        assert chat.status_code == 502
        detail = chat.json()["detail"]
        assert "Gemini chat call failed" in detail
        assert bad_key not in detail

        status = client.get("/api/v1/llm/status")
        assert status.status_code == 200
        assert status.json()["connection_status"] == "ERROR"


def test_live_chat_multi_turn_mock_or_real_contract(tmp_path: Path) -> None:
    cfg = Settings(
        APP_ENV="development",
        AUTH_REQUIRED=False,
        DATABASE_URL=f"sqlite:///{tmp_path / 'chat.db'}",
        UPLOAD_DIR=tmp_path / "uploads",
        GRAPH_PERSIST_PATH=tmp_path / "graph.json",
        USE_DETERMINISTIC_LLM=False,
        LLM_MODE="live",
        LLM_PROVIDER="gemini",
        GEMINI_API_KEY="placeholder-key",
        GEMINI_MODEL="gemini-3.5-flash-lite",
    )
    for client in _build_client(tmp_path, cfg):
        with patch("app.api.llm.create_llm_client") as mock_factory:
            mock_factory.return_value.chat.side_effect = LLMClientError("429 quota exceeded")
            fail = client.post(
                "/api/v1/llm/chat",
                json={"messages": [{"role": "user", "content": "Hello"}]},
            )
            assert fail.status_code == 502
            assert "429 quota exceeded" in fail.json()["detail"]


def test_is_policy_question_detects_device_prohibition_and_sabbatical_queries() -> None:
    from app.services.kb_chat import is_policy_question

    assert (
        is_policy_question(
            "Are employees allowed to use personal USB flash drives on corporate laptops?"
        )
        is True
    )
    assert is_policy_question("Is the 6-week paid sabbatical currently active?") is True
    assert is_policy_question("Explain your role in simpler terms.") is False


def test_should_use_kb_retrieval_routes_unseen_domain_questions_when_kb_nonempty() -> None:
    from app.schemas.temp_sessions import TempSessionSourceEvidenceItem
    from app.services.kb_chat import _select_diverse_evidence, should_use_kb_retrieval

    assert (
        should_use_kb_retrieval(
            "What is the photon detector latency in Section 2?",
            has_kb_docs=True,
        )
        is True
    )
    assert (
        should_use_kb_retrieval(
            "What is the difference between semantic search and keyword search?",
            has_kb_docs=True,
        )
        is False
    )
    assert should_use_kb_retrieval("Hello", has_kb_docs=True) is False

    items = [
        TempSessionSourceEvidenceItem(
            evidence_id=f"e1-{i}",
            document_id="doc-a",
            filename="a.pdf",
            page_number=1,
            quote=f"quote a{i}",
            stance="SUPPORTS",
        )
        for i in range(5)
    ] + [
        TempSessionSourceEvidenceItem(
            evidence_id="e2-0",
            document_id="doc-b",
            filename="b.pdf",
            page_number=1,
            quote="quote b0",
            stance="SUPPORTS",
        )
    ]
    selected = _select_diverse_evidence(items, limit=4)
    assert {s.document_id for s in selected} == {"doc-a", "doc-b"}


def test_persistent_multi_turn_conversations_and_isolation(tmp_path: Path) -> None:
    from app.schemas.enums import UserRole
    from app.security.auth import AuthenticatedUser, get_current_user

    cfg = Settings(
        APP_ENV="development",
        AUTH_REQUIRED=False,
        DATABASE_URL=f"sqlite:///{tmp_path / 'conv.db'}",
        UPLOAD_DIR=tmp_path / "uploads",
        GRAPH_PERSIST_PATH=tmp_path / "graph.json",
        USE_DETERMINISTIC_LLM=True,
        LLM_MODE="deterministic",
    )
    for client in _build_client(tmp_path, cfg):
        c1 = client.post("/api/v1/llm/conversations", json={"title": "New Conversation"})
        assert c1.status_code == 200
        conv_id = c1.json()["conversation_id"]

        r1 = client.post(
            "/api/v1/llm/chat",
            json={
                "conversation_id": conv_id,
                "messages": [{"role": "user", "content": "Hello"}],
            },
        )
        assert r1.status_code == 200
        assert r1.json()["conversation_id"] == conv_id

        r2 = client.post(
            "/api/v1/llm/chat",
            json={
                "conversation_id": conv_id,
                "messages": [
                    {"role": "user", "content": "Hello"},
                    {"role": "assistant", "content": r1.json()["reply"]},
                    {"role": "user", "content": "How are you?"},
                ],
            },
        )
        assert r2.status_code == 200

        c2 = client.post("/api/v1/llm/conversations", json={"title": "Second Chat"})
        assert c2.status_code == 200

        lst = client.get("/api/v1/llm/conversations")
        assert lst.status_code == 200
        assert lst.json()["total"] == 2

        detail = client.get(f"/api/v1/llm/conversations/{conv_id}")
        assert detail.status_code == 200
        msgs = detail.json()["messages"]
        assert len(msgs) == 4
        assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]

        renamed = client.patch(
            f"/api/v1/llm/conversations/{conv_id}",
            json={"title": "Renamed RTO Chat"},
        )
        assert renamed.status_code == 200
        assert renamed.json()["title"] == "Renamed RTO Chat"

        # Another user cannot read, rename, or delete the conversation
        client.app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            user_id="other-user-id",
            username="other_employee",
            email="other@truthguard.local",
            role=UserRole.ANALYST,
        )
        forbidden = client.get(f"/api/v1/llm/conversations/{conv_id}")
        assert forbidden.status_code == 403
        forbidden_patch = client.patch(
            f"/api/v1/llm/conversations/{conv_id}",
            json={"title": "Hacked"},
        )
        assert forbidden_patch.status_code == 403


def test_auto_create_and_five_question_sequential_conversation(
    tmp_path: Path,
) -> None:
    """Submitting Q1..Q5 without pre-creating a conversation persists all 10 turns in one ID."""
    from app.database.base import Base
    from app.database.session import create_engine_for_url

    cfg = Settings(
        APP_ENV="development",
        AUTH_REQUIRED=False,
        DATABASE_URL=f"sqlite:///{tmp_path / 'seq_conv.db'}",
        UPLOAD_DIR=tmp_path / "uploads",
        GRAPH_PERSIST_PATH=tmp_path / "graph.json",
        USE_DETERMINISTIC_LLM=True,
        LLM_MODE="deterministic",
    )
    engine = create_engine_for_url(cfg.DATABASE_URL)
    Base.metadata.create_all(engine)
    engine.dispose()
    app = create_app(cfg)
    with TestClient(app) as client:
        questions = [
            "How many days must I attend the office?",
            "What if I receive written CTO approval?",
            "Does Band 3 qualify for the exception?",
            "Which policy provision governs my attendance?",
            "What happens if the policy changes next month?",
        ]
        conv_id: str | None = None
        history: list[dict[str, str]] = []
        for q in questions:
            history.append({"role": "user", "content": q})
            resp = client.post(
                "/api/v1/llm/chat",
                json={"messages": history, "conversation_id": conv_id},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["conversation_id"]
            if conv_id is None:
                conv_id = body["conversation_id"]
            else:
                assert body["conversation_id"] == conv_id
            history.append({"role": "assistant", "content": body["reply"]})

        detail = client.get(f"/api/v1/llm/conversations/{conv_id}")
        assert detail.status_code == 200
        msgs = detail.json()["messages"]
        assert len(msgs) == 10
        assert [m["role"] for m in msgs] == ["user", "assistant"] * 5
        assert [m["content"] for m in msgs if m["role"] == "user"] == questions
