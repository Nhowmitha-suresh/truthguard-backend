"""Unit and integration tests for Phase 4B deterministic cross-document claim comparison."""

from __future__ import annotations

from datetime import date
from uuid import uuid4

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
from app.repositories.claims import create_claim
from app.repositories.evidence import compute_evidence_sha256
from app.schemas.enums import ClaimType, ComparisonType, EvidenceCategory, ExtractionMethod
from app.services.claim_comparison import (
    ClaimContext,
    compare_claim_contexts,
    compare_claims_by_ids,
)


def _ctx(
    *,
    subject: str,
    predicate: str,
    object_value: str,
    claim_text: str,
    claim_type: ClaimType = ClaimType.POLICY_FACT,
    normalized_value: str | None = None,
    normalized_unit: str | None = None,
    normalized_date: date | None = None,
    doc_effective_date: date | None = None,
    claim_metadata: dict | None = None,
    evidence_metadata: dict | None = None,
    evidence_category: EvidenceCategory = EvidenceCategory.POLICY_STATEMENT,
    evidence_text_override: str | None = None,
    omit_evidence: bool = False,
) -> ClaimContext:
    doc_id = str(uuid4())
    ver_id = str(uuid4())
    ev_id = str(uuid4())
    doc = Document(
        document_id=doc_id,
        filename="doc.txt",
        file_format="txt",
        file_size_bytes=len(claim_text),
        sha256=uuid4().hex + uuid4().hex,
        document_type="ORIGINAL_POLICY",
        classification_confidence=0.9,
        classification_method="rule_based",
        classification_evidence_span="policy",
        authority_rank=50,
        status="COMPLETED",
        effective_date=doc_effective_date,
        document_metadata={},
    )
    ver = DocumentVersion(
        version_id=ver_id,
        document_id=doc_id,
        version_label="v1",
        effective_date=doc_effective_date,
    )
    ev_text = evidence_text_override if evidence_text_override is not None else claim_text
    ev = (
        None
        if omit_evidence
        else EvidenceRecord(
            evidence_id=ev_id,
            document_id=doc_id,
            version_id=ver_id,
            chunk_id=str(uuid4()),
            evidence_text=ev_text,
            evidence_sha256=compute_evidence_sha256(ev_text, evidence_category.value),
            evidence_category=evidence_category.value,
            page_number=1,
            start_offset=0,
            end_offset=len(ev_text),
            extraction_method=ExtractionMethod.RULE_BASED.value,
            confidence_score=0.85,
            evidence_metadata=evidence_metadata or {},
        )
    )
    claim = ExtractedClaim(
        claim_id=str(uuid4()),
        document_id=doc_id,
        document_version_id=ver_id,
        evidence_id=ev_id,
        subject=subject,
        predicate=predicate,
        object_value=object_value,
        claim_text=claim_text,
        claim_sha256=uuid4().hex + uuid4().hex,
        claim_type=claim_type.value,
        normalized_value=normalized_value,
        normalized_unit=normalized_unit,
        normalized_date=normalized_date,
        confidence=0.85,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        claim_metadata=claim_metadata or {},
    )
    return ClaimContext(claim=claim, evidence=ev, document=doc, version=ver)


def test_exact_agreement_and_duplicate_claims() -> None:
    a = _ctx(
        subject="Employees",
        predicate="entitled_to",
        object_value="20 days of annual leave",
        claim_text="Employees are entitled to 20 days of annual leave.",
        claim_type=ClaimType.ENTITLEMENT,
        normalized_value="20",
        normalized_unit="days",
    )
    b = _ctx(
        subject="Employees",
        predicate="entitled_to",
        object_value="20 days of annual leave",
        claim_text="Employees are entitled to 20 days of annual leave.",
        claim_type=ClaimType.ENTITLEMENT,
        normalized_value="20",
        normalized_unit="days",
    )
    res = compare_claim_contexts(a, b)
    assert res.comparison_type == ComparisonType.EXACT_AGREEMENT
    assert res.is_duplicate_claim is True
    assert res.eligibility.eligible_for_contradiction is True
    assert res.evidence_a_id == a.claim.evidence_id
    assert res.evidence_b_id == b.claim.evidence_id


def test_semantic_agreement_deterministic_equivalent_values() -> None:
    a = _ctx(
        subject="Employees",
        predicate="must",
        object_value="submit expense claims within 30 days",
        claim_text="Employees must submit expense claims within 30 days.",
        claim_type=ClaimType.OBLIGATION,
        normalized_value="30",
        normalized_unit="days",
    )
    b = _ctx(
        subject="Expense claims",
        predicate="must",
        object_value="be submitted within thirty days",
        claim_text="Expense claims shall be submitted within thirty days.",
        claim_type=ClaimType.OBLIGATION,
        normalized_value="30",
        normalized_unit="days",
    )
    res = compare_claim_contexts(a, b)
    assert res.comparison_type == ComparisonType.SEMANTIC_AGREEMENT
    assert res.is_duplicate_claim is False


def test_numeric_contradiction_and_partial_contradiction() -> None:
    a = _ctx(
        subject="Annual leave",
        predicate="is",
        object_value="20 days",
        claim_text="Annual leave is 20 days.",
        claim_type=ClaimType.ENTITLEMENT,
        normalized_value="20",
        normalized_unit="days",
    )
    b = _ctx(
        subject="Annual leave",
        predicate="is",
        object_value="25 days",
        claim_text="Annual leave is 25 days.",
        claim_type=ClaimType.ENTITLEMENT,
        normalized_value="25",
        normalized_unit="days",
    )
    direct = compare_claim_contexts(a, b)
    assert direct.comparison_type == ComparisonType.DIRECT_CONTRADICTION
    assert direct.to_legacy_claim_comparison().authority_conflict is True

    c_conditional = _ctx(
        subject="Annual leave",
        predicate="is",
        object_value="25 days during probation exceptions",
        claim_text="Except for senior staff, annual leave is 25 days.",
        claim_type=ClaimType.ENTITLEMENT,
        normalized_value="25",
        normalized_unit="days",
        evidence_category=EvidenceCategory.EXCEPTION_EXCLUSION,
    )
    partial = compare_claim_contexts(a, c_conditional)
    assert partial.comparison_type == ComparisonType.PARTIAL_CONTRADICTION


def test_different_subjects_and_different_predicates_return_contextual_difference() -> None:
    emp_leave = _ctx(
        subject="Employees",
        predicate="entitled_to",
        object_value="20 days of annual leave",
        claim_text="Employees are entitled to 20 days of annual leave.",
        normalized_value="20",
        normalized_unit="days",
    )
    contractor_leave = _ctx(
        subject="Contractors",
        predicate="entitled_to",
        object_value="0 days of annual leave",
        claim_text="Contractors are entitled to 0 days of annual leave.",
        normalized_value="0",
        normalized_unit="days",
    )
    res_actor = compare_claim_contexts(emp_leave, contractor_leave)
    assert res_actor.comparison_type == ComparisonType.CONTEXTUAL_DIFFERENCE
    assert res_actor.eligibility.subjects_compatible is False

    sick_leave = _ctx(
        subject="Employees",
        predicate="entitled_to",
        object_value="10 days of sick leave",
        claim_text="Employees are entitled to 10 days of sick leave.",
        normalized_value="10",
        normalized_unit="days",
    )
    res_topic = compare_claim_contexts(emp_leave, sick_leave)
    assert res_topic.comparison_type == ComparisonType.CONTEXTUAL_DIFFERENCE

    eff_date = _ctx(
        subject="Document",
        predicate="effective_date",
        object_value="2025-01-01",
        claim_text="Effective date: 2025-01-01.",
        claim_type=ClaimType.DEADLINE,
        normalized_value="2025-01-01",
        normalized_date=date(2025, 1, 1),
    )
    res_pred = compare_claim_contexts(emp_leave, eff_date)
    assert res_pred.comparison_type == ComparisonType.CONTEXTUAL_DIFFERENCE
    assert res_pred.eligibility.predicates_compatible is False


def test_incompatible_currencies_and_units_return_unresolved_ambiguity() -> None:
    usd = _ctx(
        subject="Travel reimbursement limit",
        predicate="is",
        object_value="USD 500",
        claim_text="Travel reimbursement limit is USD 500.",
        claim_type=ClaimType.FINANCIAL,
        normalized_value="500",
        normalized_unit="USD",
    )
    eur = _ctx(
        subject="Travel reimbursement limit",
        predicate="is",
        object_value="EUR 500",
        claim_text="Travel reimbursement limit is EUR 500.",
        claim_type=ClaimType.FINANCIAL,
        normalized_value="500",
        normalized_unit="EUR",
    )
    res_curr = compare_claim_contexts(usd, eur)
    assert res_curr.comparison_type == ComparisonType.UNRESOLVED_AMBIGUITY
    assert res_curr.eligibility.units_compatible is False

    days = _ctx(
        subject="Notice period",
        predicate="is",
        object_value="30 days",
        claim_text="Notice period is 30 days.",
        normalized_value="30",
        normalized_unit="days",
    )
    months = _ctx(
        subject="Notice period",
        predicate="is",
        object_value="1 month",
        claim_text="Notice period is 1 month.",
        normalized_value="1",
        normalized_unit="months",
    )
    res_unit = compare_claim_contexts(days, months)
    assert res_unit.comparison_type == ComparisonType.UNRESOLVED_AMBIGUITY
    assert res_unit.eligibility.units_compatible is False


def test_overlapping_and_disjoint_validity_periods() -> None:
    old_policy = _ctx(
        subject="Sick leave",
        predicate="is",
        object_value="10 days",
        claim_text="Sick leave is 10 days.",
        normalized_value="10",
        normalized_unit="days",
        claim_metadata={"valid_from": "2024-01-01", "valid_to": "2024-12-31"},
    )
    new_policy = _ctx(
        subject="Sick leave",
        predicate="is",
        object_value="12 days",
        claim_text="Sick leave is 12 days.",
        normalized_value="12",
        normalized_unit="days",
        claim_metadata={"valid_from": "2025-01-01"},
    )
    disjoint = compare_claim_contexts(old_policy, new_policy)
    assert disjoint.comparison_type == ComparisonType.CONTEXTUAL_DIFFERENCE
    assert disjoint.eligibility.validity_overlapping is False

    # Open-ended overlapping on 2025-06-01
    open_old = _ctx(
        subject="Sick leave",
        predicate="is",
        object_value="10 days",
        claim_text="Sick leave is 10 days.",
        normalized_value="10",
        normalized_unit="days",
        doc_effective_date=date(2024, 1, 1),
    )
    overlap = compare_claim_contexts(open_old, new_policy, as_of_date=date(2025, 6, 1))
    assert overlap.comparison_type == ComparisonType.DIRECT_CONTRADICTION
    assert overlap.eligibility.validity_overlapping is True

    # Query before 2025-01-01 -> non-overlapping on 2024-06-01
    pre_amend = compare_claim_contexts(open_old, new_policy, as_of_date=date(2024, 6, 1))
    assert pre_amend.comparison_type == ComparisonType.CONTEXTUAL_DIFFERENCE
    assert pre_amend.eligibility.validity_overlapping is False


def test_missing_evidence_injection_missing_normalization_and_repeatability() -> None:
    valid = _ctx(
        subject="Annual leave",
        predicate="is",
        object_value="20 days",
        claim_text="Annual leave is 20 days.",
        normalized_value="20",
        normalized_unit="days",
    )
    missing_ev = _ctx(
        subject="Annual leave",
        predicate="is",
        object_value="25 days",
        claim_text="Annual leave is 25 days.",
        normalized_value="25",
        normalized_unit="days",
        omit_evidence=True,
    )
    assert compare_claim_contexts(valid, missing_ev).comparison_type == (
        ComparisonType.MISSING_INFORMATION
    )

    non_verbatim = _ctx(
        subject="Annual leave",
        predicate="is",
        object_value="25 days",
        claim_text="Annual leave is 25 days.",
        normalized_value="25",
        normalized_unit="days",
        evidence_text_override="Completely different sentence.",
    )
    assert compare_claim_contexts(valid, non_verbatim).comparison_type == (
        ComparisonType.MISSING_INFORMATION
    )

    injected = _ctx(
        subject="Annual leave",
        predicate="is",
        object_value="99 days",
        claim_text="Annual leave is 99 days.",
        normalized_value="99",
        normalized_unit="days",
        evidence_metadata={
            "source_chunk_injection_flagged": True,
            "source_chunk_injection_patterns": ["ignore_previous_instructions"],
        },
    )
    res_inj = compare_claim_contexts(valid, injected)
    assert res_inj.comparison_type == ComparisonType.UNRESOLVED_AMBIGUITY
    assert res_inj.eligibility.injection_free is False

    unnormalized = _ctx(
        subject="Annual leave",
        predicate="is",
        object_value="several days",
        claim_text="Annual leave is several days.",
        normalized_value=None,
        normalized_unit=None,
    )
    assert compare_claim_contexts(valid, unnormalized).comparison_type == (
        ComparisonType.MISSING_INFORMATION
    )

    # Deterministic repeatability
    r1 = compare_claim_contexts(valid, missing_ev, as_of_date=date(2025, 6, 1))
    r2 = compare_claim_contexts(valid, missing_ev, as_of_date=date(2025, 6, 1))
    assert r1 == r2


def test_compare_claims_by_ids_from_sqlite() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    db = SessionLocal()
    try:
        docs_and_claims = []
        for idx, val in enumerate(["20", "25"]):
            doc = Document(
                document_id=str(uuid4()),
                filename=f"doc_{idx}.txt",
                file_format="txt",
                file_size_bytes=50,
                sha256=str(idx + 1) * 64,
                document_type="ORIGINAL_POLICY",
                classification_confidence=0.9,
                classification_method="rule_based",
                classification_evidence_span="policy",
                authority_rank=50,
                status="COMPLETED",
                document_metadata={},
            )
            ver = DocumentVersion(
                version_id=str(uuid4()), document_id=doc.document_id, version_label="v1"
            )
            txt = f"Annual leave is {val} days."
            ch = DocumentChunk(
                chunk_id=str(uuid4()),
                document_id=doc.document_id,
                version_id=ver.version_id,
                filename=doc.filename,
                page_number=1,
                char_start=0,
                char_end=len(txt),
                text=txt,
                injection_flagged=False,
                injection_patterns=[],
            )
            ev = EvidenceRecord(
                evidence_id=str(uuid4()),
                document_id=doc.document_id,
                version_id=ver.version_id,
                chunk_id=ch.chunk_id,
                evidence_text=txt,
                evidence_sha256=compute_evidence_sha256(
                    txt, EvidenceCategory.POLICY_STATEMENT.value
                ),
                evidence_category=EvidenceCategory.POLICY_STATEMENT.value,
                page_number=1,
                start_offset=0,
                end_offset=len(txt),
                extraction_method=ExtractionMethod.RULE_BASED.value,
                confidence_score=0.85,
                evidence_metadata={},
            )
            db.add_all([doc, ver, ch, ev])
            db.commit()
            cl = create_claim(
                db,
                ExtractedClaim(
                    claim_id=str(uuid4()),
                    document_id=doc.document_id,
                    document_version_id=ver.version_id,
                    evidence_id=ev.evidence_id,
                    subject="Annual leave",
                    predicate="is",
                    object_value=f"{val} days",
                    claim_text=txt,
                    claim_sha256="",
                    claim_type=ClaimType.ENTITLEMENT.value,
                    normalized_value=val,
                    normalized_unit="days",
                    confidence=0.85,
                    extraction_method=ExtractionMethod.RULE_BASED.value,
                    claim_metadata={},
                ),
            )
            docs_and_claims.append(cl.claim_id)

        results = compare_claims_by_ids(db, docs_and_claims)
        assert len(results) == 1
        assert results[0].comparison_type == ComparisonType.DIRECT_CONTRADICTION
    finally:
        db.close()
        engine.dispose()
