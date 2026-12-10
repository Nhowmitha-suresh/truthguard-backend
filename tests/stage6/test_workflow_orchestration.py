"""Phase 6 durable workflow orchestration, recovery, retries, cancellation, and SSE tests."""

from __future__ import annotations

import time
from collections.abc import Generator
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database.base import Base
from app.database.models import WorkflowRun, WorkflowStage
from app.database.models.document import utc_now
from app.database.session import get_db
from app.exceptions import LLMClientError
from app.main import create_app
from app.schemas.enums import WorkflowStageName, WorkflowStageStatus, WorkflowStatus, WorkflowType
from app.services.workflow_engine import WorkflowManager


@pytest.fixture
def phase6_ctx(
    test_settings: Settings,
) -> Generator[tuple[TestClient, sessionmaker[Session], Settings], None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_connection, _record):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )

    def _override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_app(test_settings)
    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        app.state.session_factory = TestingSessionLocal
        yield client, TestingSessionLocal, test_settings

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _upload_sample_policy(
    client: TestClient, filename: str = "leave_policy.txt", content: bytes | None = None
) -> str:
    body = content or (
        b"Company Leave Policy. Policy owner: HR. Effective Date: 2025-01-01.\n"
        b"Section 1.2 Annual Leave: Full-time employees are entitled to 20 paid "
        b"annual leave days per year."
    )
    resp = client.post(
        "/api/v1/documents/upload",
        files=[("files", (filename, body, "text/plain"))],
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["items"][0]["document_id"]


def test_full_document_pipeline_sync_and_idempotency(phase6_ctx):
    client, _sf, _settings = phase6_ctx
    doc_id = _upload_sample_policy(client)

    idem_key = f"doc-wf-{uuid4()}"
    resp = client.post(
        f"/api/v1/workflows/documents/{doc_id}/process?async_mode=false",
        json={"query": "Employees receive 20 annual leave days", "idempotency_key": idem_key},
    )
    assert resp.status_code == 200, resp.text
    wf = resp.json()
    assert wf["status"] == WorkflowStatus.COMPLETED.value
    assert wf["progress_pct"] == 100
    assert wf["verification_id"] is not None
    assert wf["reasoning_id"] is not None
    assert len(wf["stages"]) == 7
    assert any(st["stage_name"] == WorkflowStageName.GRAPH_SYNC.value for st in wf["stages"])

    # Repeated submission with same idempotency_key returns existing workflow without duplicating
    dup = client.post(
        f"/api/v1/workflows/documents/{doc_id}/process?async_mode=false",
        json={"query": "Employees receive 20 annual leave days", "idempotency_key": idem_key},
    )
    assert dup.status_code == 200
    assert dup.json()["workflow_id"] == wf["workflow_id"]


def test_background_upload_auto_process_and_polling_and_stream(phase6_ctx):
    client, _sf, _settings = phase6_ctx
    content = (
        b"Company Policy. Policy owner: Legal. Effective Date: 2025-02-01.\n"
        b"Section 2.1 Data Retention: Customer audit logs shall be retained for 365 days."
    )
    resp = client.post(
        "/api/v1/documents/upload?auto_process=true",
        files=[("files", ("retention_policy.txt", content, "text/plain"))],
    )
    assert resp.status_code == 200, resp.text
    item = resp.json()["items"][0]
    wf_id = item["workflow_id"]
    assert wf_id is not None

    client.app.state.workflow_manager.wait_all(timeout=10.0)
    detail = client.get(f"/api/v1/workflows/{wf_id}")
    assert detail.status_code == 200
    assert detail.json()["status"] == WorkflowStatus.COMPLETED.value

    stream_resp = client.get(f"/api/v1/workflows/{wf_id}/stream")
    assert stream_resp.status_code == 200
    assert "workflow_update" in stream_resp.text


def test_transient_failure_retries_then_succeeds(phase6_ctx, monkeypatch):
    client, _sf, _settings = phase6_ctx
    doc_id = _upload_sample_policy(client, filename="retry_policy.txt")

    attempts = {"count": 0}
    from app.services import workflow_engine

    orig_stage = workflow_engine._run_single_stage

    def flaky_stage(db, settings, run, stage_name, **kwargs):
        if stage_name == WorkflowStageName.EVIDENCE_EXTRACTION and attempts["count"] == 0:
            attempts["count"] += 1
            raise LLMClientError("Simulated transient gateway error")
        return orig_stage(db, settings, run, stage_name, **kwargs)

    monkeypatch.setattr(workflow_engine, "_run_single_stage", flaky_stage)

    resp = client.post(
        f"/api/v1/workflows/documents/{doc_id}/process?async_mode=false",
        json={"max_retries": 2},
    )
    assert resp.status_code == 200, resp.text
    wf = resp.json()
    assert wf["status"] == WorkflowStatus.COMPLETED.value
    assert wf["attempt_count"] == 2
    assert any(ev["level"] == "WARN" and "Retrying" in ev["message"] for ev in wf["events"])


def test_workflow_cancel_and_manual_retry(phase6_ctx):
    client, SessionLocalFactory, _settings = phase6_ctx
    doc_id = _upload_sample_policy(client, filename="cancel_policy.txt")

    wf_id = str(uuid4())
    with SessionLocalFactory() as db:
        run = WorkflowRun(
            workflow_id=wf_id,
            workflow_type=WorkflowType.GRAPH_REBUILD.value,
            status=WorkflowStatus.QUEUED.value,
            document_id=doc_id,
            input_payload={"document_id": doc_id},
        )
        stage = WorkflowStage(
            stage_id=str(uuid4()),
            workflow_id=wf_id,
            stage_order=1,
            stage_name=WorkflowStageName.GRAPH_SYNC.value,
            status=WorkflowStageStatus.PENDING.value,
        )
        db.add(run)
        db.add(stage)
        db.commit()

    cancel_resp = client.post(f"/api/v1/workflows/{wf_id}/cancel")
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == WorkflowStatus.CANCELLED.value

    retry_resp = client.post(f"/api/v1/workflows/{wf_id}/retry?async_mode=false")
    assert retry_resp.status_code == 200
    assert retry_resp.json()["status"] == WorkflowStatus.COMPLETED.value


def test_workflow_timeout_and_startup_recovery(phase6_ctx):
    client, SessionLocalFactory, settings = phase6_ctx
    doc_id = _upload_sample_policy(client, filename="recover_policy.txt")

    # 1. Expired deadline produces TIMED_OUT cleanly
    timeout_id = str(uuid4())
    with SessionLocalFactory() as db:
        run = WorkflowRun(
            workflow_id=timeout_id,
            workflow_type=WorkflowType.GRAPH_REBUILD.value,
            status=WorkflowStatus.RETRYING.value,
            document_id=doc_id,
            started_at=utc_now() - timedelta(seconds=120),
            timeout_seconds=10,
            input_payload={"document_id": doc_id},
        )
        st = WorkflowStage(
            stage_id=str(uuid4()),
            workflow_id=timeout_id,
            stage_order=1,
            stage_name=WorkflowStageName.GRAPH_SYNC.value,
            status=WorkflowStageStatus.PENDING.value,
        )
        db.add(run)
        db.add(st)
        db.commit()

    from app.services.workflow_engine import execute_workflow_run

    with SessionLocalFactory() as db:
        res = execute_workflow_run(db, settings, timeout_id)
    assert res.status == WorkflowStatus.TIMED_OUT

    # 2. Simulate interrupted RUNNING workflow recovered on startup
    interrupted_id = str(uuid4())
    with SessionLocalFactory() as db:
        run2 = WorkflowRun(
            workflow_id=interrupted_id,
            workflow_type=WorkflowType.GRAPH_REBUILD.value,
            status=WorkflowStatus.RUNNING.value,
            document_id=doc_id,
            max_retries=2,
            input_payload={"document_id": doc_id},
        )
        st2 = WorkflowStage(
            stage_id=str(uuid4()),
            workflow_id=interrupted_id,
            stage_order=1,
            stage_name=WorkflowStageName.GRAPH_SYNC.value,
            status=WorkflowStageStatus.PENDING.value,
        )
        db.add(run2)
        db.add(st2)
        db.commit()

    manager = WorkflowManager(settings, lambda: SessionLocalFactory)
    try:
        recovered_count = manager.recover_on_startup()
        assert recovered_count >= 1
        manager.wait_all(timeout=10.0)
        time.sleep(0.05)
        detail = client.get(f"/api/v1/workflows/{interrupted_id}")
        assert detail.status_code == 200
        assert detail.json()["status"] == WorkflowStatus.COMPLETED.value
    finally:
        manager.shutdown(wait=True)
