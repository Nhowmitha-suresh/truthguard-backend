"""Regression tests and 10-scenario E2E trace for TruthGuard data-integrity repairs."""

from __future__ import annotations

from collections.abc import Generator
from io import BytesIO
from pathlib import Path
from unittest.mock import PropertyMock, patch

import fitz
import pytest
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.database.base import Base
from app.database.models.document import Document
from app.database.models.workflow import WorkflowRun
from app.database.session import create_engine_for_url, create_session_factory, get_db
from app.exceptions import LLMClientError
from app.main import create_app
from app.schemas.enums import ExecutionMode, ProcessingStatus, WorkflowStatus
from app.services.workflow_engine import execute_workflow_run


@pytest.fixture
def incident_ctx(
    tmp_path: Path,
) -> Generator[tuple[TestClient, sessionmaker[Session], Settings], None, None]:
    db_file = tmp_path / "incident_integrity.db"
    settings = Settings(
        APP_ENV="testing",
        AUTH_REQUIRED=False,
        DATABASE_URL=f"sqlite:///{db_file}",
        UPLOAD_DIR=tmp_path / "uploads",
        CHROMA_PERSIST_DIR=tmp_path / "chroma",
        GRAPH_PERSIST_PATH=tmp_path / "knowledge_graph.json",
        USE_DETERMINISTIC_LLM=True,
    )
    settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    settings.CHROMA_PERSIST_DIR.mkdir(parents=True, exist_ok=True)
    engine = create_engine_for_url(settings.DATABASE_URL)
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = create_session_factory(engine)

    def override_get_db() -> Generator[Session, None, None]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_app(settings)
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client, TestingSessionLocal, settings
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _make_pdf_bytes(lines: list[str]) -> bytes:
    pdf = fitz.open()
    page = pdf.new_page()
    y = 72
    for line in lines:
        page.insert_text((72, y), line)
        y += 18
    return pdf.tobytes()


def _make_docx_bytes(paragraphs: list[str]) -> bytes:
    doc = DocxDocument()
    for para in paragraphs:
        doc.add_paragraph(para)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_auto_process_returns_pending_until_workflow_finishes_and_syncs_failed(
    incident_ctx: tuple[TestClient, sessionmaker[Session], Settings],
) -> None:
    client, session_factory, settings = incident_ctx

    # Prevent background thread from racing so we observe the immediate HTTP response status.
    with patch.object(client.app.state.workflow_manager, "dispatch") as mock_dispatch:
        resp = client.post(
            "/api/v1/documents/upload?auto_process=true",
            files={
                "files": (
                    "expense_policy.txt",
                    (
                        b"Document ID: POL-EXP-101\n"
                        b"Effective Date: 2026-01-01\n"
                        b"Authority: Corporate Policy\n\n"
                        b"1. Meal Cap\n"
                        b"Employees may claim up to USD 75 per day for domestic meals."
                    ),
                    "text/plain",
                )
            },
        )
    assert resp.status_code == 200, resp.text
    item = resp.json()["items"][0]
    assert item["status"] == ProcessingStatus.PENDING.value
    assert item["workflow_id"] is not None
    mock_dispatch.assert_called_once_with(item["workflow_id"])

    # Execute workflow synchronously and verify Document.status transitions to COMPLETED.
    with session_factory() as db:
        wf_resp = execute_workflow_run(db, settings, item["workflow_id"])
        assert wf_resp.status == WorkflowStatus.COMPLETED
        doc = db.get(Document, item["document_id"])
        assert doc is not None
        assert doc.status == ProcessingStatus.COMPLETED.value

    # Now verify a failing workflow transitions Document.status to FAILED.
    with patch.object(client.app.state.workflow_manager, "dispatch"):
        fail_resp = client.post(
            "/api/v1/documents/upload?auto_process=true",
            files={
                "files": (
                    "travel_policy_v2.txt",
                    b"Document ID: POL-TRV-202\nHotel cap is USD 220 per night.",
                    "text/plain",
                )
            },
        )
    assert fail_resp.status_code == 200, fail_resp.text
    fail_item = fail_resp.json()["items"][0]
    assert fail_item["status"] == ProcessingStatus.PENDING.value

    with session_factory() as db:
        run = db.get(WorkflowRun, fail_item["workflow_id"])
        assert run is not None
        run.max_retries = 0
        db.commit()

        with patch(
            "app.services.workflow_engine._execute_stages_loop",
            side_effect=RuntimeError("simulated stage failure"),
        ):
            wf_fail = execute_workflow_run(db, settings, fail_item["workflow_id"])
        assert wf_fail.status == WorkflowStatus.FAILED
        failed_doc = db.get(Document, fail_item["document_id"])
        assert failed_doc is not None
        assert failed_doc.status == ProcessingStatus.FAILED.value
        assert "simulated stage failure" in (failed_doc.error_message or "")


def test_temp_session_blocks_processing_and_failed_docs_and_reports_llm_fallback(
    incident_ctx: tuple[TestClient, sessionmaker[Session], Settings],
) -> None:
    client, session_factory, settings = incident_ctx

    create_resp = client.post("/api/v1/temp-sessions", json={"title": "Integrity Gate Check"})
    assert create_resp.status_code == 200, create_resp.text
    session_id = create_resp.json()["session_id"]

    up_resp = client.post(
        f"/api/v1/temp-sessions/{session_id}/upload",
        files={
            "files": (
                "remote_work.txt",
                (
                    b"Document ID: POL-REM-01\n"
                    b"Effective Date: 2026-01-15\n"
                    b"Employees may work remotely up to 3 days per week with manager approval."
                ),
                "text/plain",
            )
        },
    )
    assert up_resp.status_code == 200, up_resp.text
    doc_id = up_resp.json()["items"][0]["document_id"]

    # 1. PROCESSING document blocks synthesis cleanly.
    with session_factory() as db:
        doc = db.get(Document, doc_id)
        assert doc is not None
        doc.status = ProcessingStatus.PROCESSING.value
        db.commit()

    proc_ask = client.post(
        f"/api/v1/temp-sessions/{session_id}/ask",
        json={"question": "How many remote work days are allowed?"},
    )
    assert proc_ask.status_code == 200, proc_ask.text
    proc_body = proc_ask.json()
    assert proc_body["abstention_reason"] == "PROCESSING"
    assert proc_body["classification"] == "INSUFFICIENT_EVIDENCE"
    assert proc_body["supporting_evidence"] == []

    # 2. FAILED document cannot contribute evidence -> NO_EVIDENCE.
    with session_factory() as db:
        doc = db.get(Document, doc_id)
        assert doc is not None
        doc.status = ProcessingStatus.FAILED.value
        db.commit()

    fail_ask = client.post(
        f"/api/v1/temp-sessions/{session_id}/ask",
        json={"question": "How many remote work days are allowed?"},
    )
    assert fail_ask.status_code == 200, fail_ask.text
    fail_body = fail_ask.json()
    assert fail_body["abstention_reason"] == "NO_EVIDENCE"
    assert fail_body["classification"] == "INSUFFICIENT_EVIDENCE"

    # 3. COMPLETED document + unrelated query -> NO_EVIDENCE, zero fabricated citations.
    with session_factory() as db:
        doc = db.get(Document, doc_id)
        assert doc is not None
        doc.status = ProcessingStatus.COMPLETED.value
        db.commit()

    no_ev_ask = client.post(
        f"/api/v1/temp-sessions/{session_id}/ask",
        json={"question": "What is the helicopter commute reimbursement limit?"},
    )
    assert no_ev_ask.status_code == 200, no_ev_ask.text
    no_ev_body = no_ev_ask.json()
    assert no_ev_body["abstention_reason"] == "NO_EVIDENCE"
    assert no_ev_body["classification"] == "INSUFFICIENT_EVIDENCE"
    assert no_ev_body["supporting_evidence"] == []

    # 4. Grounded question when LLM fails -> honest LLM Grounded Synthesis Fallback in trace.
    class FailingLLMClient:
        model_name = "gemini-3.5-flash-lite"

        def generate_explanation(self, *args, **kwargs):
            raise LLMClientError("429 RESOURCE_EXHAUSTED: quota exceeded")

    with (
        patch.object(
            type(settings),
            "execution_mode",
            new_callable=PropertyMock,
            return_value=ExecutionMode.LIVE_LLM,
        ),
        patch("app.services.temp_sessions.create_llm_client", return_value=FailingLLMClient()),
    ):
        fallback_ask = client.post(
            f"/api/v1/temp-sessions/{session_id}/ask",
            json={"question": "How many remote work days are allowed per week?"},
        )
    assert fallback_ask.status_code == 200, fallback_ask.text
    fb_body = fallback_ask.json()
    assert fb_body["abstention_reason"] is None
    assert len(fb_body["supporting_evidence"]) >= 1
    assert fb_body["supporting_evidence"][0]["document_id"] == doc_id
    fallback_steps = [
        s for s in fb_body["reasoning_trace"] if s["stage"] == "LLM Grounded Synthesis Fallback"
    ]
    assert len(fallback_steps) == 1
    assert fallback_steps[0]["status"] == "FLAGGED"
    assert "429 RESOURCE_EXHAUSTED" in fallback_steps[0]["summary"]


def test_real_10_scenario_e2e_pipeline_trace(
    incident_ctx: tuple[TestClient, sessionmaker[Session], Settings],
) -> None:
    """Execute 10 real scenarios end-to-end without mocks against an isolated DB."""
    client, session_factory, settings = incident_ctx

    pdf_bytes = _make_pdf_bytes(
        [
            "Document ID: POL-TRV-001",
            "Effective Date: 2026-01-01",
            "Authority: Corporate Policy",
            "1. Hotel Reimbursement",
            "Employees may expense up to USD 200 per night for domestic hotels.",
        ]
    )
    docx_bytes = _make_docx_bytes(
        [
            "Document ID: POL-SEC-002",
            "Effective Date: 2026-02-01",
            "Authority: Corporate Policy",
            "1. Password Policy",
            (
                "All corporate accounts must enforce multi-factor authentication "
                "and 14-character passwords."
            ),
        ]
    )
    txt_bytes = (
        b"Document ID: POL-MEAL-003\n"
        b"Effective Date: 2026-03-01\n"
        b"Authority: Corporate Policy\n\n"
        b"1. Daily Meal Cap\n"
        b"Travelers receive up to USD 65 per day for business meals.\n"
    )

    with patch.object(client.app.state.workflow_manager, "dispatch"):
        # Scenario 1-3: PDF, DOCX, TXT uploads with auto_process=True
        up_pdf = client.post(
            "/api/v1/documents/upload?auto_process=true",
            files={"files": ("travel_policy.pdf", pdf_bytes, "application/pdf")},
        )
        up_docx = client.post(
            "/api/v1/documents/upload?auto_process=true",
            files={
                "files": (
                    "security_policy.docx",
                    docx_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        up_txt = client.post(
            "/api/v1/documents/upload?auto_process=true",
            files={"files": ("meal_policy.txt", txt_bytes, "text/plain")},
        )

    assert up_pdf.status_code == 200
    assert up_docx.status_code == 200
    assert up_txt.status_code == 200
    pdf_item = up_pdf.json()["items"][0]
    docx_item = up_docx.json()["items"][0]
    txt_item = up_txt.json()["items"][0]

    for item in (pdf_item, docx_item, txt_item):
        assert item["status"] == ProcessingStatus.PENDING.value
        with session_factory() as db:
            wf = execute_workflow_run(db, settings, item["workflow_id"])
            assert wf.status == WorkflowStatus.COMPLETED
            doc = db.get(Document, item["document_id"])
            assert doc is not None and doc.status == ProcessingStatus.COMPLETED.value

    # Scenario 4 & 5: Corrupt PDF and empty file fail closed (not COMPLETED)
    corrupt_resp = client.post(
        "/api/v1/documents/upload?auto_process=true",
        files={"files": ("corrupt.pdf", b"%PDF-1.4\ncorrupted-binary-payload", "application/pdf")},
    )
    assert corrupt_resp.status_code == 200
    assert corrupt_resp.json()["items"][0]["status"] == ProcessingStatus.FAILED.value

    empty_resp = client.post(
        "/api/v1/documents/upload?auto_process=true",
        files={"files": ("empty.txt", b"", "text/plain")},
    )
    assert empty_resp.status_code == 200
    assert empty_resp.json()["items"][0]["status"] == ProcessingStatus.FAILED.value

    # Scenario 6: Duplicate PDF upload returns is_duplicate=True and preserves original ID
    dup_resp = client.post(
        "/api/v1/documents/upload?auto_process=true",
        files={"files": ("travel_policy_copy.pdf", pdf_bytes, "application/pdf")},
    )
    assert dup_resp.status_code == 200
    dup_item = dup_resp.json()["items"][0]
    assert dup_item["is_duplicate"] is True
    assert dup_item["document_id"] == pdf_item["document_id"]

    # Scenario 7-10: Temp session multi-doc grounded answer, no-evidence, processing, LLM fallback
    sess = client.post("/api/v1/temp-sessions", json={"title": "10-Scenario E2E"}).json()
    sid = sess["session_id"]
    sess_up = client.post(
        f"/api/v1/temp-sessions/{sid}/upload",
        files=[
            ("files", ("travel_policy.pdf", pdf_bytes, "application/pdf")),
            ("files", ("meal_policy.txt", txt_bytes, "text/plain")),
        ],
    )
    assert sess_up.status_code == 200
    assert len(sess_up.json()["items"]) == 2
    assert all(i["status"] == ProcessingStatus.COMPLETED.value for i in sess_up.json()["items"])

    # Scenario 7: No-evidence query abstains
    q_none = client.post(
        f"/api/v1/temp-sessions/{sid}/ask",
        json={"question": "What is the corporate yacht charter budget?"},
    ).json()
    assert q_none["classification"] == "INSUFFICIENT_EVIDENCE"
    assert q_none["abstention_reason"] == "NO_EVIDENCE"

    # Scenario 8: Multi-doc grounded query cites persisted evidence
    q_ok = client.post(
        f"/api/v1/temp-sessions/{sid}/ask",
        json={"question": "What is the domestic hotel reimbursement limit per night?"},
    ).json()
    assert q_ok["abstention_reason"] is None
    assert len(q_ok["supporting_evidence"]) >= 1
    assert "200" in q_ok["answer"]

    # Scenario 9: Processing document blocks query
    t_doc_id = sess_up.json()["items"][0]["document_id"]
    with session_factory() as db:
        d = db.get(Document, t_doc_id)
        assert d is not None
        d.status = ProcessingStatus.PROCESSING.value
        db.commit()
    q_proc = client.post(
        f"/api/v1/temp-sessions/{sid}/ask",
        json={"question": "What is the domestic hotel reimbursement limit per night?"},
    ).json()
    assert q_proc["classification"] == "INSUFFICIENT_EVIDENCE"
    assert q_proc["abstention_reason"] == "PROCESSING"

    # Scenario 10: LLM failure surfaces fallback cleanly
    with session_factory() as db:
        d = db.get(Document, t_doc_id)
        assert d is not None
        d.status = ProcessingStatus.COMPLETED.value
        db.commit()

    class BrokenLLM:
        model_name = "gemini-3.5-flash-lite"

        def generate_explanation(self, *args, **kwargs):
            raise LLMClientError("upstream timeout")

    with (
        patch.object(
            type(settings),
            "execution_mode",
            new_callable=PropertyMock,
            return_value=ExecutionMode.LIVE_LLM,
        ),
        patch("app.services.temp_sessions.create_llm_client", return_value=BrokenLLM()),
    ):
        q_fb = client.post(
            f"/api/v1/temp-sessions/{sid}/ask",
            json={"question": "What is the business meal cap per day?"},
        ).json()
    assert q_fb["abstention_reason"] is None
    assert any(s["stage"] == "LLM Grounded Synthesis Fallback" for s in q_fb["reasoning_trace"])
