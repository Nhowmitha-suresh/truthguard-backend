"""Integration tests for Phase 2 Document Management APIs (/api/v1/documents)."""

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
def doc_client(test_settings) -> Generator[TestClient, None, None]:
    """Isolated TestClient backed by an in-memory SQLite database with foreign keys enabled."""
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


def _upload_sample_docs(client: TestClient) -> list[str]:
    files = [
        (
            "files",
            (
                "hr_policy_v1.txt",
                b"Company policy statement. Policy owner: HR. "
                b"Clause 4.2: Employees are entitled to 20 days annual leave.\n"
                + b"Additional policy guidance. "
                * 60,
                "text/plain",
            ),
        ),
        (
            "files",
            (
                "amendment_01.txt",
                b"Amendment No. 1 hereby amends Clause 4.2. Effective date: 2025-03-01.",
                "text/plain",
            ),
        ),
        (
            "files",
            (
                "vendor_contract.txt",
                b"This agreement is made between Vendor and Client. Governing law applies.",
                "text/plain",
            ),
        ),
    ]
    resp = client.post("/api/v1/documents/upload", files=files)
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["uploaded_count"] == 3
    return [item["document_id"] for item in payload["items"]]


def test_list_documents_empty(doc_client: TestClient) -> None:
    resp = doc_client.get("/api/v1/documents")
    assert resp.status_code == 200
    assert resp.json() == {"items": [], "total": 0, "offset": 0, "limit": 20}


def test_list_documents_pagination_sorting_and_filtering(doc_client: TestClient) -> None:
    ids = _upload_sample_docs(doc_client)
    assert len(ids) == 3

    page1 = doc_client.get("/api/v1/documents?offset=0&limit=2")
    assert page1.status_code == 200
    body1 = page1.json()
    assert body1["total"] == 3
    assert len(body1["items"]) == 2
    assert body1["offset"] == 0
    assert body1["limit"] == 2

    page2 = doc_client.get("/api/v1/documents?offset=2&limit=2")
    assert page2.status_code == 200
    assert len(page2.json()["items"]) == 1

    # Filter by document_type
    filtered = doc_client.get("/api/v1/documents?document_type=AMENDMENT")
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["filename"] == "amendment_01.txt"

    # Search by filename + sort ascending by filename
    searched = doc_client.get("/api/v1/documents?search=policy&sort_by=filename&sort_order=asc")
    assert searched.status_code == 200
    assert searched.json()["total"] == 1
    assert searched.json()["items"][0]["filename"] == "hr_policy_v1.txt"


def test_list_documents_invalid_pagination_returns_422(doc_client: TestClient) -> None:
    assert doc_client.get("/api/v1/documents?limit=101").status_code == 422
    assert doc_client.get("/api/v1/documents?offset=-1").status_code == 422
    assert doc_client.get("/api/v1/documents?sort_by=invalid_col").status_code == 422


def test_get_document_details_versions_and_chunks(doc_client: TestClient) -> None:
    doc_ids = _upload_sample_docs(doc_client)
    policy_id = doc_ids[0]

    detail_resp = doc_client.get(f"/api/v1/documents/{policy_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["document_id"] == policy_id
    assert detail["filename"] == "hr_policy_v1.txt"
    assert detail["document_type"] == "ORIGINAL_POLICY"
    assert detail["authority_rank"] == 50
    assert "stored_filename" not in detail["metadata"]
    assert len(detail["versions"]) == 1
    assert len(detail["chunks"]) >= 2

    versions_resp = doc_client.get(f"/api/v1/documents/{policy_id}/versions")
    assert versions_resp.status_code == 200
    versions_body = versions_resp.json()
    assert versions_body["document_id"] == policy_id
    assert versions_body["total"] == 1
    assert versions_body["items"][0]["version_label"] == "v1"

    chunks_resp = doc_client.get(f"/api/v1/documents/{policy_id}/chunks?offset=0&limit=1")
    assert chunks_resp.status_code == 200
    chunks_body = chunks_resp.json()
    assert chunks_body["document_id"] == policy_id
    assert chunks_body["total"] >= 2
    assert len(chunks_body["items"]) == 1
    assert chunks_body["items"][0]["chunk_index"] == 0

    chunks_page2 = doc_client.get(f"/api/v1/documents/{policy_id}/chunks?offset=1&limit=1")
    assert chunks_page2.status_code == 200
    assert chunks_page2.json()["items"][0]["chunk_index"] == 1


def test_document_missing_and_invalid_uuid_responses(doc_client: TestClient) -> None:
    missing_id = str(uuid4())
    for suffix in ("", "/versions", "/chunks"):
        not_found = doc_client.get(f"/api/v1/documents/{missing_id}{suffix}")
        assert not_found.status_code == 404
        assert not_found.json()["error_code"] == "NOT_FOUND"

        invalid = doc_client.get(f"/api/v1/documents/not-a-valid-uuid{suffix}")
        assert invalid.status_code == 422


def test_openapi_swagger_exposes_v1_document_and_evidence_endpoints(doc_client: TestClient) -> None:
    schema = doc_client.get("/openapi.json").json()
    paths = schema["paths"]
    assert "/api/v1/documents" in paths
    assert "/api/v1/documents/upload" in paths
    assert "/api/v1/documents/{document_id}" in paths
    assert "/api/v1/documents/{document_id}/versions" in paths
    assert "/api/v1/documents/{document_id}/chunks" in paths
    assert "/api/v1/documents/{document_id}/evidence" in paths
    assert "/api/v1/documents/{document_id}/evidence/extract" in paths
    assert "/api/v1/evidence" in paths
    assert "/api/v1/evidence/{evidence_id}" in paths
    assert doc_client.get("/docs").status_code == 200
