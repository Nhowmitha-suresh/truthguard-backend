"""ORM and repository tests for DocumentRelationship and AmendmentRecord referential integrity."""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.database.models import (
    AmendmentRecord,
    Document,
    DocumentChunk,
    DocumentRelationship,
    DocumentVersion,
    EvidenceRecord,
    ExtractedClaim,
)
from app.repositories.amendments import (
    compute_amendment_sha256,
    count_amendments,
    create_amendment,
    list_amendments,
    save_amendments,
)
from app.repositories.claims import compute_claim_sha256
from app.repositories.evidence import compute_evidence_sha256
from app.repositories.relationships import (
    compute_relationship_sha256,
    count_relationships,
    create_relationship,
    list_relationships,
    save_relationships,
)
from app.schemas.enums import (
    AmendmentOperation,
    ClaimType,
    EvidenceCategory,
    ExtractionMethod,
    GraphEdgeType,
    RelationshipBasis,
)


@pytest.fixture
def fk_db():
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


def _seed_two_docs(db: Session):
    d1 = Document(
        document_id=str(uuid4()),
        filename="HR_Policy_v1.txt",
        file_format="txt",
        file_size_bytes=100,
        sha256="1" * 64,
        document_type="ORIGINAL_POLICY",
        classification_confidence=0.9,
        classification_method="rule_based",
        classification_evidence_span="policy",
        authority_rank=50,
        status="COMPLETED",
        effective_date=date(2024, 1, 1),
        document_metadata={},
    )
    d2 = Document(
        document_id=str(uuid4()),
        filename="Amendment_01.txt",
        file_format="txt",
        file_size_bytes=90,
        sha256="2" * 64,
        document_type="AMENDMENT",
        classification_confidence=0.9,
        classification_method="rule_based",
        classification_evidence_span="amendment",
        authority_rank=60,
        status="COMPLETED",
        effective_date=date(2025, 3, 1),
        document_metadata={},
    )
    v1 = DocumentVersion(version_id=str(uuid4()), document_id=d1.document_id, version_label="v1")
    v2 = DocumentVersion(version_id=str(uuid4()), document_id=d2.document_id, version_label="v1")

    t1 = "Clause 4.2: Remote work is 2 days per week."
    t2 = "Amendment 1: Clause 4.2 changes from 2 days to 3 days per week."
    c1 = DocumentChunk(
        chunk_id=str(uuid4()),
        document_id=d1.document_id,
        version_id=v1.version_id,
        filename=d1.filename,
        page_number=1,
        clause_id="4.2",
        char_start=0,
        char_end=len(t1),
        text=t1,
        injection_flagged=False,
        injection_patterns=[],
    )
    c2 = DocumentChunk(
        chunk_id=str(uuid4()),
        document_id=d2.document_id,
        version_id=v2.version_id,
        filename=d2.filename,
        page_number=1,
        clause_id="4.2",
        char_start=0,
        char_end=len(t2),
        text=t2,
        injection_flagged=False,
        injection_patterns=[],
    )
    e1 = EvidenceRecord(
        evidence_id=str(uuid4()),
        document_id=d1.document_id,
        version_id=v1.version_id,
        chunk_id=c1.chunk_id,
        evidence_text=t1,
        evidence_sha256=compute_evidence_sha256(t1, EvidenceCategory.POLICY_STATEMENT.value),
        evidence_category=EvidenceCategory.POLICY_STATEMENT.value,
        page_number=1,
        start_offset=0,
        end_offset=len(t1),
        extraction_method=ExtractionMethod.RULE_BASED.value,
        confidence_score=0.85,
        evidence_metadata={},
    )
    e2 = EvidenceRecord(
        evidence_id=str(uuid4()),
        document_id=d2.document_id,
        version_id=v2.version_id,
        chunk_id=c2.chunk_id,
        evidence_text=t2,
        evidence_sha256=compute_evidence_sha256(t2, EvidenceCategory.AMENDMENT.value),
        evidence_category=EvidenceCategory.AMENDMENT.value,
        page_number=1,
        start_offset=0,
        end_offset=len(t2),
        extraction_method=ExtractionMethod.RULE_BASED.value,
        confidence_score=0.88,
        evidence_metadata={},
    )
    cl1 = ExtractedClaim(
        claim_id=str(uuid4()),
        document_id=d1.document_id,
        document_version_id=v1.version_id,
        evidence_id=e1.evidence_id,
        subject="Remote work",
        predicate="is",
        object_value="2 days per week",
        claim_text=t1,
        claim_sha256=compute_claim_sha256(
            e1.evidence_id, "Remote work", "is", "2 days per week", t1
        ),
        claim_type=ClaimType.POLICY_FACT.value,
        normalized_value="2",
        normalized_unit="days",
        confidence=0.85,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        claim_metadata={},
    )
    cl2 = ExtractedClaim(
        claim_id=str(uuid4()),
        document_id=d2.document_id,
        document_version_id=v2.version_id,
        evidence_id=e2.evidence_id,
        subject="Clause 4.2",
        predicate="changes_to",
        object_value="3 days per week",
        claim_text=t2,
        claim_sha256=compute_claim_sha256(
            e2.evidence_id, "Clause 4.2", "changes_to", "3 days per week", t2
        ),
        claim_type=ClaimType.AMENDMENT.value,
        normalized_value="3",
        normalized_unit="days",
        confidence=0.88,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        claim_metadata={},
    )
    db.add_all([d1, d2, v1, v2, c1, c2, e1, e2, cl1, cl2])
    db.commit()
    return d1, d2, v1, v2, e1, e2, cl1, cl2


def test_relationship_constraints_enforce_single_source_target_and_fks(fk_db: Session) -> None:
    d1, d2, _v1, _v2, _e1, e2, _cl1, _cl2 = _seed_two_docs(fk_db)

    # Zero source FKs violates ck_doc_rel_single_source
    no_src = DocumentRelationship(
        relationship_id=str(uuid4()),
        target_document_id=d1.document_id,
        evidence_id=e2.evidence_id,
        evidence_reference="Amendment_01.txt p.1",
        relationship_type=GraphEdgeType.AMENDS.value,
        relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE.value,
        relationship_sha256="a" * 64,
        relationship_metadata={},
    )
    fk_db.add(no_src)
    with pytest.raises(IntegrityError):
        fk_db.commit()
    fk_db.rollback()

    # Multiple source FKs violates ck_doc_rel_single_source
    two_srcs = DocumentRelationship(
        relationship_id=str(uuid4()),
        source_document_id=d2.document_id,
        source_version_id=_v2.version_id,
        target_document_id=d1.document_id,
        evidence_id=e2.evidence_id,
        evidence_reference="Amendment_01.txt p.1",
        relationship_type=GraphEdgeType.AMENDS.value,
        relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE.value,
        relationship_sha256="b" * 64,
        relationship_metadata={},
    )
    fk_db.add(two_srcs)
    with pytest.raises(IntegrityError):
        fk_db.commit()
    fk_db.rollback()

    # Orphan evidence FK rejected
    bad_ev = DocumentRelationship(
        relationship_id=str(uuid4()),
        source_document_id=d2.document_id,
        target_document_id=d1.document_id,
        evidence_id=str(uuid4()),
        evidence_reference="missing",
        relationship_type=GraphEdgeType.AMENDS.value,
        relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE.value,
        relationship_sha256="c" * 64,
        relationship_metadata={},
    )
    fk_db.add(bad_ev)
    with pytest.raises(IntegrityError):
        fk_db.commit()
    fk_db.rollback()


def test_relationship_and_amendment_repositories_save_and_deduplicate(fk_db: Session) -> None:
    d1, d2, _v1, v2, _e1, e2, _cl1, _cl2 = _seed_two_docs(fk_db)

    rel = DocumentRelationship(
        relationship_id=str(uuid4()),
        source_document_id=d2.document_id,
        target_document_id=d1.document_id,
        target_clause_id="4.2",
        evidence_id=e2.evidence_id,
        evidence_reference="Amendment_01.txt p.1",
        relationship_type=GraphEdgeType.AMENDS.value,
        relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE.value,
        relationship_sha256="",
        confidence=0.9,
        relationship_metadata={},
    )
    saved_rel = create_relationship(fk_db, rel)
    assert count_relationships(fk_db, document_id=d1.document_id) == 1
    assert len(list_relationships(fk_db, relationship_type=GraphEdgeType.AMENDS.value)) == 1

    dup_rel = DocumentRelationship(
        relationship_id=str(uuid4()),
        source_document_id=d2.document_id,
        target_document_id=d1.document_id,
        target_clause_id="4.2",
        evidence_id=e2.evidence_id,
        evidence_reference="Amendment_01.txt p.1",
        relationship_type=GraphEdgeType.AMENDS.value,
        relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE.value,
        relationship_sha256=compute_relationship_sha256(
            source_document_id=d2.document_id,
            source_version_id=None,
            source_claim_id=None,
            source_clause_id=None,
            target_document_id=d1.document_id,
            target_version_id=None,
            target_claim_id=None,
            target_clause_id="4.2",
            relationship_type=GraphEdgeType.AMENDS.value,
            evidence_id=e2.evidence_id,
        ),
        relationship_metadata={},
    )
    assert saved_rel.relationship_sha256 == dup_rel.relationship_sha256
    newly_saved, skipped = save_relationships(fk_db, [dup_rel])
    assert newly_saved == []
    assert skipped == 1

    am = AmendmentRecord(
        amendment_id=str(uuid4()),
        amendment_document_id=d2.document_id,
        amendment_version_id=v2.version_id,
        evidence_id=e2.evidence_id,
        target_document_id=d1.document_id,
        target_document_ref="HR_Policy_v1.txt",
        target_clause="4.2",
        entity="Employee",
        attribute="remote_work",
        operation=AmendmentOperation.MODIFY.value,
        scope="clause",
        original_value="2",
        new_value="3",
        unit="days",
        effective_date=date(2025, 3, 1),
        source_reference=e2.evidence_text,
        page_number=1,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        confidence=0.9,
        flags=[],
        amendment_sha256="",
    )
    create_amendment(fk_db, am)
    assert count_amendments(fk_db, target_document_id=d1.document_id, target_clause="4.2") == 1
    assert len(list_amendments(fk_db, amendment_document_id=d2.document_id)) == 1

    dup_am = AmendmentRecord(
        amendment_id=str(uuid4()),
        amendment_document_id=d2.document_id,
        amendment_version_id=v2.version_id,
        evidence_id=e2.evidence_id,
        target_document_id=d1.document_id,
        target_document_ref="HR_Policy_v1.txt",
        target_clause="4.2",
        operation=AmendmentOperation.MODIFY.value,
        new_value="3",
        source_reference=e2.evidence_text,
        page_number=1,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        confidence=0.9,
        flags=[],
        amendment_sha256=compute_amendment_sha256(
            evidence_id=e2.evidence_id,
            target_document_ref="HR_Policy_v1.txt",
            target_clause="4.2",
            operation=AmendmentOperation.MODIFY.value,
            new_value="3",
        ),
    )
    saved_ams, skipped_ams = save_amendments(fk_db, [dup_am])
    assert saved_ams == []
    assert skipped_ams == 1
