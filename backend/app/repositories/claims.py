"""Database operations for extracted claims and identified entities."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database.models.claim import EntityRecord, ExtractedClaim
from app.database.models.document import Document


@dataclass(frozen=True)
class EntitySpec:
    """Input specification for resolving or creating a canonical entity."""

    entity_type: str
    original_name: str
    normalized_name: str
    metadata: dict


def compute_claim_sha256(
    evidence_id: str,
    subject: str,
    predicate: str,
    object_value: str,
    claim_text: str,
) -> str:
    """Compute a deterministic hash for evidence-scoped claim deduplication."""
    raw = (
        f"{evidence_id}:{subject.strip().lower()}:{predicate.strip().lower()}:"
        f"{object_value.strip().lower()}:{claim_text.strip()}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def get_or_create_entity(
    db: Session,
    *,
    entity_type: str,
    original_name: str,
    normalized_name: str,
    metadata: dict | None = None,
) -> EntityRecord:
    """Fetch an existing entity by (entity_type, normalized_name) or stage a new one safely."""
    norm_key = normalized_name[:255]
    statement = select(EntityRecord).where(
        EntityRecord.entity_type == entity_type,
        EntityRecord.normalized_name == norm_key,
    )
    existing = db.scalar(statement)
    if existing is not None:
        return existing

    entity = EntityRecord(
        entity_id=str(uuid4()),
        entity_type=entity_type,
        original_name=original_name[:255],
        normalized_name=norm_key,
        entity_metadata=metadata or {},
    )
    try:
        with db.begin_nested():
            db.add(entity)
            db.flush()
        return entity
    except IntegrityError:
        # Another concurrent transaction committed the same canonical entity first.
        existing = db.scalar(statement)
        if existing is not None:
            return existing
        raise


def create_claim(
    db: Session,
    claim: ExtractedClaim,
    entities: list[EntitySpec] | None = None,
) -> ExtractedClaim:
    """Persist a single extracted claim and linked entities atomically."""
    try:
        if not claim.claim_sha256:
            claim.claim_sha256 = compute_claim_sha256(
                claim.evidence_id,
                claim.subject,
                claim.predicate,
                claim.object_value,
                claim.claim_text,
            )
        if entities:
            resolved = [
                get_or_create_entity(
                    db,
                    entity_type=spec.entity_type,
                    original_name=spec.original_name,
                    normalized_name=spec.normalized_name,
                    metadata=spec.metadata,
                )
                for spec in entities
            ]
            claim.entities = resolved

        db.add(claim)
        db.commit()
        db.refresh(claim)
        return get_claim_by_id(db, claim.claim_id) or claim
    except Exception:
        db.rollback()
        raise


def save_claims_with_entities(
    db: Session,
    document_id: str,
    claims_with_entities: list[tuple[ExtractedClaim, list[EntitySpec]]],
) -> tuple[list[ExtractedClaim], int]:
    """Persist claims and their entities atomically while skipping duplicates.

    Updates Document.claim_count to match the persisted count for the document.
    Returns (newly_saved_claims, skipped_duplicate_count).
    """
    if not claims_with_entities:
        return [], 0

    evidence_ids = {claim.evidence_id for claim, _ in claims_with_entities}
    existing_pairs = set(
        db.execute(
            select(ExtractedClaim.evidence_id, ExtractedClaim.claim_sha256).where(
                ExtractedClaim.evidence_id.in_(evidence_ids)
            )
        ).all()
    )

    to_insert: list[tuple[ExtractedClaim, list[EntitySpec]]] = []
    skipped = 0

    for claim, specs in claims_with_entities:
        if not claim.claim_sha256:
            claim.claim_sha256 = compute_claim_sha256(
                claim.evidence_id,
                claim.subject,
                claim.predicate,
                claim.object_value,
                claim.claim_text,
            )
        pair = (claim.evidence_id, claim.claim_sha256)
        if pair in existing_pairs:
            skipped += 1
            continue
        existing_pairs.add(pair)
        to_insert.append((claim, specs))

    if not to_insert:
        return [], skipped

    try:
        entity_cache: dict[tuple[str, str], EntityRecord] = {}
        saved_claims: list[ExtractedClaim] = []

        for claim, specs in to_insert:
            linked_entities: list[EntityRecord] = []
            seen_entity_keys: set[tuple[str, str]] = set()
            for spec in specs:
                key = (spec.entity_type, spec.normalized_name)
                if key in seen_entity_keys:
                    continue
                seen_entity_keys.add(key)
                ent = entity_cache.get(key)
                if ent is None:
                    ent = get_or_create_entity(
                        db,
                        entity_type=spec.entity_type,
                        original_name=spec.original_name,
                        normalized_name=spec.normalized_name,
                        metadata=spec.metadata,
                    )
                    entity_cache[key] = ent
                linked_entities.append(ent)

            claim.entities = linked_entities
            db.add(claim)
            saved_claims.append(claim)

        db.flush()

        doc = db.get(Document, document_id)
        if doc is not None:
            doc.claim_count = count_claims(db, document_id=document_id)

        db.commit()
        for claim in saved_claims:
            db.refresh(claim)
        return saved_claims, skipped
    except Exception:
        db.rollback()
        raise


def get_claim_by_id(db: Session, claim_id: str) -> ExtractedClaim | None:
    """Retrieve a single extracted claim with eagerly loaded entities."""
    statement = (
        select(ExtractedClaim)
        .options(selectinload(ExtractedClaim.entities))
        .where(ExtractedClaim.claim_id == claim_id)
    )
    return db.scalar(statement)


def _apply_claim_filters(
    statement,
    *,
    document_id: str | None = None,
    evidence_id: str | None = None,
    claim_type: str | None = None,
    entity_name: str | None = None,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
):
    if temporary_session_id is not None:
        statement = statement.where(
            ExtractedClaim.document.has(Document.temporary_session_id == temporary_session_id)
        )
    elif not include_temporary:
        statement = statement.where(
            ExtractedClaim.document.has(Document.temporary_session_id.is_(None))
        )
    if document_id is not None:
        statement = statement.where(ExtractedClaim.document_id == document_id)
    if evidence_id is not None:
        statement = statement.where(ExtractedClaim.evidence_id == evidence_id)
    if claim_type is not None:
        statement = statement.where(ExtractedClaim.claim_type == claim_type)
    if entity_name is not None and entity_name.strip():
        norm = " ".join(entity_name.strip().split()).lower()
        statement = statement.where(
            ExtractedClaim.entities.any(EntityRecord.normalized_name.ilike(f"%{norm}%"))
        )
    return statement


def list_claims(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 20,
    document_id: str | None = None,
    evidence_id: str | None = None,
    claim_type: str | None = None,
    entity_name: str | None = None,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
) -> list[ExtractedClaim]:
    """List paginated claims with optional filters."""
    statement = select(ExtractedClaim).options(selectinload(ExtractedClaim.entities))
    statement = _apply_claim_filters(
        statement,
        document_id=document_id,
        evidence_id=evidence_id,
        claim_type=claim_type,
        entity_name=entity_name,
        temporary_session_id=temporary_session_id,
        include_temporary=include_temporary,
    )
    statement = (
        statement.order_by(ExtractedClaim.created_at.desc(), ExtractedClaim.claim_id.asc())
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


def count_claims(
    db: Session,
    *,
    document_id: str | None = None,
    evidence_id: str | None = None,
    claim_type: str | None = None,
    entity_name: str | None = None,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
) -> int:
    """Count extracted claims matching the given filters."""
    statement = select(func.count()).select_from(ExtractedClaim)
    statement = _apply_claim_filters(
        statement,
        document_id=document_id,
        evidence_id=evidence_id,
        claim_type=claim_type,
        entity_name=entity_name,
        temporary_session_id=temporary_session_id,
        include_temporary=include_temporary,
    )
    return db.scalar(statement) or 0


def get_claims_by_document(
    db: Session,
    document_id: str,
    *,
    offset: int = 0,
    limit: int = 50,
    claim_type: str | None = None,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
) -> list[ExtractedClaim]:
    """Retrieve claims belonging to a specific document."""
    return list_claims(
        db,
        offset=offset,
        limit=limit,
        document_id=document_id,
        claim_type=claim_type,
        temporary_session_id=temporary_session_id,
        include_temporary=include_temporary,
    )


def get_claims_by_evidence(
    db: Session,
    evidence_id: str,
    *,
    offset: int = 0,
    limit: int = 50,
) -> list[ExtractedClaim]:
    """Retrieve claims extracted from a specific evidence record."""
    return list_claims(
        db,
        offset=offset,
        limit=limit,
        evidence_id=evidence_id,
    )
