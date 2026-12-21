"""Repository tests for evidence persistence, filtering, pagination, and deduplication."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.database.models import Document, DocumentChunk, DocumentVersion, EvidenceRecord
from app.repositories.evidence import (
    compute_evidence_sha256,
    count_evidence,
    create_evidence,
    get_evidence_by_chunk,
    get_evidence_by_document,
    get_evidence_by_id,
    get_evidence_by_version,
    list_evidence,
    save_evidence_records,
)
from app.schemas.enums import EvidenceCategory, ExtractionMethod


@pytest.fixture
def repo_session():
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

    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    db = TestingSession()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def _create_parent_records(db: Session) -> tuple[Document, DocumentVersion, DocumentChunk]:
    doc = Document(
        document_id=str(uuid4()),
        filename="contract.txt",
        file_format="txt",
        file_size_bytes=120,
        sha256="e" * 64,
        document_type="CONTRACT",
        classification_confidence=0.85,
        classification_method="rule_based",
        classification_evidence_span="This agreement",
        authority_rank=40,
        status="COMPLETED",
        document_metadata={},
    )
    ver = DocumentVersion(
        version_id=str(uuid4()),
        document_id=doc.document_id,
        version_label="v1",
    )
    text = "The Vendor must deliver reports monthly. Payment fee is USD 500."
    chunk = DocumentChunk(
        chunk_id=str(uuid4()),
        document_id=doc.document_id,
        version_id=ver.version_id,
        filename=doc.filename,
        page_number=1,
        char_start=0,
        char_end=len(text),
        text=text,
        injection_flagged=False,
        injection_patterns=[],
    )
    db.add_all([doc, ver, chunk])
    db.commit()
    return doc, ver, chunk


def _make_record(
    doc_id: str,
    ver_id: str,
    chunk_id: str,
    text: str,
    category: EvidenceCategory,
    start: int,
    end: int,
) -> EvidenceRecord:
    return EvidenceRecord(
        evidence_id=str(uuid4()),
        document_id=doc_id,
        version_id=ver_id,
        chunk_id=chunk_id,
        evidence_text=text,
        evidence_sha256=compute_evidence_sha256(text, category.value),
        evidence_category=category.value,
        page_number=1,
        start_offset=start,
        end_offset=end,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        confidence_score=0.8,
        evidence_metadata={},
    )


def test_create_and_retrieve_evidence_by_id_doc_version_chunk(repo_session: Session) -> None:
    doc, ver, chunk = _create_parent_records(repo_session)
    rec = _make_record(
        doc.document_id,
        ver.version_id,
        chunk.chunk_id,
        "The Vendor must deliver reports monthly.",
        EvidenceCategory.CONTRACTUAL_OBLIGATION,
        0,
        40,
    )
    saved = create_evidence(repo_session, rec)
    assert get_evidence_by_id(repo_session, saved.evidence_id) is not None
    assert len(get_evidence_by_document(repo_session, doc.document_id)) == 1
    assert len(get_evidence_by_version(repo_session, ver.version_id)) == 1
    assert len(get_evidence_by_chunk(repo_session, chunk.chunk_id)) == 1


def test_save_evidence_records_prevents_duplicates_and_supports_filtering(
    repo_session: Session,
) -> None:
    doc, ver, chunk = _create_parent_records(repo_session)
    r1 = _make_record(
        doc.document_id,
        ver.version_id,
        chunk.chunk_id,
        "The Vendor must deliver reports monthly.",
        EvidenceCategory.CONTRACTUAL_OBLIGATION,
        0,
        40,
    )
    r2 = _make_record(
        doc.document_id,
        ver.version_id,
        chunk.chunk_id,
        "Payment fee is USD 500.",
        EvidenceCategory.FINANCIAL_STATEMENT,
        41,
        64,
    )
    r1_dup = _make_record(
        doc.document_id,
        ver.version_id,
        chunk.chunk_id,
        "The Vendor must deliver reports monthly.",
        EvidenceCategory.CONTRACTUAL_OBLIGATION,
        0,
        40,
    )

    saved, skipped = save_evidence_records(repo_session, [r1, r2, r1_dup])
    assert len(saved) == 2
    assert skipped == 1

    # Re-saving the same evidence later should skip both
    saved_again, skipped_again = save_evidence_records(
        repo_session,
        [
            _make_record(
                doc.document_id,
                ver.version_id,
                chunk.chunk_id,
                "Payment fee is USD 500.",
                EvidenceCategory.FINANCIAL_STATEMENT,
                41,
                64,
            )
        ],
    )
    assert saved_again == []
    assert skipped_again == 1

    assert count_evidence(repo_session, document_id=doc.document_id) == 2
    assert (
        count_evidence(
            repo_session,
            document_id=doc.document_id,
            category=EvidenceCategory.FINANCIAL_STATEMENT.value,
        )
        == 1
    )
    page = list_evidence(repo_session, offset=0, limit=1)
    assert len(page) == 1
