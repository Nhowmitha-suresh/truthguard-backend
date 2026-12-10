"""Service layer for Human Review Queue & overlay decision auditing."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.database.models.document import utc_now
from app.database.models.review import HumanReviewCase
from app.exceptions import ConflictError, NotFoundError
from app.repositories.audit import record_audit_event
from app.repositories.documents import get_document_by_id
from app.repositories.review import (
    count_review_cases,
    create_review_case,
    get_review_case_by_id,
    get_review_case_by_verification_id,
    list_review_cases,
)
from app.repositories.verification import get_verification_by_id
from app.schemas.enums import (
    AbstentionReasonCode,
    HumanReviewDecision,
    ReviewStatus,
    VerificationDecision,
)
from app.schemas.review import (
    HumanReviewCaseSchema,
    HumanReviewDecisionRequest,
    HumanReviewListResponse,
)


def to_review_case_schema(row: HumanReviewCase) -> HumanReviewCaseSchema:
    """Convert ORM HumanReviewCase into canonical API schema."""
    return HumanReviewCaseSchema(
        review_id=row.review_id,
        verification_id=row.verification_id,
        query=row.query,
        conflicting_claims=list(row.conflicting_claims or []),
        evidence_passages=list(row.evidence_passages or []),
        document_references=list(row.document_references or []),
        amendment_interpretation=dict(row.amendment_interpretation or {}),
        reason_codes=[AbstentionReasonCode(code) for code in (row.reason_codes or [])],
        ai_recommendation=VerificationDecision(row.ai_recommendation),
        status=ReviewStatus(row.status),
        reviewer_decision=(
            HumanReviewDecision(row.reviewer_decision) if row.reviewer_decision else None
        ),
        reviewer_explanation=row.reviewer_explanation,
        reviewed_by=row.reviewed_by,
        created_at=row.created_at,
        reviewed_at=row.reviewed_at,
    )


def ensure_review_case_for_verification(
    db: Session,
    verification_id: str,
    *,
    reasoning_id: str | None = None,
    actor: str = "system",
) -> HumanReviewCaseSchema:
    """Create or return an existing HumanReviewCase for a verification run."""
    verification = get_verification_by_id(db, verification_id)
    if verification is None:
        raise NotFoundError(
            "Verification record not found.",
            details={"verification_id": verification_id},
        )

    existing = get_review_case_by_verification_id(db, verification_id)
    if existing is not None:
        if reasoning_id and not existing.reasoning_id:
            existing.reasoning_id = reasoning_id
            db.commit()
            db.refresh(existing)
        return to_review_case_schema(existing)

    doc_refs: list[dict] = []
    seen_docs: set[str] = set()
    for link in verification.document_links:
        if link.document_id in seen_docs:
            continue
        seen_docs.add(link.document_id)
        doc = get_document_by_id(db, link.document_id)
        doc_refs.append(
            {
                "document_id": link.document_id,
                "filename": doc.filename if doc else None,
                "document_type": doc.document_type if doc else None,
                "authority_rank": doc.authority_rank if doc else None,
                "role": link.role,
            }
        )

    claim_refs = [
        {
            "claim_id": link.claim_id,
            "evidence_id": link.evidence_id,
            "role": link.role,
            "claim_text": link.claim.claim_text if getattr(link, "claim", None) else None,
        }
        for link in verification.claim_links
    ]

    ev_refs = [
        {
            "evidence_id": link.evidence_id,
            "document_id": link.document_id,
            "amendment_id": link.amendment_id,
            "provenance_valid": link.provenance_valid,
            "injection_flagged": link.injection_flagged,
            "role": link.role,
            "evidence_text": (
                link.evidence.evidence_text if getattr(link, "evidence", None) else None
            ),
        }
        for link in verification.evidence_links
    ]

    case = HumanReviewCase(
        review_id=str(uuid4()),
        verification_id=verification_id,
        reasoning_id=reasoning_id,
        query=verification.query,
        conflicting_claims=claim_refs,
        evidence_passages=ev_refs,
        document_references=doc_refs,
        amendment_interpretation=dict(verification.gate_summary or {}),
        reason_codes=list(verification.reason_codes or []),
        ai_recommendation=verification.decision,
        status=ReviewStatus.PENDING.value,
    )
    saved = create_review_case(db, case)
    if inspect(db.connection()).has_table("audit_events"):
        record_audit_event(
            db,
            entity_type="human_review_case",
            entity_id=saved.review_id,
            action="HUMAN_REVIEW_ENQUEUED",
            actor=actor,
            payload={
                "verification_id": verification_id,
                "ai_recommendation": verification.decision,
                "reason_codes": list(verification.reason_codes or []),
            },
        )
    return to_review_case_schema(saved)


def get_review_case_detail(db: Session, review_id: str) -> HumanReviewCaseSchema:
    """Retrieve a single HumanReviewCase by ID."""
    row = get_review_case_by_id(db, review_id)
    if row is None:
        raise NotFoundError("Human review case not found.", details={"review_id": review_id})
    return to_review_case_schema(row)


def list_review_cases_paginated(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 20,
    status: ReviewStatus | None = None,
    ai_recommendation: VerificationDecision | None = None,
) -> HumanReviewListResponse:
    """List human review queue cases paginated and filtered."""
    status_val = status.value if status is not None else None
    rec_val = ai_recommendation.value if ai_recommendation is not None else None
    rows = list_review_cases(
        db,
        offset=offset,
        limit=limit,
        status=status_val,
        ai_recommendation=rec_val,
    )
    total = count_review_cases(db, status=status_val, ai_recommendation=rec_val)
    return HumanReviewListResponse(
        items=[to_review_case_schema(row) for row in rows],
        total=total,
        offset=offset,
        limit=limit,
    )


def submit_review_decision(
    db: Session,
    review_id: str,
    request: HumanReviewDecisionRequest,
    *,
    reviewer_actor: str | None = None,
    actor_role: str | None = None,
    request_id: str | None = None,
    ip_address: str | None = None,
) -> HumanReviewCaseSchema:
    """Record human reviewer overlay decision without mutating underlying verification run."""
    row = get_review_case_by_id(db, review_id)
    if row is None:
        raise NotFoundError("Human review case not found.", details={"review_id": review_id})
    if row.status == ReviewStatus.COMPLETED.value:
        raise ConflictError(
            "Human review case already completed.",
            details={"review_id": review_id, "reviewed_by": row.reviewed_by},
        )

    actor_name = (reviewer_actor or request.reviewer_id or "reviewer").strip()
    now = utc_now()
    row.status = ReviewStatus.COMPLETED.value
    row.reviewer_decision = request.decision.value
    row.reviewer_explanation = request.explanation
    row.reviewed_by = actor_name
    row.reviewed_at = now
    db.flush()

    if inspect(db.connection()).has_table("audit_events"):
        record_audit_event(
            db,
            entity_type="human_review_case",
            entity_id=row.review_id,
            action="HUMAN_REVIEW_DECISION_SUBMITTED",
            actor=actor_name,
            actor_role=actor_role,
            request_id=request_id,
            ip_address=ip_address,
            payload={
                "verification_id": row.verification_id,
                "ai_recommendation": row.ai_recommendation,
                "reviewer_decision": request.decision.value,
                "explanation_length": len(request.explanation),
            },
            commit=False,
        )

    db.commit()
    db.refresh(row)
    return to_review_case_schema(row)
