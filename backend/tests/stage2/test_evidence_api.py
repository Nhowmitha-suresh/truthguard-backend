"""API integration tests for Phase 2 Evidence Extraction and Retrieval endpoints."""

from __future__ import annotations

from collections.abc import Generator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.database.session import get_db
from app.main import create_app


@pytest.fixture
def evidence_client(test_settings) -> Generator[TestClient, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_app(test_settings)
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _upload_policy(client: TestClient, filename: str, body: bytes) -> str:
    resp = client.post(
        "/api/v1/documents/upload",
        files={"files": (filename, body, "text/plain")},
    )
    assert resp.status_code == 200
    return resp.json()["items"][0]["document_id"]


def test_document_with_no_extracted_evidence_returns_empty_list(
    evidence_client: TestClient,
) -> None:
    doc_id = _upload_policy(
        evidence_client,
        "notes.txt",
        b"General office directions and parking map.",
    )
    resp = evidence_client.get(f"/api/v1/documents/{doc_id}/evidence")
    assert resp.status_code == 200
    assert resp.json() == {
        "document_id": doc_id,
        "items": [],
        "total": 0,
        "offset": 0,
        "limit": 50,
    }


def test_extract_list_filter_and_retrieve_evidence_end_to_end(
    evidence_client: TestClient,
) -> None:
    doc_id = _upload_policy(
        evidence_client,
        "hr_policy.txt",
        (
            b"Company policy statement. Effective date: 2025-01-01.\n"
            b"Employees are entitled to 20 days of annual leave.\n"
            b"Mandatory compliance audit applies annually.\n"
            b"Expense reimbursement ceiling is USD 500."
        ),
    )

    extract_resp = evidence_client.post(f"/api/v1/documents/{doc_id}/evidence/extract")
    assert extract_resp.status_code == 200
    extract_body = extract_resp.json()
    assert extract_body["document_id"] == doc_id
    assert extract_body["extracted_count"] >= 3
    assert extract_body["saved_count"] == extract_body["extracted_count"]
    assert extract_body["skipped_duplicates"] == 0

    # Re-running extraction is idempotent (skips duplicates)
    second_extract = evidence_client.post(f"/api/v1/documents/{doc_id}/evidence/extract")
    assert second_extract.status_code == 200
    assert second_extract.json()["saved_count"] == 0
    assert second_extract.json()["skipped_duplicates"] == extract_body["extracted_count"]

    # Document evidence endpoint
    doc_ev_resp = evidence_client.get(f"/api/v1/documents/{doc_id}/evidence")
    assert doc_ev_resp.status_code == 200
    doc_ev = doc_ev_resp.json()
    assert doc_ev["total"] == extract_body["saved_count"]
    first_item = doc_ev["items"][0]
    assert first_item["document_id"] == doc_id
    assert first_item["version_id"]
    assert first_item["chunk_id"]

    # Global evidence listing + category filtering + pagination
    all_ev = evidence_client.get(f"/api/v1/evidence?document_id={doc_id}&offset=0&limit=2")
    assert all_ev.status_code == 200
    assert len(all_ev.json()["items"]) == 2

    filtered = evidence_client.get(
        f"/api/v1/evidence?document_id={doc_id}&category=EMPLOYEE_INFORMATION"
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] >= 1
    assert all(
        item["evidence_category"] == "EMPLOYEE_INFORMATION" for item in filtered.json()["items"]
    )

    # Single evidence detail endpoint
    ev_id = first_item["evidence_id"]
    single = evidence_client.get(f"/api/v1/evidence/{ev_id}")
    assert single.status_code == 200
    assert single.json()["evidence_id"] == ev_id
    assert single.json()["evidence_text"] == first_item["evidence_text"]


def test_evidence_endpoints_missing_and_invalid_parameters(evidence_client: TestClient) -> None:
    missing_id = str(uuid4())
    assert evidence_client.get(f"/api/v1/evidence/{missing_id}").status_code == 404
    assert evidence_client.get(f"/api/v1/documents/{missing_id}/evidence").status_code == 404
    assert (
        evidence_client.post(f"/api/v1/documents/{missing_id}/evidence/extract").status_code == 404
    )

    assert evidence_client.get("/api/v1/evidence/not-a-uuid").status_code == 422
    assert evidence_client.get("/api/v1/evidence?limit=500").status_code == 422
    assert evidence_client.get("/api/v1/evidence?category=BAD_CATEGORY").status_code == 422
