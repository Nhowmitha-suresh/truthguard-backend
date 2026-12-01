"""Repository tests for ExtractedClaim and EntityRecord persistence, filtering, and dedup."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.database.models import (
    Document,
    DocumentChunk,
    DocumentVersion,
    EvidenceRecord,
    ExtractedClaim,
)
from app.repositories.claims import (
    EntitySpec,
    compute_claim_sha256,
    count_claims,
    create_claim,
    get_claim_by_id,
    get_claims_by_document,
    get_claims_by_evidence,
    list_claims,
    save_claims_with_entities,
)
from app.repositories.evidence import compute_evidence_sha256
from app.schemas.enums import ClaimType, EntityType, EvidenceCategory, ExtractionMethod


@pytest.fixture
def claim_repo_db():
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


def _seed_parents(db: Session) -> tuple[Document, DocumentVersion, EvidenceRecord]:
    doc = Document(
        document_id=str(uuid4()),
        filename="hr_policy.txt",
        file_format="txt",
        file_size_bytes=200,
        sha256="a" * 64,
        document_type="ORIGINAL_POLICY",
        classification_confidence=0.9,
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
    text = "Employees must submit claims within 30 days. Expense cap is USD 500."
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
        evidence_sha256=compute_evidence_sha256(text, EvidenceCategory.POLICY_STATEMENT.value),
        evidence_category=EvidenceCategory.POLICY_STATEMENT.value,
        page_number=1,
        start_offset=0,
        end_offset=len(text),
        extraction_method=ExtractionMethod.RULE_BASED.value,
        confidence_score=0.8,
        evidence_metadata={},
    )
    db.add_all([doc, ver, chunk, ev])
    db.commit()
    return doc, ver, ev


def test_create_list_filter_and_deduplicate_claims(claim_repo_db: Session) -> None:
    doc, ver, ev = _seed_parents(claim_repo_db)

    c1 = ExtractedClaim(
        claim_id=str(uuid4()),
        document_id=doc.document_id,
        document_version_id=ver.version_id,
        evidence_id=ev.evidence_id,
        subject="Employees",
        predicate="must",
        object_value="submit claims within 30 days",
        claim_text="Employees must submit claims within 30 days.",
        claim_sha256=compute_claim_sha256(
            ev.evidence_id,
            "Employees",
            "must",
            "submit claims within 30 days",
            "Employees must submit claims within 30 days.",
        ),
        claim_type=ClaimType.OBLIGATION.value,
        normalized_value="30",
        normalized_unit="days",
        confidence=0.82,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        claim_metadata={},
    )
    saved_single = create_claim(
        claim_repo_db,
        c1,
        entities=[
            EntitySpec(
                entity_type=EntityType.PERSON.value,
                original_name="Employees",
                normalized_name="employees",
                metadata={},
            )
        ],
    )
    assert get_claim_by_id(claim_repo_db, saved_single.claim_id) is not None
    assert len(get_claims_by_evidence(claim_repo_db, ev.evidence_id)) == 1

    # Bulk save with 1 duplicate + 1 new financial claim
    c1_dup = ExtractedClaim(
        claim_id=str(uuid4()),
        document_id=doc.document_id,
        document_version_id=ver.version_id,
        evidence_id=ev.evidence_id,
        subject="Employees",
        predicate="must",
        object_value="submit claims within 30 days",
        claim_text="Employees must submit claims within 30 days.",
        claim_sha256=c1.claim_sha256,
        claim_type=ClaimType.OBLIGATION.value,
        confidence=0.82,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        claim_metadata={},
    )
    c2 = ExtractedClaim(
        claim_id=str(uuid4()),
        document_id=doc.document_id,
        document_version_id=ver.version_id,
        evidence_id=ev.evidence_id,
        subject="Expense cap",
        predicate="is",
        object_value="USD 500",
        claim_text="Expense cap is USD 500.",
        claim_sha256=compute_claim_sha256(
            ev.evidence_id, "Expense cap", "is", "USD 500", "Expense cap is USD 500."
        ),
        claim_type=ClaimType.FINANCIAL.value,
        normalized_value="500",
        normalized_unit="USD",
        confidence=0.75,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        claim_metadata={},
    )
    saved_bulk, skipped = save_claims_with_entities(
        claim_repo_db,
        doc.document_id,
        [
            (c1_dup, []),
            (
                c2,
                [
                    EntitySpec(
                        entity_type=EntityType.MONEY.value,
                        original_name="USD 500",
                        normalized_name="usd 500",
                        metadata={"amount": "500", "currency": "USD"},
                    )
                ],
            ),
        ],
    )
    assert len(saved_bulk) == 1
    assert skipped == 1

    claim_repo_db.refresh(doc)
    assert doc.claim_count == 2
    assert count_claims(claim_repo_db, document_id=doc.document_id) == 2
    assert len(get_claims_by_document(claim_repo_db, doc.document_id)) == 2
    assert (
        len(list_claims(claim_repo_db, claim_type=ClaimType.FINANCIAL.value, entity_name="usd 500"))
        == 1
    )
    assert len(list_claims(claim_repo_db, offset=0, limit=1)) == 1
