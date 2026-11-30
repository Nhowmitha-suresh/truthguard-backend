"""Integration tests for the document upload API."""

import zipfile
from collections.abc import Generator
from io import BytesIO

import pymupdf
import pytest
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.database.session import get_db
from app.main import create_app


@pytest.fixture
def upload_client(test_settings) -> Generator[TestClient, None, None]:
    """Provide an API client backed by an isolated in-memory database."""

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


def test_upload_valid_txt_document(upload_client, test_settings):
    """A valid TXT upload should be classified and persisted."""

    content = (
        b"Company policy. Policy statement. Policy owner: Human Resources. Policy scope: all staff."
    )

    response = upload_client.post(
        "/api/documents/upload",
        files={"files": ("company_policy.txt", content, "text/plain")},
    )

    assert response.status_code == 200

    payload = response.json()
    assert payload["uploaded_count"] == 1
    assert payload["failed_count"] == 0

    item = payload["items"][0]
    assert item["status"] == "COMPLETED"
    assert item["document_id"] is not None
    assert item["is_duplicate"] is False
    assert item["error_message"] is None

    assert len(list(test_settings.UPLOAD_DIR.iterdir())) == 1


def test_upload_duplicate_document(upload_client):
    """Identical file content should return the existing document."""

    content = b"Company policy. Policy statement. Policy owner: HR."

    first_response = upload_client.post(
        "/api/documents/upload",
        files={"files": ("policy.txt", content, "text/plain")},
    )
    second_response = upload_client.post(
        "/api/documents/upload",
        files={"files": ("policy_copy.txt", content, "text/plain")},
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200

    first_item = first_response.json()["items"][0]
    second_item = second_response.json()["items"][0]

    assert first_item["document_id"] == second_item["document_id"]
    assert second_item["is_duplicate"] is True
    assert second_response.json()["failed_count"] == 0


def test_upload_unsupported_file_type(upload_client):
    """Unsupported formats should fail at item level."""

    response = upload_client.post(
        "/api/documents/upload",
        files={"files": ("malware.exe", b"not a supported document", "application/octet-stream")},
    )

    assert response.status_code == 200

    payload = response.json()
    assert payload["uploaded_count"] == 0
    assert payload["failed_count"] == 1

    item = payload["items"][0]
    assert item["status"] == "FAILED"
    assert item["document_id"] is None
    assert item["error_message"]


def test_upload_empty_file(upload_client):
    """An empty file should be rejected with a clear error."""

    response = upload_client.post(
        "/api/documents/upload",
        files={"files": ("empty.txt", b"", "text/plain")},
    )

    assert response.status_code == 200
    payload = response.json()

    assert payload["uploaded_count"] == 0
    assert payload["failed_count"] == 1
    assert payload["items"][0]["status"] == "FAILED"
    assert "empty" in payload["items"][0]["error_message"].lower()


def test_upload_exceeds_size_limit(upload_client, test_settings):
    """Files exceeding the configured size limit should be rejected."""

    test_settings.MAX_UPLOAD_SIZE_MB = 1
    content = b"x" * (1024 * 1024 + 1)

    response = upload_client.post(
        "/api/documents/upload",
        files={"files": ("large.txt", content, "text/plain")},
    )

    assert response.status_code == 200
    payload = response.json()

    assert payload["uploaded_count"] == 0
    assert payload["failed_count"] == 1
    assert payload["items"][0]["status"] == "FAILED"
    assert "upload limit" in payload["items"][0]["error_message"].lower()


def test_batch_upload_with_valid_and_invalid_files(upload_client):
    """A failed file should not prevent another file in the batch from succeeding."""

    response = upload_client.post(
        "/api/documents/upload",
        files=[
            (
                "files",
                (
                    "policy.txt",
                    b"Company policy. Policy statement. Policy owner: HR.",
                    "text/plain",
                ),
            ),
            (
                "files",
                ("unsupported.exe", b"invalid format", "application/octet-stream"),
            ),
        ],
    )

    assert response.status_code == 200
    payload = response.json()

    assert payload["uploaded_count"] == 1
    assert payload["failed_count"] == 1
    assert len(payload["items"]) == 2
    assert payload["items"][0]["status"] == "COMPLETED"
    assert payload["items"][1]["status"] == "FAILED"


def test_upload_valid_pdf_and_docx_succeed(upload_client):
    """Valid PDF and DOCX archives with matching signatures should upload cleanly."""
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Company policy statement. Effective date: 2025-01-01.")
    pdf_bytes = pdf.tobytes()
    pdf.close()

    doc = DocxDocument()
    doc.add_paragraph("Amendment No. 1 hereby amends Clause 4.2.")
    docx_buf = BytesIO()
    doc.save(docx_buf)
    docx_bytes = docx_buf.getvalue()

    response = upload_client.post(
        "/api/documents/upload",
        files=[
            ("files", ("policy.pdf", pdf_bytes, "application/pdf")),
            (
                "files",
                (
                    "amendment.docx",
                    docx_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
            ),
        ],
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["uploaded_count"] == 2
    assert payload["failed_count"] == 0
    assert payload["items"][0]["status"] == "COMPLETED"
    assert payload["items"][1]["status"] == "COMPLETED"


def test_upload_rejects_signature_mismatches_and_corrupted_archives(upload_client):
    """Mismatched signatures, non-DOCX ZIPs, and binary TXT files must fail at item level."""
    zip_without_word = BytesIO()
    with zipfile.ZipFile(zip_without_word, "w") as archive:
        archive.writestr("notes.txt", "not a docx")

    response = upload_client.post(
        "/api/documents/upload",
        files=[
            # Spoofed MIME type and extension with plain text
            ("files", ("spoofed.pdf", b"plain text pretending to be pdf", "application/pdf")),
            ("files", ("not_a_docx.docx", zip_without_word.getvalue(), "application/zip")),
            ("files", ("broken.docx", b"PK\x03\x04truncated", "application/octet-stream")),
            ("files", ("binary.txt", b"hello\x00world", "text/plain")),
            ("files", ("bad_utf8.txt", b"\xff\xfe\xfd", "text/plain")),
        ],
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["uploaded_count"] == 0
    assert payload["failed_count"] == 5
    for item in payload["items"]:
        assert item["status"] == "FAILED"
        assert item["document_id"] is None
        assert item["error_message"]
