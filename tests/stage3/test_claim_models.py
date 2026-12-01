"""ORM model tests for ExtractedClaim, EntityRecord, constraints, and relationships."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.database.models import (
    Document,
    DocumentChunk,
    DocumentVersion,
    EntityRecord,
    EvidenceRecord,
    ExtractedClaim,
)
from app.repositories.claims import compute_claim_sha256
from app.repositories.evidence import compute_evidence_sha256
from app.schemas.enums import ClaimType, EntityType, EvidenceCategory, ExtractionMethod


@pytest.fixture
def fk_session():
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


def _seed_evidence(db: Session) -> tuple[Document, DocumentVersion, EvidenceRecord]:
    doc = Document(
        document_id=str(uuid4()),
        filename="policy.txt",
        file_format="txt",
        file_size_bytes=80,
        sha256="f" * 64,
        document_type="ORIGINAL_POLICY",
        classification_confidence=0.85,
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
    ev = EvidenceRecord(
        evidence_id=str(uuid4()),
        document_id=doc.document_id,
        version_id=ver.version_id,
        chunk_id=chunk.chunk_id,
        evidence_text=text,
        evidence_sha256=compute_evidence_sha256(text, EvidenceCategory.EMPLOYEE_INFORMATION.value),
        evidence_category=EvidenceCategory.EMPLOYEE_INFORMATION.value,
        page_number=1,
        start_offset=0,
        end_offset=len(text),
        extraction_method=ExtractionMethod.RULE_BASED.value,
        confidence_score=0.85,
        evidence_metadata={},
    )
    db.add_all([doc, ver, chunk, ev])
    db.commit()
    return doc, ver, ev


def test_claim_and_entity_relationships_and_constraints(fk_session: Session) -> None:
    doc, ver, ev = _seed_evidence(fk_session)

    ent = EntityRecord(
        entity_id=str(uuid4()),
        entity_type=EntityType.PERSON.value,
        original_name="Employees",
        normalized_name="employees",
        entity_metadata={},
    )
    claim_hash = compute_claim_sha256(
        ev.evidence_id, "Employees", "entitled_to", "20 days of annual leave", ev.evidence_text
    )
    claim = ExtractedClaim(
        claim_id=str(uuid4()),
        document_id=doc.document_id,
        document_version_id=ver.version_id,
        evidence_id=ev.evidence_id,
        subject="Employees",
        predicate="entitled_to",
        object_value="20 days of annual leave",
        claim_text=ev.evidence_text,
        claim_sha256=claim_hash,
        claim_type=ClaimType.ENTITLEMENT.value,
        normalized_value="20",
        normalized_unit="days",
        confidence=0.86,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        claim_metadata={},
        entities=[ent],
    )
    fk_session.add(claim)
    fk_session.commit()
    fk_session.refresh(claim)

    assert len(claim.entities) == 1
    assert claim.entities[0].normalized_name == "employees"
    assert claim.evidence.evidence_id == ev.evidence_id

    # Duplicate (evidence_id, claim_sha256) rejected
    dup_claim = ExtractedClaim(
        claim_id=str(uuid4()),
        document_id=doc.document_id,
        document_version_id=ver.version_id,
        evidence_id=ev.evidence_id,
        subject="Employees",
        predicate="entitled_to",
        object_value="20 days of annual leave",
        claim_text=ev.evidence_text,
        claim_sha256=claim_hash,
        claim_type=ClaimType.ENTITLEMENT.value,
        confidence=0.86,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        claim_metadata={},
    )
    fk_session.add(dup_claim)
    with pytest.raises(IntegrityError):
        fk_session.commit()
    fk_session.rollback()

    # Invalid confidence rejected
    bad_conf = ExtractedClaim(
        claim_id=str(uuid4()),
        document_id=doc.document_id,
        document_version_id=ver.version_id,
        evidence_id=ev.evidence_id,
        subject="Employees",
        predicate="entitled_to",
        object_value="other",
        claim_text="other",
        claim_sha256="9" * 64,
        claim_type=ClaimType.ENTITLEMENT.value,
        confidence=1.5,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        claim_metadata={},
    )
    fk_session.add(bad_conf)
    with pytest.raises(IntegrityError):
        fk_session.commit()
    fk_session.rollback()

    # Orphan FK rejected
    orphan = ExtractedClaim(
        claim_id=str(uuid4()),
        document_id=str(uuid4()),
        document_version_id=ver.version_id,
        evidence_id=ev.evidence_id,
        subject="Employees",
        predicate="is",
        object_value="valid",
        claim_text="valid",
        claim_sha256="8" * 64,
        claim_type=ClaimType.POLICY_FACT.value,
        confidence=0.7,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        claim_metadata={},
    )
    fk_session.add(orphan)
    with pytest.raises(IntegrityError):
        fk_session.commit()
    fk_session.rollback()
