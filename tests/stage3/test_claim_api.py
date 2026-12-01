"""API integration tests for Phase 3 Claim Extraction and Retrieval endpoints."""

from __future__ import annotations

from collections.abc import Generator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.database.session import get_db
from app.main import create_app


@pytest.fixture
def claim_client(test_settings) -> Generator[TestClient, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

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


def _upload_doc(client: TestClient, filename: str, content: bytes) -> str:
    resp = client.post(
        "/api/v1/documents/upload",
        files={"files": (filename, content, "text/plain")},
    )
    assert resp.status_code == 200
    return resp.json()["items"][0]["document_id"]


def test_claim_extraction_and_retrieval_end_to_end(claim_client: TestClient) -> None:
    doc_id = _upload_doc(
        claim_client,
        "hr_policy.txt",
        (
            b"Company policy statement. Effective date: 2025-01-01.\n"
            b"Employees are entitled to 20 days of annual leave.\n"
            b"Expense claims must be submitted within thirty days.\n"
            b"Travel reimbursement cap is USD 500."
        ),
    )

    # First extract evidence
    ev_resp = claim_client.post(f"/api/v1/documents/{doc_id}/evidence/extract")
    assert ev_resp.status_code == 200
    assert ev_resp.json()["saved_count"] >= 3

    # Trigger claim extraction
    extract_resp = claim_client.post(f"/api/v1/documents/{doc_id}/claims/extract")
    assert extract_resp.status_code == 200
    extract_body = extract_resp.json()
    assert extract_body["document_id"] == doc_id
    assert extract_body["saved_count"] >= 3
    assert extract_body["skipped_duplicates"] == 0

    # Re-run is idempotent
    second = claim_client.post(f"/api/v1/documents/{doc_id}/claims/extract")
    assert second.status_code == 200
    assert second.json()["saved_count"] == 0
    assert second.json()["skipped_duplicates"] == extract_body["extracted_count"]

    # Document claims endpoint
    doc_claims = claim_client.get(f"/api/v1/documents/{doc_id}/claims")
    assert doc_claims.status_code == 200
    assert doc_claims.json()["total"] == extract_body["saved_count"]

    # Global claims list with filters
    all_claims = claim_client.get(f"/api/v1/claims?document_id={doc_id}&offset=0&limit=2")
    assert all_claims.status_code == 200
    assert len(all_claims.json()["items"]) == 2

    entitlement_claims = claim_client.get(
        f"/api/v1/claims?document_id={doc_id}&claim_type=ENTITLEMENT&entity=employees"
    )
    assert entitlement_claims.status_code == 200
    assert entitlement_claims.json()["total"] == 1
    ent_item = entitlement_claims.json()["items"][0]
    assert ent_item["normalized_value"] == "20"
    assert ent_item["normalized_unit"] == "days"

    # Single claim detail endpoint
    claim_id = ent_item["claim_id"]
    detail = claim_client.get(f"/api/v1/claims/{claim_id}")
    assert detail.status_code == 200
    assert detail.json()["claim_id"] == claim_id
    assert detail.json()["evidence_id"] == ent_item["evidence_id"]


def test_claim_extraction_handles_empty_evidence_and_errors(claim_client: TestClient) -> None:
    doc_id = _upload_doc(claim_client, "blank_evidence.txt", b"General building map.")
    resp = claim_client.post(f"/api/v1/documents/{doc_id}/claims/extract")
    assert resp.status_code == 200
    assert resp.json()["evidence_processed"] == 0
    assert resp.json()["saved_count"] == 0

    missing_id = str(uuid4())
    assert claim_client.get(f"/api/v1/claims/{missing_id}").status_code == 404
    assert claim_client.get(f"/api/v1/documents/{missing_id}/claims").status_code == 404
    assert claim_client.post(f"/api/v1/documents/{missing_id}/claims/extract").status_code == 404

    assert claim_client.get("/api/v1/claims/not-a-uuid").status_code == 422
    assert claim_client.get("/api/v1/documents/not-a-uuid/claims").status_code == 422


def test_openapi_exposes_claims_endpoints(claim_client: TestClient) -> None:
    paths = claim_client.get("/openapi.json").json()["paths"]
    assert "/api/v1/claims" in paths
    assert "/api/v1/claims/{claim_id}" in paths
    assert "/api/v1/documents/{document_id}/claims" in paths
    assert "/api/v1/documents/{document_id}/claims/extract" in paths
