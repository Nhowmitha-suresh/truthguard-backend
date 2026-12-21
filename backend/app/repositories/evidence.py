"""Database operations for extracted evidence persistence and retrieval."""

from __future__ import annotations

import hashlib

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models.document import Document
from app.database.models.evidence import EvidenceRecord


def compute_evidence_sha256(evidence_text: str, evidence_category: str) -> str:
    """Compute a deterministic hash for chunk-scoped evidence deduplication."""
    normalized = f"{evidence_category}:{evidence_text.strip()}"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def create_evidence(db: Session, record: EvidenceRecord) -> EvidenceRecord:
    """Persist a single evidence record atomically."""
    try:
        db.add(record)
        db.commit()
        db.refresh(record)
        return record
    except Exception:
        db.rollback()
        raise


def save_evidence_records(
    db: Session,
    records: list[EvidenceRecord],
) -> tuple[list[EvidenceRecord], int]:
    """Persist multiple evidence records efficiently while skipping duplicates.

    Returns (newly_saved_records, skipped_duplicate_count).
    """
    if not records:
        return [], 0

    chunk_ids = {record.chunk_id for record in records}
    existing_pairs = set(
        db.execute(
            select(EvidenceRecord.chunk_id, EvidenceRecord.evidence_sha256).where(
                EvidenceRecord.chunk_id.in_(chunk_ids)
            )
        ).all()
    )

    to_insert: list[EvidenceRecord] = []
    skipped = 0

    for record in records:
        if not record.evidence_sha256:
            record.evidence_sha256 = compute_evidence_sha256(
                record.evidence_text, record.evidence_category
            )
        pair = (record.chunk_id, record.evidence_sha256)
        if pair in existing_pairs:
            skipped += 1
            continue
        existing_pairs.add(pair)
        to_insert.append(record)

    if not to_insert:
        return [], skipped

    try:
        db.add_all(to_insert)
        db.commit()
        for record in to_insert:
            db.refresh(record)
        return to_insert, skipped
    except Exception:
        db.rollback()
        raise


def get_evidence_by_id(db: Session, evidence_id: str) -> EvidenceRecord | None:
    """Retrieve a single evidence record by primary key."""
    return db.get(EvidenceRecord, evidence_id)


def _apply_evidence_filters(
    statement,
    *,
    category: str | None = None,
    document_id: str | None = None,
    version_id: str | None = None,
    chunk_id: str | None = None,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
):
    if temporary_session_id is not None:
        statement = statement.where(
            EvidenceRecord.document.has(Document.temporary_session_id == temporary_session_id)
        )
    elif not include_temporary:
        statement = statement.where(
            EvidenceRecord.document.has(Document.temporary_session_id.is_(None))
        )
    if category is not None:
        statement = statement.where(EvidenceRecord.evidence_category == category)
    if document_id is not None:
        statement = statement.where(EvidenceRecord.document_id == document_id)
    if version_id is not None:
        statement = statement.where(EvidenceRecord.version_id == version_id)
    if chunk_id is not None:
        statement = statement.where(EvidenceRecord.chunk_id == chunk_id)
    return statement


def list_evidence(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 20,
    category: str | None = None,
    document_id: str | None = None,
    version_id: str | None = None,
    chunk_id: str | None = None,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
) -> list[EvidenceRecord]:
    """List paginated evidence records with optional filters in deterministic source order."""
    statement = select(EvidenceRecord)
    statement = _apply_evidence_filters(
        statement,
        category=category,
        document_id=document_id,
        version_id=version_id,
        chunk_id=chunk_id,
        temporary_session_id=temporary_session_id,
        include_temporary=include_temporary,
    )
    statement = (
        statement.order_by(
            EvidenceRecord.created_at.desc(),
            EvidenceRecord.page_number.asc(),
            EvidenceRecord.start_offset.asc(),
            EvidenceRecord.evidence_id.asc(),
        )
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


def count_evidence(
    db: Session,
    *,
    category: str | None = None,
    document_id: str | None = None,
    version_id: str | None = None,
    chunk_id: str | None = None,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
) -> int:
    """Return the count of evidence records matching the specified filters."""
    statement = select(func.count()).select_from(EvidenceRecord)
    statement = _apply_evidence_filters(
        statement,
        category=category,
        document_id=document_id,
        version_id=version_id,
        chunk_id=chunk_id,
        temporary_session_id=temporary_session_id,
        include_temporary=include_temporary,
    )
    return db.scalar(statement) or 0


def get_evidence_by_document(
    db: Session,
    document_id: str,
    *,
    offset: int = 0,
    limit: int = 50,
    category: str | None = None,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
) -> list[EvidenceRecord]:
    """Retrieve evidence records belonging to a specific document."""
    return list_evidence(
        db,
        offset=offset,
        limit=limit,
        category=category,
        document_id=document_id,
        temporary_session_id=temporary_session_id,
        include_temporary=include_temporary,
    )


def get_evidence_by_version(
    db: Session,
    version_id: str,
    *,
    offset: int = 0,
    limit: int = 50,
    category: str | None = None,
) -> list[EvidenceRecord]:
    """Retrieve evidence records belonging to a specific document version."""
    return list_evidence(
        db,
        offset=offset,
        limit=limit,
        category=category,
        version_id=version_id,
    )


def get_evidence_by_chunk(
    db: Session,
    chunk_id: str,
    *,
    offset: int = 0,
    limit: int = 50,
    category: str | None = None,
) -> list[EvidenceRecord]:
    """Retrieve evidence records extracted from a specific chunk."""
    return list_evidence(
        db,
        offset=offset,
        limit=limit,
        category=category,
        chunk_id=chunk_id,
    )
