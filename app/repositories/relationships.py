"""Database operations for validated DocumentRelationship persistence and retrieval."""

from __future__ import annotations

import hashlib

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database.models.claim import ExtractedClaim
from app.database.models.document import Document
from app.database.models.evidence import EvidenceRecord
from app.database.models.relationship import DocumentRelationship


def compute_relationship_sha256(
    *,
    source_document_id: str | None,
    source_version_id: str | None,
    source_claim_id: str | None,
    source_clause_id: str | None,
    target_document_id: str | None,
    target_version_id: str | None,
    target_claim_id: str | None,
    target_clause_id: str | None,
    relationship_type: str,
    evidence_id: str,
) -> str:
    """Compute a deterministic deduplication hash for a typed relationship and evidence."""
    raw = "|".join(
        [
            source_document_id or "",
            source_version_id or "",
            source_claim_id or "",
            source_clause_id or "",
            target_document_id or "",
            target_version_id or "",
            target_claim_id or "",
            target_clause_id or "",
            relationship_type,
            evidence_id,
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def create_relationship(db: Session, rel: DocumentRelationship) -> DocumentRelationship:
    """Persist a single validated DocumentRelationship atomically."""
    try:
        if not rel.relationship_sha256:
            rel.relationship_sha256 = compute_relationship_sha256(
                source_document_id=rel.source_document_id,
                source_version_id=rel.source_version_id,
                source_claim_id=rel.source_claim_id,
                source_clause_id=rel.source_clause_id,
                target_document_id=rel.target_document_id,
                target_version_id=rel.target_version_id,
                target_claim_id=rel.target_claim_id,
                target_clause_id=rel.target_clause_id,
                relationship_type=rel.relationship_type,
                evidence_id=rel.evidence_id,
            )
        db.add(rel)
        db.commit()
        db.refresh(rel)
        return rel
    except Exception:
        db.rollback()
        raise


def save_relationships(
    db: Session,
    relationships: list[DocumentRelationship],
) -> tuple[list[DocumentRelationship], int]:
    """Persist multiple relationships atomically while skipping existing duplicates."""
    if not relationships:
        return [], 0

    for rel in relationships:
        if not rel.relationship_sha256:
            rel.relationship_sha256 = compute_relationship_sha256(
                source_document_id=rel.source_document_id,
                source_version_id=rel.source_version_id,
                source_claim_id=rel.source_claim_id,
                source_clause_id=rel.source_clause_id,
                target_document_id=rel.target_document_id,
                target_version_id=rel.target_version_id,
                target_claim_id=rel.target_claim_id,
                target_clause_id=rel.target_clause_id,
                relationship_type=rel.relationship_type,
                evidence_id=rel.evidence_id,
            )

    hashes = {rel.relationship_sha256 for rel in relationships}
    existing_hashes = set(
        db.scalars(
            select(DocumentRelationship.relationship_sha256).where(
                DocumentRelationship.relationship_sha256.in_(hashes)
            )
        ).all()
    )

    to_insert: list[DocumentRelationship] = []
    skipped = 0
    for rel in relationships:
        if rel.relationship_sha256 in existing_hashes:
            skipped += 1
            continue
        existing_hashes.add(rel.relationship_sha256)
        to_insert.append(rel)

    if not to_insert:
        return [], skipped

    try:
        db.add_all(to_insert)
        db.commit()
        for rel in to_insert:
            db.refresh(rel)
        return to_insert, skipped
    except Exception:
        db.rollback()
        raise


def get_relationship_by_id(db: Session, relationship_id: str) -> DocumentRelationship | None:
    """Retrieve a relationship by primary key."""
    return db.get(DocumentRelationship, relationship_id)


def get_relationship_by_sha256(
    db: Session, relationship_sha256: str
) -> DocumentRelationship | None:
    """Retrieve a relationship by its deterministic deduplication hash."""
    statement = select(DocumentRelationship).where(
        DocumentRelationship.relationship_sha256 == relationship_sha256
    )
    return db.scalar(statement)


def _apply_relationship_filters(
    statement,
    *,
    relationship_type: str | None = None,
    document_id: str | None = None,
    claim_id: str | None = None,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
):
    if temporary_session_id is not None:
        statement = statement.where(
            DocumentRelationship.evidence.has(
                EvidenceRecord.document.has(Document.temporary_session_id == temporary_session_id)
            )
        )
    elif not include_temporary:
        statement = statement.where(
            DocumentRelationship.evidence.has(
                EvidenceRecord.document.has(Document.temporary_session_id.is_(None))
            )
        )
    if relationship_type is not None:
        statement = statement.where(DocumentRelationship.relationship_type == relationship_type)
    if document_id is not None:
        statement = statement.where(
            or_(
                DocumentRelationship.source_document_id == document_id,
                DocumentRelationship.target_document_id == document_id,
                DocumentRelationship.source_claim.has(ExtractedClaim.document_id == document_id),
                DocumentRelationship.target_claim.has(ExtractedClaim.document_id == document_id),
            )
        )
    if claim_id is not None:
        statement = statement.where(
            or_(
                DocumentRelationship.source_claim_id == claim_id,
                DocumentRelationship.target_claim_id == claim_id,
            )
        )
    return statement


def list_relationships(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 50,
    relationship_type: str | None = None,
    document_id: str | None = None,
    claim_id: str | None = None,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
) -> list[DocumentRelationship]:
    """List paginated validated document relationships."""
    statement = select(DocumentRelationship)
    statement = _apply_relationship_filters(
        statement,
        relationship_type=relationship_type,
        document_id=document_id,
        claim_id=claim_id,
        temporary_session_id=temporary_session_id,
        include_temporary=include_temporary,
    )
    statement = (
        statement.order_by(
            DocumentRelationship.created_at.desc(),
            DocumentRelationship.relationship_id.asc(),
        )
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


def count_relationships(
    db: Session,
    *,
    relationship_type: str | None = None,
    document_id: str | None = None,
    claim_id: str | None = None,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
) -> int:
    """Count persisted relationships matching filters."""
    statement = select(func.count()).select_from(DocumentRelationship)
    statement = _apply_relationship_filters(
        statement,
        relationship_type=relationship_type,
        document_id=document_id,
        claim_id=claim_id,
        temporary_session_id=temporary_session_id,
        include_temporary=include_temporary,
    )
    return db.scalar(statement) or 0


def list_all_relationships(
    db: Session,
    *,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
) -> list[DocumentRelationship]:
    """Return validated relationships ordered deterministically within permanent/session scope."""
    statement = select(DocumentRelationship)
    if temporary_session_id is not None:
        statement = statement.where(
            DocumentRelationship.evidence.has(
                EvidenceRecord.document.has(Document.temporary_session_id == temporary_session_id)
            )
        )
    elif not include_temporary:
        statement = statement.where(
            DocumentRelationship.evidence.has(
                EvidenceRecord.document.has(Document.temporary_session_id.is_(None))
            )
        )
    statement = statement.order_by(
        DocumentRelationship.created_at.asc(),
        DocumentRelationship.relationship_id.asc(),
    )
    return list(db.scalars(statement).all())
