"""Tests for document database repository operations."""

from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.database.models import Document, DocumentChunk, DocumentVersion
from app.repositories.documents import (
    count_documents,
    get_document_by_id,
    get_document_by_sha256,
    get_document_chunks,
    list_documents,
    save_document_ingestion,
)


@pytest.fixture
def db_session():
    """Provide an isolated in-memory SQLite database."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    testing_session = sessionmaker(
        bind=engine,
        class_=Session,
        expire_on_commit=False,
    )

    db = testing_session()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def make_document() -> Document:
    """Create a valid document record for testing."""
    return Document(
        document_id=str(uuid4()),
        filename="policy.txt",
        file_format="TXT",
        file_size_bytes=100,
        sha256="a" * 64,
        document_type="UNKNOWN",
        classification_confidence=0.0,
        classification_method="RULE_BASED",
        classification_evidence_span="",
        authority_rank=0,
        status="COMPLETED",
        document_metadata={},
    )


def test_save_document_ingestion_persists_document_version_and_chunks(
    db_session: Session,
):
    document = make_document()

    version = DocumentVersion(
        version_id=str(uuid4()),
        document_id=document.document_id,
        version_label="v1",
    )

    chunk_text = "This is a test policy clause."
    chunk = DocumentChunk(
        chunk_id=str(uuid4()),
        document_id=document.document_id,
        version_id=version.version_id,
        filename=document.filename,
        page_number=1,
        char_start=0,
        char_end=len(chunk_text),
        text=chunk_text,
        injection_flagged=False,
        injection_patterns=[],
    )

    saved = save_document_ingestion(
        db_session,
        document,
        version,
        [chunk],
    )

    assert saved.document_id == document.document_id
    assert saved.chunk_count == 1
    assert saved.sha256 == "a" * 64

    retrieved = get_document_by_id(db_session, document.document_id)

    assert retrieved is not None
    assert len(retrieved.versions) == 1
    assert retrieved.versions[0].version_label == "v1"
    assert len(retrieved.chunks) == 1
    assert retrieved.chunks[0].text == chunk_text


def test_get_document_by_sha256_returns_matching_document(
    db_session: Session,
):
    document = make_document()
    db_session.add(document)
    db_session.commit()

    retrieved = get_document_by_sha256(db_session, "a" * 64)

    assert retrieved is not None
    assert retrieved.document_id == document.document_id


def test_get_document_by_sha256_returns_none_when_missing(
    db_session: Session,
):
    assert get_document_by_sha256(db_session, "b" * 64) is None


def test_get_document_by_id_returns_none_when_missing(
    db_session: Session,
):
    assert get_document_by_id(db_session, str(uuid4())) is None


def test_list_documents_returns_newest_first_with_pagination(
    db_session: Session,
):
    older = make_document()
    older.document_id = str(uuid4())
    older.sha256 = "b" * 64
    older.created_at = datetime(2026, 1, 1)

    newer = make_document()
    newer.document_id = str(uuid4())
    newer.sha256 = "c" * 64
    newer.created_at = datetime(2026, 2, 1)

    newest = make_document()
    newest.document_id = str(uuid4())
    newest.sha256 = "d" * 64
    newest.created_at = datetime(2026, 3, 1)

    db_session.add_all([older, newer, newest])
    db_session.commit()

    results = list_documents(db_session, offset=0, limit=2)

    assert [item.document_id for item in results] == [
        newest.document_id,
        newer.document_id,
    ]

    next_page = list_documents(db_session, offset=2, limit=2)

    assert [item.document_id for item in next_page] == [
        older.document_id,
    ]


def test_count_documents_returns_total_document_count(
    db_session: Session,
):
    assert count_documents(db_session) == 0

    first = make_document()
    second = make_document()
    second.document_id = str(uuid4())
    second.sha256 = "b" * 64

    db_session.add_all([first, second])
    db_session.commit()

    assert count_documents(db_session) == 2


def test_get_document_chunks_returns_original_text_order(
    db_session: Session,
):
    document = make_document()

    version = DocumentVersion(
        version_id=str(uuid4()),
        document_id=document.document_id,
        version_label="v1",
    )

    chunks = [
        DocumentChunk(
            chunk_id=str(uuid4()),
            document_id=document.document_id,
            version_id=version.version_id,
            filename=document.filename,
            page_number=2,
            char_start=0,
            char_end=10,
            text="Page two.",
            injection_flagged=False,
            injection_patterns=[],
        ),
        DocumentChunk(
            chunk_id=str(uuid4()),
            document_id=document.document_id,
            version_id=version.version_id,
            filename=document.filename,
            page_number=1,
            char_start=20,
            char_end=30,
            text="Second part.",
            injection_flagged=False,
            injection_patterns=[],
        ),
        DocumentChunk(
            chunk_id=str(uuid4()),
            document_id=document.document_id,
            version_id=version.version_id,
            filename=document.filename,
            page_number=1,
            char_start=0,
            char_end=10,
            text="First part.",
            injection_flagged=False,
            injection_patterns=[],
        ),
    ]

    save_document_ingestion(
        db_session,
        document,
        version,
        chunks,
    )

    results = get_document_chunks(db_session, document.document_id)

    assert [chunk.text for chunk in results] == [
        "First part.",
        "Second part.",
        "Page two.",
    ]
