"""Deterministic relationship validation and persistence service."""

from __future__ import annotations

from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.database.models.document import DocumentVersion
from app.database.models.relationship import DocumentRelationship
from app.exceptions import NotFoundError, ValidationError
from app.repositories.claims import get_claim_by_id
from app.repositories.documents import get_document_by_id
from app.repositories.evidence import get_evidence_by_id
from app.repositories.relationships import (
    compute_relationship_sha256,
    create_relationship,
    get_relationship_by_sha256,
)
from app.schemas.enums import GraphEdgeType, RelationshipBasis
from app.schemas.graph import (
    SEMANTIC_RELATIONSHIP_TYPES,
    DocumentRelationshipCreate,
    DocumentRelationshipResponse,
)
from app.security.injection import detect_injection_patterns


def _to_relationship_response(rel: DocumentRelationship) -> DocumentRelationshipResponse:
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
        metadata=dict(rel.relationship_metadata or {}),
        created_at=rel.created_at,
    )


def validate_and_create_relationship(
    db: Session,
    spec: DocumentRelationshipCreate,
) -> DocumentRelationshipResponse:
    """Deterministically validate endpoints, provenance, and injection safety before saving."""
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

    evidence = get_evidence_by_id(db, str(spec.evidence_id))
    if evidence is None:
        raise NotFoundError(
            "Referenced evidence record not found.",
            details={"evidence_id": str(spec.evidence_id)},
        )

    if detect_injection_patterns(evidence.evidence_text) or bool(
        (evidence.evidence_metadata or {}).get("source_chunk_injection_flagged")
    ):
        raise ValidationError(
            "Cannot establish a semantic relationship from injection-flagged evidence.",
            details={"evidence_id": evidence.evidence_id},
        )

    involved_doc_ids: set[str] = set()

    # Validate source existence and collect document ID for provenance check
    if spec.source_document_id is not None:
        src_doc = get_document_by_id(db, str(spec.source_document_id))
        if src_doc is None:
            raise NotFoundError(
                "Source document not found.",
                details={"source_document_id": str(spec.source_document_id)},
            )
        involved_doc_ids.add(src_doc.document_id)
    elif spec.source_version_id is not None:
        src_ver = db.get(DocumentVersion, str(spec.source_version_id))
        if src_ver is None:
            raise NotFoundError(
                "Source document version not found.",
                details={"source_version_id": str(spec.source_version_id)},
            )
        involved_doc_ids.add(src_ver.document_id)
    elif spec.source_claim_id is not None:
        src_claim = get_claim_by_id(db, str(spec.source_claim_id))
        if src_claim is None:
            raise NotFoundError(
                "Source claim not found.",
                details={"source_claim_id": str(spec.source_claim_id)},
            )
        involved_doc_ids.add(src_claim.document_id)

    # Validate target existence
    if spec.target_document_id is not None:
        tgt_doc = get_document_by_id(db, str(spec.target_document_id))
        if tgt_doc is None:
            raise NotFoundError(
                "Target document not found.",
                details={"target_document_id": str(spec.target_document_id)},
            )
        involved_doc_ids.add(tgt_doc.document_id)
    elif spec.target_version_id is not None:
        tgt_ver = db.get(DocumentVersion, str(spec.target_version_id))
        if tgt_ver is None:
            raise NotFoundError(
                "Target document version not found.",
                details={"target_version_id": str(spec.target_version_id)},
            )
        involved_doc_ids.add(tgt_ver.document_id)
    elif spec.target_claim_id is not None:
        tgt_claim = get_claim_by_id(db, str(spec.target_claim_id))
        if tgt_claim is None:
            raise NotFoundError(
                "Target claim not found.",
                details={"target_claim_id": str(spec.target_claim_id)},
            )
        involved_doc_ids.add(tgt_claim.document_id)

    # Guard against self-referential loops
    if (
        spec.source_document_id is not None
        and spec.target_document_id is not None
        and spec.source_document_id == spec.target_document_id
        and (spec.source_clause_id or "") == (spec.target_clause_id or "")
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
        source_clause_id=spec.source_clause_id,
        target_document_id=tgt_doc_str,
        target_version_id=tgt_ver_str,
        target_claim_id=tgt_claim_str,
        target_clause_id=spec.target_clause_id,
        relationship_type=spec.relationship_type.value,
        evidence_id=evidence.evidence_id,
    )

    # Return existing relationship idempotently if identical hash already exists
    existing = get_relationship_by_sha256(db, rel_hash)
    if existing is not None:
        return _to_relationship_response(existing)

    rel = DocumentRelationship(
        relationship_id=str(uuid4()),
        source_document_id=src_doc_str,
        source_version_id=src_ver_str,
        source_claim_id=src_claim_str,
        source_clause_id=spec.source_clause_id,
        target_document_id=tgt_doc_str,
        target_version_id=tgt_ver_str,
        target_claim_id=tgt_claim_str,
        target_clause_id=spec.target_clause_id,
        evidence_id=evidence.evidence_id,
        evidence_reference=spec.evidence_reference.strip(),
        relationship_type=spec.relationship_type.value,
        relationship_basis=spec.relationship_basis.value,
        relationship_sha256=rel_hash,
        confidence=spec.confidence,
        relationship_metadata=spec.metadata,
    )
    saved = create_relationship(db, rel)
    return _to_relationship_response(saved)
