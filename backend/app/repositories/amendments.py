"""Database operations for persisted AmendmentRecord items."""

from __future__ import annotations

import hashlib

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models.document import Document
from app.database.models.relationship import AmendmentRecord


def compute_amendment_sha256(
    *,
    evidence_id: str,
    target_document_ref: str,
    target_clause: str | None,
    operation: str,
    new_value: str | None,
) -> str:
    """Compute a deterministic hash for evidence-scoped amendment deduplication."""
    raw = "|".join(
        [
            evidence_id,
            target_document_ref.strip().lower(),
            (target_clause or "").strip().lower(),
            operation,
            (new_value or "").strip().lower(),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def create_amendment(db: Session, amendment: AmendmentRecord) -> AmendmentRecord:
    """Persist a single AmendmentRecord atomically."""
    try:
        if not amendment.amendment_sha256:
            amendment.amendment_sha256 = compute_amendment_sha256(
                evidence_id=amendment.evidence_id,
                target_document_ref=amendment.target_document_ref,
                target_clause=amendment.target_clause,
                operation=amendment.operation,
                new_value=amendment.new_value,
            )
        db.add(amendment)
        db.commit()
        db.refresh(amendment)
        return amendment
    except Exception:
        db.rollback()
        raise


def save_amendments(
    db: Session,
    amendments: list[AmendmentRecord],
) -> tuple[list[AmendmentRecord], int]:
    """Persist multiple amendment records atomically while skipping duplicates."""
    if not amendments:
        return [], 0

    for am in amendments:
        if not am.amendment_sha256:
            am.amendment_sha256 = compute_amendment_sha256(
                evidence_id=am.evidence_id,
                target_document_ref=am.target_document_ref,
                target_clause=am.target_clause,
                operation=am.operation,
                new_value=am.new_value,
            )

    evidence_ids = {am.evidence_id for am in amendments}
    existing_pairs = set(
        db.execute(
            select(AmendmentRecord.evidence_id, AmendmentRecord.amendment_sha256).where(
                AmendmentRecord.evidence_id.in_(evidence_ids)
            )
        ).all()
    )

    to_insert: list[AmendmentRecord] = []
    skipped = 0
    for am in amendments:
        pair = (am.evidence_id, am.amendment_sha256)
        if pair in existing_pairs:
            skipped += 1
            continue
        existing_pairs.add(pair)
        to_insert.append(am)

    if not to_insert:
        return [], skipped

    try:
        db.add_all(to_insert)
        db.commit()
        for am in to_insert:
            db.refresh(am)
        return to_insert, skipped
    except Exception:
        db.rollback()
        raise


def get_amendment_by_id(db: Session, amendment_id: str) -> AmendmentRecord | None:
    """Retrieve an amendment record by primary key."""
    return db.get(AmendmentRecord, amendment_id)


def _apply_amendment_filters(
    statement,
    *,
    target_document_id: str | None = None,
    amendment_document_id: str | None = None,
    target_clause: str | None = None,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
):
    if temporary_session_id is not None:
        statement = statement.where(
            AmendmentRecord.amendment_document.has(
                Document.temporary_session_id == temporary_session_id
            )
        )
    elif not include_temporary:
        statement = statement.where(
            AmendmentRecord.amendment_document.has(Document.temporary_session_id.is_(None))
        )
    if target_document_id is not None:
        statement = statement.where(AmendmentRecord.target_document_id == target_document_id)
    if amendment_document_id is not None:
        statement = statement.where(AmendmentRecord.amendment_document_id == amendment_document_id)
    if target_clause is not None and target_clause.strip():
        statement = statement.where(AmendmentRecord.target_clause == target_clause.strip())
    return statement


def list_amendments(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 50,
    target_document_id: str | None = None,
    amendment_document_id: str | None = None,
    target_clause: str | None = None,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
) -> list[AmendmentRecord]:
    """List paginated amendment records ordered by effective date and creation time."""
    statement = select(AmendmentRecord)
    statement = _apply_amendment_filters(
        statement,
        target_document_id=target_document_id,
        amendment_document_id=amendment_document_id,
        target_clause=target_clause,
        temporary_session_id=temporary_session_id,
        include_temporary=include_temporary,
    )
    statement = (
        statement.order_by(
            AmendmentRecord.effective_date.asc(),
            AmendmentRecord.created_at.asc(),
            AmendmentRecord.amendment_id.asc(),
        )
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


def count_amendments(
    db: Session,
    *,
    target_document_id: str | None = None,
    amendment_document_id: str | None = None,
    target_clause: str | None = None,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
) -> int:
    """Count persisted amendments matching filters."""
    statement = select(func.count()).select_from(AmendmentRecord)
    statement = _apply_amendment_filters(
        statement,
        target_document_id=target_document_id,
        amendment_document_id=amendment_document_id,
        target_clause=target_clause,
        temporary_session_id=temporary_session_id,
        include_temporary=include_temporary,
    )
    return db.scalar(statement) or 0


def list_all_amendments(
    db: Session,
    *,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
) -> list[AmendmentRecord]:
    """Return amendment records ordered deterministically within permanent/session scope."""
    statement = select(AmendmentRecord)
    if temporary_session_id is not None:
        statement = statement.where(
            AmendmentRecord.amendment_document.has(
                Document.temporary_session_id == temporary_session_id
            )
        )
    elif not include_temporary:
        statement = statement.where(
            AmendmentRecord.amendment_document.has(Document.temporary_session_id.is_(None))
        )
    statement = statement.order_by(
        AmendmentRecord.effective_date.asc(),
        AmendmentRecord.created_at.asc(),
        AmendmentRecord.amendment_id.asc(),
    )
    return list(db.scalars(statement).all())


def list_amendments_for_target(
    db: Session,
    *,
    target_document_id: str | None = None,
    entity: str | None = None,
    attribute: str | None = None,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
) -> list[AmendmentRecord]:
    """Retrieve amendments matching a target document and/or normalized entity/attribute."""
    statement = select(AmendmentRecord)
    if temporary_session_id is not None:
        statement = statement.where(
            AmendmentRecord.amendment_document.has(
                Document.temporary_session_id == temporary_session_id
            )
        )
    elif not include_temporary:
        statement = statement.where(
            AmendmentRecord.amendment_document.has(Document.temporary_session_id.is_(None))
        )
    if target_document_id is not None:
        statement = statement.where(AmendmentRecord.target_document_id == target_document_id)
    if entity is not None and entity.strip():
        norm_ent = " ".join(entity.strip().lower().split())
        statement = statement.where(func.lower(AmendmentRecord.entity) == norm_ent)
    if attribute is not None and attribute.strip():
        norm_attr = " ".join(attribute.strip().lower().split())
        statement = statement.where(func.lower(AmendmentRecord.attribute) == norm_attr)
    statement = statement.order_by(
        AmendmentRecord.effective_date.asc(),
        AmendmentRecord.created_at.asc(),
        AmendmentRecord.amendment_id.asc(),
    )
    return list(db.scalars(statement).all())
