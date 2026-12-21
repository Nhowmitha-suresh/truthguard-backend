"""Deterministic relationship validation and persistence service."""

from __future__ import annotations

from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.models.claim import ExtractedClaim
from app.database.models.document import Document, DocumentVersion
from app.database.models.evidence import EvidenceRecord
from app.database.models.relationship import DocumentRelationship
from app.exceptions import NotFoundError, ValidationError
from app.repositories.claims import get_claim_by_id
from app.repositories.documents import get_document_by_id
from app.repositories.evidence import get_evidence_by_id
from app.repositories.relationships import (
    compute_relationship_sha256,
    count_relationships,
    create_relationship,
    get_relationship_by_id,
    get_relationship_by_sha256,
    list_relationships,
    save_relationships,
)
from app.schemas.enums import AbstentionReasonCode, GraphEdgeType, RelationshipBasis
from app.schemas.graph import (
    SEMANTIC_RELATIONSHIP_TYPES,
    DocumentRelationshipCreate,
    DocumentRelationshipResponse,
    RelationshipListResponse,
)
from app.services.authority import verify_evidence_provenance


def _to_relationship_response(rel: DocumentRelationship) -> DocumentRelationshipResponse:
    meta = dict(rel.relationship_metadata or {})
    src_doc = (
        rel.source_document_id
        or (rel.source_claim.document_id if rel.source_claim is not None else None)
        or meta.get("source_document_id")
    )
    tgt_doc = (
        rel.target_document_id
        or (rel.target_claim.document_id if rel.target_claim is not None else None)
        or meta.get("target_document_id")
    )
    eff_date = meta.get("effective_date")
    reasoning = meta.get("reasoning_explanation") or rel.relationship_basis
    return DocumentRelationshipResponse(
        relationship_id=UUID(rel.relationship_id),
        source_document_id=UUID(rel.source_document_id) if rel.source_document_id else None,
        source_version_id=UUID(rel.source_version_id) if rel.source_version_id else None,
        source_claim_id=UUID(rel.source_claim_id) if rel.source_claim_id else None,
        source_clause_id=rel.source_clause_id,
        target_document_id=UUID(rel.target_document_id) if rel.target_document_id else None,
        target_version_id=UUID(rel.target_version_id) if rel.target_version_id else None,
        target_claim_id=UUID(rel.target_claim_id) if rel.target_claim_id else None,
        target_clause_id=rel.target_clause_id,
        evidence_id=UUID(rel.evidence_id),
        evidence_reference=rel.evidence_reference,
        relationship_type=GraphEdgeType(rel.relationship_type),
        relationship_basis=RelationshipBasis(rel.relationship_basis),
        confidence=rel.confidence,
        metadata=meta,
        resolved_source_document_id=UUID(str(src_doc)) if src_doc else None,
        resolved_target_document_id=UUID(str(tgt_doc)) if tgt_doc else None,
        effective_date=str(eff_date) if eff_date is not None else None,
        reasoning_explanation=str(reasoning) if reasoning is not None else None,
        created_at=rel.created_at,
    )


def _validate_and_build_relationship(
    db: Session,
    spec: DocumentRelationshipCreate,
    *,
    doc_cache: dict[str, Document] | None = None,
    claim_cache: dict[str, ExtractedClaim] | None = None,
    version_cache: dict[str, DocumentVersion] | None = None,
    evidence_cache: dict[str, EvidenceRecord] | None = None,
) -> tuple[DocumentRelationship, str]:
    """Validate relationship semantics, provenance, and injection safety; return ORM & hash."""
    if spec.relationship_type not in SEMANTIC_RELATIONSHIP_TYPES:
        raise ValidationError(
            "Unsupported semantic relationship type.",
            details={"relationship_type": spec.relationship_type.value},
        )

    if (
        spec.relationship_type in {GraphEdgeType.AMENDS, GraphEdgeType.SUPERSEDES}
        and spec.relationship_basis == RelationshipBasis.ENTITY_MATCH
    ):
        raise ValidationError(
            "AMENDS and SUPERSEDES relationships require explicit_reference or validated_evidence.",
            details={"relationship_type": spec.relationship_type.value},
        )

    ev_id_str = str(spec.evidence_id)
    evidence = evidence_cache.get(ev_id_str) if evidence_cache is not None else None
    if evidence is None:
        evidence = get_evidence_by_id(db, ev_id_str)
    if evidence is None:
        raise NotFoundError(
            "Referenced evidence record not found.",
            details={"evidence_id": ev_id_str},
        )

    involved_docs: dict[str, Document] = {}
    involved_doc_ids: set[str] = set()
    src_doc_id: str | None = None
    src_ver_id: str | None = None
    tgt_doc_id: str | None = None
    tgt_ver_id: str | None = None

    def _lookup_doc(doc_id: str) -> Document | None:
        if doc_cache is not None and doc_id in doc_cache:
            return doc_cache[doc_id]
        return get_document_by_id(db, doc_id)

    def _lookup_version(ver_id: str) -> DocumentVersion | None:
        if version_cache is not None and ver_id in version_cache:
            return version_cache[ver_id]
        return db.get(DocumentVersion, ver_id)

    def _lookup_claim(claim_id: str) -> ExtractedClaim | None:
        if claim_cache is not None and claim_id in claim_cache:
            return claim_cache[claim_id]
        return get_claim_by_id(db, claim_id)

    def _load_endpoint_doc(doc_id: str, field_name: str) -> Document:
        cached = involved_docs.get(doc_id)
        if cached is not None:
            return cached
        loaded = _lookup_doc(doc_id)
        if loaded is None:
            raise NotFoundError(
                f"{field_name} document not found.",
                details={"document_id": doc_id},
            )
        involved_docs[doc_id] = loaded
        return loaded

    # Validate source existence and collect document/version provenance context
    if spec.source_document_id is not None:
        src_doc = _lookup_doc(str(spec.source_document_id))
        if src_doc is None:
            raise NotFoundError(
                "Source document not found.",
                details={"source_document_id": str(spec.source_document_id)},
            )
        involved_docs[src_doc.document_id] = src_doc
        involved_doc_ids.add(src_doc.document_id)
        src_doc_id = src_doc.document_id
    elif spec.source_version_id is not None:
        src_ver = _lookup_version(str(spec.source_version_id))
        if src_ver is None:
            raise NotFoundError(
                "Source document version not found.",
                details={"source_version_id": str(spec.source_version_id)},
            )
        _load_endpoint_doc(src_ver.document_id, "Source")
        involved_doc_ids.add(src_ver.document_id)
        src_doc_id = src_ver.document_id
        src_ver_id = src_ver.version_id
    elif spec.source_claim_id is not None:
        src_claim = _lookup_claim(str(spec.source_claim_id))
        if src_claim is None:
            raise NotFoundError(
                "Source claim not found.",
                details={"source_claim_id": str(spec.source_claim_id)},
            )
        _load_endpoint_doc(src_claim.document_id, "Source")
        involved_doc_ids.add(src_claim.document_id)
        src_doc_id = src_claim.document_id
        src_ver_id = src_claim.document_version_id

    # Validate target existence and collect document/version provenance context
    if spec.target_document_id is not None:
        tgt_doc = _lookup_doc(str(spec.target_document_id))
        if tgt_doc is None:
            raise NotFoundError(
                "Target document not found.",
                details={"target_document_id": str(spec.target_document_id)},
            )
        involved_docs[tgt_doc.document_id] = tgt_doc
        involved_doc_ids.add(tgt_doc.document_id)
        tgt_doc_id = tgt_doc.document_id
    elif spec.target_version_id is not None:
        tgt_ver = _lookup_version(str(spec.target_version_id))
        if tgt_ver is None:
            raise NotFoundError(
                "Target document version not found.",
                details={"target_version_id": str(spec.target_version_id)},
            )
        _load_endpoint_doc(tgt_ver.document_id, "Target")
        involved_doc_ids.add(tgt_ver.document_id)
        tgt_doc_id = tgt_ver.document_id
        tgt_ver_id = tgt_ver.version_id
    elif spec.target_claim_id is not None:
        tgt_claim = _lookup_claim(str(spec.target_claim_id))
        if tgt_claim is None:
            raise NotFoundError(
                "Target claim not found.",
                details={"target_claim_id": str(spec.target_claim_id)},
            )
        _load_endpoint_doc(tgt_claim.document_id, "Target")
        involved_doc_ids.add(tgt_claim.document_id)
        tgt_doc_id = tgt_claim.document_id
        tgt_ver_id = tgt_claim.document_version_id

    # Guard against injection-flagged source or target documents
    for linked_doc_id, linked_doc in involved_docs.items():
        if bool(linked_doc.injection_flagged):
            raise ValidationError(
                "Cannot establish a semantic relationship involving an injection-flagged document.",
                details={"document_id": linked_doc_id, "evidence_id": evidence.evidence_id},
            )

    # Guard against self-referential loops
    if (
        spec.source_document_id is not None
        and spec.target_document_id is not None
        and spec.source_document_id == spec.target_document_id
        and (spec.source_clause_id or "").strip() == (spec.target_clause_id or "").strip()
    ):
        raise ValidationError("Self-referential document/clause relationship is not allowed.")
    if (
        spec.source_version_id is not None
        and spec.target_version_id is not None
        and spec.source_version_id == spec.target_version_id
    ):
        raise ValidationError("Self-referential version relationship is not allowed.")
    if (
        spec.source_claim_id is not None
        and spec.target_claim_id is not None
        and spec.source_claim_id == spec.target_claim_id
    ):
        raise ValidationError("Self-referential claim relationship is not allowed.")

    # Provenance integrity: evidence must belong to one of the linked documents.
    if evidence.document_id not in involved_doc_ids:
        raise ValidationError(
            "Evidence provenance must belong to either the source or target document.",
            details={
                "evidence_document_id": evidence.document_id,
                "involved_document_ids": sorted(involved_doc_ids),
            },
        )

    # Validate version association against evidence when source/target carries a version ID
    expected_version_id: str | None = None
    if src_doc_id == evidence.document_id and src_ver_id is not None:
        if (
            tgt_doc_id == evidence.document_id
            and tgt_ver_id is not None
            and src_ver_id != tgt_ver_id
        ):
            if evidence.version_id not in {src_ver_id, tgt_ver_id}:
                raise ValidationError(
                    "Evidence version does not match source or target document version.",
                    details={
                        "evidence_id": evidence.evidence_id,
                        "evidence_version_id": evidence.version_id,
                        "source_version_id": src_ver_id,
                        "target_version_id": tgt_ver_id,
                    },
                )
            expected_version_id = evidence.version_id
        else:
            expected_version_id = src_ver_id
    elif tgt_doc_id == evidence.document_id and tgt_ver_id is not None:
        expected_version_id = tgt_ver_id

    ev_doc = involved_docs.get(evidence.document_id) or _lookup_doc(evidence.document_id)
    prov_ok, prov_reasons = verify_evidence_provenance(
        db,
        document_id=evidence.document_id,
        evidence_id=evidence.evidence_id,
        evidence=evidence,
        version_id=expected_version_id,
        document=ev_doc,
    )
    if not prov_ok:
        if AbstentionReasonCode.INJECTION_SUSPECTED in prov_reasons:
            raise ValidationError(
                "Cannot establish a semantic relationship from injection-flagged "
                "evidence or chunk.",
                details={
                    "evidence_id": evidence.evidence_id,
                    "reasons": [r.value for r in prov_reasons],
                },
            )
        raise ValidationError(
            "Evidence failed provenance or document-version validation for this relationship.",
            details={
                "evidence_id": evidence.evidence_id,
                "evidence_version_id": evidence.version_id,
                "expected_version_id": expected_version_id,
                "reasons": [r.value for r in prov_reasons],
            },
        )

    src_clause_clean = spec.source_clause_id.strip() if spec.source_clause_id else None
    tgt_clause_clean = spec.target_clause_id.strip() if spec.target_clause_id else None
    src_doc_str = str(spec.source_document_id) if spec.source_document_id else None
    src_ver_str = str(spec.source_version_id) if spec.source_version_id else None
    src_claim_str = str(spec.source_claim_id) if spec.source_claim_id else None
    tgt_doc_str = str(spec.target_document_id) if spec.target_document_id else None
    tgt_ver_str = str(spec.target_version_id) if spec.target_version_id else None
    tgt_claim_str = str(spec.target_claim_id) if spec.target_claim_id else None

    rel_hash = compute_relationship_sha256(
        source_document_id=src_doc_str,
        source_version_id=src_ver_str,
        source_claim_id=src_claim_str,
        source_clause_id=src_clause_clean,
        target_document_id=tgt_doc_str,
        target_version_id=tgt_ver_str,
        target_claim_id=tgt_claim_str,
        target_clause_id=tgt_clause_clean,
        relationship_type=spec.relationship_type.value,
        evidence_id=evidence.evidence_id,
    )

    rel = DocumentRelationship(
        relationship_id=str(uuid4()),
        source_document_id=src_doc_str,
        source_version_id=src_ver_str,
        source_claim_id=src_claim_str,
        source_clause_id=src_clause_clean,
        target_document_id=tgt_doc_str,
        target_version_id=tgt_ver_str,
        target_claim_id=tgt_claim_str,
        target_clause_id=tgt_clause_clean,
        evidence_id=evidence.evidence_id,
        evidence_reference=spec.evidence_reference.strip(),
        relationship_type=spec.relationship_type.value,
        relationship_basis=spec.relationship_basis.value,
        relationship_sha256=rel_hash,
        confidence=spec.confidence,
        relationship_metadata=spec.metadata,
    )
    return rel, rel_hash


def validate_and_create_relationship(
    db: Session,
    spec: DocumentRelationshipCreate,
) -> DocumentRelationshipResponse:
    """Deterministically validate endpoints, provenance, and injection safety before saving."""
    rel, rel_hash = _validate_and_build_relationship(db, spec)

    # Return existing relationship idempotently if identical hash already exists
    existing = get_relationship_by_sha256(db, rel_hash)
    if existing is not None:
        return _to_relationship_response(existing)

    try:
        saved = create_relationship(db, rel)
    except IntegrityError:
        existing = get_relationship_by_sha256(db, rel_hash)
        if existing is not None:
            return _to_relationship_response(existing)
        raise
    return _to_relationship_response(saved)


def validate_and_create_relationships_batch(
    db: Session,
    specs: list[DocumentRelationshipCreate],
    *,
    doc_cache: dict[str, Document] | None = None,
    claim_cache: dict[str, ExtractedClaim] | None = None,
    version_cache: dict[str, DocumentVersion] | None = None,
    evidence_cache: dict[str, EvidenceRecord] | None = None,
) -> list[DocumentRelationshipResponse]:
    """Validate multiple relationship specs using shared checks and persist in a single commit."""
    if not specs:
        return []

    staged_by_hash: dict[str, DocumentRelationship] = {}
    ordered_hashes: list[str] = []
    for spec in specs:
        rel, rel_hash = _validate_and_build_relationship(
            db,
            spec,
            doc_cache=doc_cache,
            claim_cache=claim_cache,
            version_cache=version_cache,
            evidence_cache=evidence_cache,
        )
        if rel_hash not in staged_by_hash:
            staged_by_hash[rel_hash] = rel
            ordered_hashes.append(rel_hash)

    existing_by_hash: dict[str, DocumentRelationship] = {}
    for start in range(0, len(ordered_hashes), 400):
        chunk = ordered_hashes[start : start + 400]
        rows = db.scalars(
            select(DocumentRelationship).where(DocumentRelationship.relationship_sha256.in_(chunk))
        ).all()
        for row in rows:
            existing_by_hash[row.relationship_sha256] = row

    to_insert = [staged_by_hash[h] for h in ordered_hashes if h not in existing_by_hash]
    for start in range(0, len(to_insert), 400):
        inserted, _ = save_relationships(db, to_insert[start : start + 400])
        for row in inserted:
            existing_by_hash[row.relationship_sha256] = row

    # Fallback fetch for any concurrent insert skipped inside save_relationships
    missing = [h for h in ordered_hashes if h not in existing_by_hash]
    if missing:
        for start in range(0, len(missing), 400):
            rows = db.scalars(
                select(DocumentRelationship).where(
                    DocumentRelationship.relationship_sha256.in_(missing[start : start + 400])
                )
            ).all()
            for row in rows:
                existing_by_hash[row.relationship_sha256] = row

    return [
        _to_relationship_response(existing_by_hash[h])
        for h in ordered_hashes
        if h in existing_by_hash
    ]


def list_relationships_paginated(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 50,
    relationship_type: GraphEdgeType | None = None,
    document_id: str | None = None,
    claim_id: str | None = None,
) -> RelationshipListResponse:
    """List validated persisted relationships with pagination and filters."""
    rel_type = relationship_type.value if relationship_type is not None else None
    rows = list_relationships(
        db,
        offset=offset,
        limit=limit,
        relationship_type=rel_type,
        document_id=document_id,
        claim_id=claim_id,
    )
    total = count_relationships(
        db,
        relationship_type=rel_type,
        document_id=document_id,
        claim_id=claim_id,
    )
    return RelationshipListResponse(
        items=[_to_relationship_response(rel) for rel in rows],
        total=total,
        offset=offset,
        limit=limit,
    )


def get_relationship_detail(db: Session, relationship_id: str) -> DocumentRelationshipResponse:
    """Retrieve a single validated DocumentRelationship by ID."""
    rel = get_relationship_by_id(db, relationship_id)
    if rel is None:
        raise NotFoundError(
            "Relationship not found.",
            details={"relationship_id": relationship_id},
        )
    return _to_relationship_response(rel)
