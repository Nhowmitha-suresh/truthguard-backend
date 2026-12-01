"""Database operations for immutable VerificationRecord persistence and retrieval."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.database.models.claim import ExtractedClaim
from app.database.models.document import Document, DocumentVersion
from app.database.models.evidence import EvidenceRecord
from app.database.models.relationship import AmendmentRecord
from app.database.models.verification import (
    VerificationClaimLink,
    VerificationDocumentLink,
    VerificationEvidenceLink,
    VerificationRecord,
)
from app.exceptions import ValidationError
from app.schemas.enums import (
    ABSTENTION_PRECEDENCE,
    AbstentionReasonCode,
    ExecutionMode,
    ProcessingStatus,
    VerificationDecision,
)
from app.schemas.verification import (
    VerificationClaimRef,
    VerificationDocumentRef,
    VerificationEvidenceRef,
    VerificationRecordResponse,
)

_PRECEDENCE_INDEX = {code.value: idx for idx, code in enumerate(ABSTENTION_PRECEDENCE)}


def validate_verification_record_invariants(record: VerificationRecord) -> None:
    """Validate precedence ordering, uniqueness, primary code, and fail-closed decision rules."""
    raw_codes = list(record.reason_codes or [])
    valid_codes = {code.value for code in AbstentionReasonCode}
    for code in raw_codes:
        if code not in valid_codes:
            raise ValidationError(
                "Invalid abstention reason code on verification record.",
                details={"reason_code": code},
            )

    if len(raw_codes) != len(set(raw_codes)):
        raise ValidationError(
            "Verification reason_codes must not contain duplicates.",
            details={"reason_codes": raw_codes},
        )

    expected_order = sorted(
        raw_codes,
        key=lambda code: _PRECEDENCE_INDEX.get(code, len(ABSTENTION_PRECEDENCE)),
    )
    if raw_codes != expected_order:
        raise ValidationError(
            "Verification reason_codes must be ordered strictly by ABSTENTION_PRECEDENCE.",
            details={"reason_codes": raw_codes, "expected": expected_order},
        )

    expected_primary = raw_codes[0] if raw_codes else None
    if record.primary_abstention_reason != expected_primary:
        raise ValidationError(
            "primary_abstention_reason must match the first entry in ordered reason_codes.",
            details={
                "primary_abstention_reason": record.primary_abstention_reason,
                "expected_primary": expected_primary,
            },
        )

    if record.decision == VerificationDecision.VERIFIED.value and (
        raw_codes or bool(record.injection_flagged)
    ):
        raise ValidationError(
            "VERIFIED verification cannot have triggered abstention codes or injection flags.",
            details={
                "decision": record.decision,
                "reason_codes": raw_codes,
                "injection_flagged": bool(record.injection_flagged),
            },
        )

    if record.decision == VerificationDecision.CONTRADICTED.value and (
        raw_codes or bool(record.injection_flagged)
    ):
        raise ValidationError(
            "CONTRADICTED verification cannot have unresolved abstention codes or injection flags.",
            details={
                "decision": record.decision,
                "reason_codes": raw_codes,
                "injection_flagged": bool(record.injection_flagged),
            },
        )


def _validate_link_relationships(
    db: Session,
    *,
    doc_links: list[VerificationDocumentLink],
    claim_links: list[VerificationClaimLink],
    evidence_links: list[VerificationEvidenceLink],
) -> None:
    """Validate relational consistency across document, version, claim, evidence, and amendment."""
    for link in doc_links:
        doc = db.get(Document, link.document_id)
        if doc is None:
            raise ValidationError(
                "Referenced document does not exist.",
                details={"document_id": link.document_id},
            )
        if link.version_id is not None:
            version = db.get(DocumentVersion, link.version_id)
            if version is None:
                raise ValidationError(
                    "Referenced document version does not exist.",
                    details={"version_id": link.version_id},
                )
            if version.document_id != link.document_id:
                raise ValidationError(
                    "DocumentVersion does not belong to the linked Document.",
                    details={
                        "document_id": link.document_id,
                        "version_id": link.version_id,
                        "actual_document_id": version.document_id,
                    },
                )

    for link in claim_links:
        claim = db.get(ExtractedClaim, link.claim_id)
        if claim is None:
            raise ValidationError(
                "Referenced extracted claim does not exist.",
                details={"claim_id": link.claim_id},
            )
        if link.evidence_id is not None:
            evidence = db.get(EvidenceRecord, link.evidence_id)
            if evidence is None:
                raise ValidationError(
                    "Referenced claim evidence does not exist.",
                    details={"evidence_id": link.evidence_id},
                )
            if claim.evidence_id != link.evidence_id:
                raise ValidationError(
                    "Linked evidence_id does not match ExtractedClaim.evidence_id.",
                    details={
                        "claim_id": link.claim_id,
                        "evidence_id": link.evidence_id,
                        "actual_evidence_id": claim.evidence_id,
                    },
                )

    for link in evidence_links:
        evidence = db.get(EvidenceRecord, link.evidence_id)
        if evidence is None:
            raise ValidationError(
                "Referenced evidence record does not exist.",
                details={"evidence_id": link.evidence_id},
            )
        doc = db.get(Document, link.document_id)
        if doc is None:
            raise ValidationError(
                "Referenced evidence document does not exist.",
                details={"document_id": link.document_id},
            )
        if evidence.document_id != link.document_id:
            raise ValidationError(
                "EvidenceRecord does not belong to the linked Document.",
                details={
                    "evidence_id": link.evidence_id,
                    "document_id": link.document_id,
                    "actual_document_id": evidence.document_id,
                },
            )
        if link.amendment_id is not None:
            amendment = db.get(AmendmentRecord, link.amendment_id)
            if amendment is None:
                raise ValidationError(
                    "Referenced amendment record does not exist.",
                    details={"amendment_id": link.amendment_id},
                )
            if (
                amendment.evidence_id != link.evidence_id
                or amendment.amendment_document_id != link.document_id
            ):
                raise ValidationError(
                    "AmendmentRecord provenance does not match linked evidence and document.",
                    details={
                        "amendment_id": link.amendment_id,
                        "evidence_id": link.evidence_id,
                        "document_id": link.document_id,
                    },
                )


def create_verification_record(
    db: Session,
    record: VerificationRecord,
    *,
    document_links: list[VerificationDocumentLink] | None = None,
    claim_links: list[VerificationClaimLink] | None = None,
    evidence_links: list[VerificationEvidenceLink] | None = None,
) -> VerificationRecord:
    """Persist an immutable VerificationRecord and typed association rows atomically."""
    validate_verification_record_invariants(record)

    docs = list(document_links or [])
    claims = list(claim_links or [])
    evidences = list(evidence_links or [])

    _validate_link_relationships(
        db,
        doc_links=docs,
        claim_links=claims,
        evidence_links=evidences,
    )

    try:
        db.add(record)
        if docs:
            db.add_all(docs)
        if claims:
            db.add_all(claims)
        if evidences:
            db.add_all(evidences)
        db.commit()
        persisted = get_verification_by_id(db, record.verification_id)
        return persisted or record
    except Exception:
        db.rollback()
        raise


def get_verification_by_id(db: Session, verification_id: str) -> VerificationRecord | None:
    """Retrieve a VerificationRecord with eagerly loaded typed provenance links."""
    statement = (
        select(VerificationRecord)
        .options(
            selectinload(VerificationRecord.document_links),
            selectinload(VerificationRecord.claim_links),
            selectinload(VerificationRecord.evidence_links),
        )
        .where(VerificationRecord.verification_id == verification_id)
    )
    return db.scalar(statement)


def _apply_verification_filters(
    statement,
    *,
    document_id: str | None = None,
    claim_id: str | None = None,
    decision: str | None = None,
):
    if document_id is not None:
        statement = statement.where(
            VerificationRecord.document_links.any(
                VerificationDocumentLink.document_id == document_id
            )
        )
    if claim_id is not None:
        statement = statement.where(
            VerificationRecord.claim_links.any(VerificationClaimLink.claim_id == claim_id)
        )
    if decision is not None:
        statement = statement.where(VerificationRecord.decision == decision)
    return statement


def list_verifications(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 50,
    document_id: str | None = None,
    claim_id: str | None = None,
    decision: str | None = None,
) -> list[VerificationRecord]:
    """List historical verification records newest-first with optional typed filters."""
    statement = select(VerificationRecord).options(
        selectinload(VerificationRecord.document_links),
        selectinload(VerificationRecord.claim_links),
        selectinload(VerificationRecord.evidence_links),
    )
    statement = _apply_verification_filters(
        statement,
        document_id=document_id,
        claim_id=claim_id,
        decision=decision,
    )
    statement = (
        statement.order_by(
            VerificationRecord.created_at.desc(),
            VerificationRecord.verification_id.asc(),
        )
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


def count_verifications(
    db: Session,
    *,
    document_id: str | None = None,
    claim_id: str | None = None,
    decision: str | None = None,
) -> int:
    """Count persisted historical verification records matching filters."""
    statement = select(func.count()).select_from(VerificationRecord)
    statement = _apply_verification_filters(
        statement,
        document_id=document_id,
        claim_id=claim_id,
        decision=decision,
    )
    return db.scalar(statement) or 0


def to_verification_record_response(record: VerificationRecord) -> VerificationRecordResponse:
    """Serialize an ORM VerificationRecord into a validated response contract."""
    validate_verification_record_invariants(record)

    return VerificationRecordResponse(
        verification_id=UUID(record.verification_id),
        query=record.query,
        as_of_date=record.as_of_date,
        execution_mode=ExecutionMode(record.execution_mode),
        status=ProcessingStatus(record.status),
        decision=VerificationDecision(record.decision),
        primary_abstention_reason=(
            AbstentionReasonCode(record.primary_abstention_reason)
            if record.primary_abstention_reason is not None
            else None
        ),
        reason_codes=[AbstentionReasonCode(code) for code in (record.reason_codes or [])],
        review_required=bool(record.review_required),
        injection_flagged=bool(record.injection_flagged),
        resolved_value=record.resolved_value,
        resolved_unit=record.resolved_unit,
        explanation=record.explanation,
        gate_summary=dict(record.gate_summary or {}),
        iterations=record.iterations,
        document_links=[
            VerificationDocumentRef(
                document_id=UUID(link.document_id),
                version_id=UUID(link.version_id) if link.version_id else None,
                role=link.role,
            )
            for link in sorted(
                record.document_links or [],
                key=lambda item: (item.role, item.document_id, item.link_id),
            )
        ],
        claim_links=[
            VerificationClaimRef(
                claim_id=UUID(link.claim_id),
                evidence_id=UUID(link.evidence_id) if link.evidence_id else None,
                role=link.role,
            )
            for link in sorted(
                record.claim_links or [],
                key=lambda item: (item.role, item.claim_id, item.link_id),
            )
        ],
        evidence_links=[
            VerificationEvidenceRef(
                evidence_id=UUID(link.evidence_id),
                document_id=UUID(link.document_id),
                amendment_id=UUID(link.amendment_id) if link.amendment_id else None,
                provenance_valid=bool(link.provenance_valid),
                injection_flagged=bool(link.injection_flagged),
                role=link.role,
            )
            for link in sorted(
                record.evidence_links or [],
                key=lambda item: (item.role, item.evidence_id, item.link_id),
            )
        ],
        created_at=record.created_at,
        completed_at=record.completed_at,
    )
