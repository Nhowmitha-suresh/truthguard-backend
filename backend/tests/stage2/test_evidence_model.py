"""Unit tests for EvidenceCategory enum, schemas, and EvidenceRecord ORM constraints."""

from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.database.models import Document, DocumentChunk, DocumentVersion, EvidenceRecord
from app.schemas.enums import EvidenceCategory, ExtractionMethod
from app.schemas.evidence import ExtractedEvidenceItem


@pytest.fixture
def sqlite_fk_session():
    """Isolated SQLite session with foreign-key enforcement enabled."""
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


def _seed_doc_version_chunk(db: Session) -> tuple[Document, DocumentVersion, DocumentChunk]:
    doc = Document(
        document_id=str(uuid4()),
        filename="policy.txt",
        file_format="txt",
        file_size_bytes=50,
        sha256="c" * 64,
        document_type="ORIGINAL_POLICY",
        classification_confidence=0.8,
        classification_method="rule_based",
        classification_evidence_span="policy",
        authority_rank=50,
        status="COMPLETED",
        document_metadata={},
    )
    ver = DocumentVersion(
        version_id=str(uuid4()),
        document_id=doc.document_id,
        version_label="v1",
    )
    text = "Employees are entitled to 20 days of annual leave."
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


def test_evidence_category_enum_and_schema_validation() -> None:
    assert len(EvidenceCategory) == 9
    with pytest.raises(PydanticValidationError):
        ExtractedEvidenceItem(
            document_id="d1",
            version_id="v1",
            chunk_id="c1",
            evidence_text="Policy text",
            evidence_category="INVALID_CATEGORY",
            extraction_method=ExtractionMethod.RULE_BASED,
        )
    with pytest.raises(PydanticValidationError):
        ExtractedEvidenceItem(
            document_id="d1",
            version_id="v1",
            chunk_id="c1",
            evidence_text="Policy text",
            evidence_category=EvidenceCategory.POLICY_STATEMENT,
            start_offset=20,
            end_offset=10,
            extraction_method=ExtractionMethod.RULE_BASED,
        )
    with pytest.raises(PydanticValidationError):
        ExtractedEvidenceItem(
            document_id="d1",
            version_id="v1",
            chunk_id="c1",
            evidence_text="Policy text",
            evidence_category=EvidenceCategory.POLICY_STATEMENT,
            extraction_method=ExtractionMethod.RULE_BASED,
            confidence_score=1.5,
        )


def test_evidence_record_enforces_confidence_and_foreign_keys(sqlite_fk_session: Session) -> None:
    doc, ver, chunk = _seed_doc_version_chunk(sqlite_fk_session)

    invalid_confidence = EvidenceRecord(
        evidence_id=str(uuid4()),
        document_id=doc.document_id,
        version_id=ver.version_id,
        chunk_id=chunk.chunk_id,
        evidence_text=chunk.text,
        evidence_sha256="1" * 64,
        evidence_category=EvidenceCategory.EMPLOYEE_INFORMATION.value,
        page_number=1,
        start_offset=0,
        end_offset=len(chunk.text),
        extraction_method=ExtractionMethod.RULE_BASED.value,
        confidence_score=1.2,
        evidence_metadata={},
    )
    sqlite_fk_session.add(invalid_confidence)
    with pytest.raises(IntegrityError):
        sqlite_fk_session.commit()
    sqlite_fk_session.rollback()

    orphan_fk = EvidenceRecord(
        evidence_id=str(uuid4()),
        document_id=str(uuid4()),
        version_id=ver.version_id,
        chunk_id=chunk.chunk_id,
        evidence_text=chunk.text,
        evidence_sha256="2" * 64,
        evidence_category=EvidenceCategory.EMPLOYEE_INFORMATION.value,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        evidence_metadata={},
    )
    sqlite_fk_session.add(orphan_fk)
    with pytest.raises(IntegrityError):
        sqlite_fk_session.commit()
    sqlite_fk_session.rollback()
