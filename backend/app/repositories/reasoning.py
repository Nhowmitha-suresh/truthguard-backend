"""Database repository for Phase 5 persisted AIReasoningRecord rows and evidence links."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.database.models.claim import ExtractedClaim
from app.database.models.document import Document, DocumentVersion
from app.database.models.evidence import EvidenceRecord
from app.database.models.reasoning import AIReasoningEvidenceLink, AIReasoningRecord
from app.database.models.verification import VerificationRecord
from app.exceptions import ValidationError
from app.schemas.enums import (
    ABSTENTION_PRECEDENCE,
    AbstentionReasonCode,
    ComparisonType,
    ExecutionMode,
    ProcessingStatus,
    VerificationDecision,
)
from app.schemas.reasoning import (
    EvidenceDirectness,
    EvidenceStance,
    GroundedEvidenceLink,
    ReasoningClassification,
    ReasoningExplanation,
    ReasoningRecordResponse,
    ReasoningType,
)

_PRECEDENCE_INDEX = {code.value: idx for idx, code in enumerate(ABSTENTION_PRECEDENCE)}


def validate_reasoning_record_invariants(
    db: Session,
    record: AIReasoningRecord,
    evidence_links: list[AIReasoningEvidenceLink],
) -> None:
    """Validate safety invariants and relational provenance before atomic commit."""
    if not (0.0 <= record.ai_confidence <= 1.0):
        raise ValidationError(
            "ai_confidence must remain between 0.0 and 1.0.",
            details={"ai_confidence": record.ai_confidence},
        )

    raw_codes = list(record.reason_codes or [])
    valid_codes = {code.value for code in AbstentionReasonCode}
    for code in raw_codes:
        if code not in valid_codes:
            raise ValidationError("Invalid abstention reason code.", details={"reason_code": code})

    if len(raw_codes) != len(set(raw_codes)):
        raise ValidationError("reason_codes must not contain duplicates.")

    expected_order = sorted(
        raw_codes,
        key=lambda c: _PRECEDENCE_INDEX.get(c, len(ABSTENTION_PRECEDENCE)),
    )
    if raw_codes != expected_order:
        raise ValidationError(
            "reason_codes must follow ABSTENTION_PRECEDENCE.",
            details={"reason_codes": raw_codes, "expected": expected_order},
        )

    expected_primary = raw_codes[0] if raw_codes else None
    if record.primary_abstention_reason != expected_primary:
        raise ValidationError(
            "primary_abstention_reason must match first code in ordered reason_codes."
        )

    if record.classification == ReasoningClassification.SUPPORTED.value and (
        bool(record.injection_flagged) or record.primary_abstention_reason is not None
    ):
        raise ValidationError(
            "SUPPORTED classification cannot coexist with injection flags or abstention reasons."
        )

    if (
        record.verification_id is not None
        and db.get(VerificationRecord, record.verification_id) is None
    ):
        raise ValidationError(
            "Referenced verification_id does not exist.",
            details={"verification_id": record.verification_id},
        )
    if (
        record.primary_claim_id is not None
        and db.get(ExtractedClaim, record.primary_claim_id) is None
    ):
        raise ValidationError(
            "Referenced primary_claim_id does not exist.",
            details={"primary_claim_id": record.primary_claim_id},
        )

    for link in evidence_links:
        ev = db.get(EvidenceRecord, link.evidence_id)
        if ev is None:
            raise ValidationError(
                "Referenced evidence_id does not exist.",
                details={"evidence_id": link.evidence_id},
            )
        doc = db.get(Document, link.document_id)
        if doc is None:
            raise ValidationError(
                "Referenced document_id does not exist.",
                details={"document_id": link.document_id},
            )
        ver = db.get(DocumentVersion, link.version_id)
        if ver is None or ver.document_id != link.document_id:
            raise ValidationError(
                "Referenced version_id is missing or does not belong to document_id.",
                details={"version_id": link.version_id, "document_id": link.document_id},
            )
        if ev.document_id != link.document_id or ev.version_id != link.version_id:
            raise ValidationError(
                "EvidenceRecord document/version does not match reasoning evidence link.",
                details={"evidence_id": link.evidence_id},
            )


def create_reasoning_record(
    db: Session,
    record: AIReasoningRecord,
    *,
    evidence_links: list[AIReasoningEvidenceLink],
) -> AIReasoningRecord:
    """Persist an AIReasoningRecord and its typed evidence links atomically."""
    validate_reasoning_record_invariants(db, record, evidence_links)
    try:
        db.add(record)
        if evidence_links:
            db.add_all(evidence_links)
        db.commit()
        persisted = get_reasoning_by_id(db, record.reasoning_id)
        return persisted or record
    except Exception:
        db.rollback()
        raise


def get_reasoning_by_id(db: Session, reasoning_id: str) -> AIReasoningRecord | None:
    """Retrieve a single persisted AIReasoningRecord with eagerly loaded links."""
    statement = (
        select(AIReasoningRecord)
        .options(selectinload(AIReasoningRecord.evidence_links))
        .where(AIReasoningRecord.reasoning_id == reasoning_id)
    )
    return db.scalar(statement)


def _apply_reasoning_filters(
    statement,
    *,
    reasoning_type: str | None = None,
    document_id: str | None = None,
    claim_id: str | None = None,
    verification_id: str | None = None,
    classification: str | None = None,
    decision: str | None = None,
    review_required: bool | None = None,
):
    if reasoning_type is not None:
        statement = statement.where(AIReasoningRecord.reasoning_type == reasoning_type)
    if verification_id is not None:
        statement = statement.where(AIReasoningRecord.verification_id == verification_id)
    if classification is not None:
        statement = statement.where(AIReasoningRecord.classification == classification)
    if decision is not None:
        statement = statement.where(AIReasoningRecord.deterministic_decision == decision)
    if review_required is not None:
        statement = statement.where(AIReasoningRecord.review_required == review_required)
    if document_id is not None:
        statement = statement.where(
            or_(
                AIReasoningRecord.evidence_links.any(
                    AIReasoningEvidenceLink.document_id == document_id
                ),
                cast(AIReasoningRecord.document_ids, String).contains(document_id),
            )
        )
    if claim_id is not None:
        statement = statement.where(
            or_(
                AIReasoningRecord.primary_claim_id == claim_id,
                cast(AIReasoningRecord.structured_result, String).contains(claim_id),
            )
        )
    return statement


def list_reasoning_records(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 20,
    reasoning_type: str | None = None,
    document_id: str | None = None,
    claim_id: str | None = None,
    verification_id: str | None = None,
    classification: str | None = None,
    decision: str | None = None,
    review_required: bool | None = None,
) -> list[AIReasoningRecord]:
    """List paginated AI reasoning records newest-first."""
    statement = select(AIReasoningRecord).options(selectinload(AIReasoningRecord.evidence_links))
    statement = _apply_reasoning_filters(
        statement,
        reasoning_type=reasoning_type,
        document_id=document_id,
        claim_id=claim_id,
        verification_id=verification_id,
        classification=classification,
        decision=decision,
        review_required=review_required,
    )
    statement = (
        statement.order_by(
            AIReasoningRecord.created_at.desc(),
            AIReasoningRecord.reasoning_id.asc(),
        )
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


def count_reasoning_records(
    db: Session,
    *,
    reasoning_type: str | None = None,
    document_id: str | None = None,
    claim_id: str | None = None,
    verification_id: str | None = None,
    classification: str | None = None,
    decision: str | None = None,
    review_required: bool | None = None,
) -> int:
    """Count persisted AI reasoning records matching filters."""
    statement = select(func.count()).select_from(AIReasoningRecord)
    statement = _apply_reasoning_filters(
        statement,
        reasoning_type=reasoning_type,
        document_id=document_id,
        claim_id=claim_id,
        verification_id=verification_id,
        classification=classification,
        decision=decision,
        review_required=review_required,
    )
    return db.scalar(statement) or 0


def to_reasoning_record_response(record: AIReasoningRecord) -> ReasoningRecordResponse:
    """Serialize an AIReasoningRecord ORM instance into the canonical API response schema."""
    exec_mode = ExecutionMode(record.execution_mode)
    explanation = ReasoningExplanation.model_validate(record.explanation)
    evidence_links = [
        GroundedEvidenceLink.model_validate(item) for item in (record.evidence_references or [])
    ]
    if not evidence_links and record.evidence_links:
        for link in record.evidence_links:
            doc = link.document
            ev = link.evidence
            evidence_links.append(
                GroundedEvidenceLink(
                    evidence_id=UUID(link.evidence_id),
                    document_id=UUID(link.document_id),
                    version_id=UUID(link.version_id),
                    document_filename=doc.filename if doc is not None else link.document_id,
                    page_number=link.page_number,
                    clause_id=link.clause_id,
                    excerpt=ev.evidence_text if ev is not None else link.evidence_id,
                    stance=EvidenceStance(link.stance),
                    directness=EvidenceDirectness(link.directness),
                    relation_explanation=link.relation_explanation or "Persisted evidence link.",
                    provenance_valid=link.provenance_valid,
                    injection_flagged=link.injection_flagged,
                )
            )

    return ReasoningRecordResponse(
        reasoning_id=UUID(record.reasoning_id),
        verification_id=UUID(record.verification_id) if record.verification_id else None,
        primary_claim_id=UUID(record.primary_claim_id) if record.primary_claim_id else None,
        query=record.query,
        reasoning_type=ReasoningType(record.reasoning_type),
        as_of_date=record.as_of_date,
        status=ProcessingStatus(record.status),
        classification=ReasoningClassification(record.classification),
        deterministic_decision=VerificationDecision(record.deterministic_decision),
        primary_abstention_reason=(
            AbstentionReasonCode(record.primary_abstention_reason)
            if record.primary_abstention_reason
            else None
        ),
        reason_codes=[AbstentionReasonCode(c) for c in (record.reason_codes or [])],
        review_required=bool(record.review_required),
        abstained=bool(record.abstained),
        injection_flagged=bool(record.injection_flagged),
        safety_override_applied=bool(record.safety_override_applied),
        ai_confidence=record.ai_confidence,
        execution_mode=exec_mode,
        execution_mode_label=exec_mode.display_label,
        model_name=record.model_name,
        prompt_version=record.prompt_version,
        token_budget_used=record.token_budget_used,
        document_ids=[UUID(did) for did in (record.document_ids or [])],
        version_snapshot=dict(record.version_snapshot or {}),
        explanation=explanation,
        evidence_links=evidence_links,
        comparison_types=[ComparisonType(c) for c in (record.comparison_types or [])],
        error_details=record.error_details,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )
