"""Pydantic v2 schemas for the NetworkX evidence-backed knowledge graph."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import GraphEdgeType, GraphNodeType, RelationshipBasis


class GraphNodeSchema(BaseModel):
    """Node serialized from the NetworkX knowledge graph."""

    model_config = ConfigDict(extra="forbid")

    node_id: str = Field(min_length=1)
    node_type: GraphNodeType
    label: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class GraphEdgeSchema(BaseModel):
    """Evidence-backed relationship edge in the NetworkX knowledge graph."""

    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    relationship_type: GraphEdgeType
    relationship_basis: RelationshipBasis
    evidence_reference: str = Field(min_length=1)
    timestamp: datetime
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class GraphResponseSchema(BaseModel):
    """Full or document-scoped graph payload for API and React Flow visualization."""

    model_config = ConfigDict(extra="forbid")

    node_count: int = Field(ge=0)
    edge_count: int = Field(ge=0)
    nodes: list[GraphNodeSchema] = Field(default_factory=list)
    edges: list[GraphEdgeSchema] = Field(default_factory=list)


SEMANTIC_RELATIONSHIP_TYPES: frozenset[GraphEdgeType] = frozenset(
    {
        GraphEdgeType.AMENDS,
        GraphEdgeType.SUPERSEDES,
        GraphEdgeType.REFERENCES,
        GraphEdgeType.SUPPORTS,
        GraphEdgeType.CONTRADICTS,
    }
)


class DocumentRelationshipCreate(BaseModel):
    """Validated input schema for creating an evidence-backed DocumentRelationship."""

    model_config = ConfigDict(extra="forbid")

    source_document_id: UUID | None = None
    source_version_id: UUID | None = None
    source_claim_id: UUID | None = None
    source_clause_id: str | None = Field(default=None, max_length=100)

    target_document_id: UUID | None = None
    target_version_id: UUID | None = None
    target_claim_id: UUID | None = None
    target_clause_id: str | None = Field(default=None, max_length=100)

    evidence_id: UUID
    evidence_reference: str = Field(min_length=1)
    relationship_type: GraphEdgeType
    relationship_basis: RelationshipBasis
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_endpoints_and_basis(self) -> DocumentRelationshipCreate:
        src_count = sum(
            v is not None
            for v in (self.source_document_id, self.source_version_id, self.source_claim_id)
        )
        tgt_count = sum(
            v is not None
            for v in (self.target_document_id, self.target_version_id, self.target_claim_id)
        )
        if src_count != 1:
            raise ValueError(
                "Exactly one of source_document_id, source_version_id, "
                "or source_claim_id must be set"
            )
        if tgt_count != 1:
            raise ValueError(
                "Exactly one of target_document_id, target_version_id, "
                "or target_claim_id must be set"
            )
        if self.source_clause_id is not None and self.source_document_id is None:
            raise ValueError("source_clause_id requires source_document_id")
        if self.target_clause_id is not None and self.target_document_id is None:
            raise ValueError("target_clause_id requires target_document_id")
        if self.relationship_type not in SEMANTIC_RELATIONSHIP_TYPES:
            raise ValueError(
                f"relationship_type must be one of {[t.value for t in SEMANTIC_RELATIONSHIP_TYPES]}"
            )
        if (
            self.relationship_type in {GraphEdgeType.AMENDS, GraphEdgeType.SUPERSEDES}
            and self.relationship_basis == RelationshipBasis.ENTITY_MATCH
        ):
            raise ValueError(
                "AMENDS and SUPERSEDES relationships cannot use entity_match basis alone"
            )
        return self


class DocumentRelationshipResponse(BaseModel):
    """Persisted DocumentRelationship API representation."""

    model_config = ConfigDict(extra="forbid")

    relationship_id: UUID
    source_document_id: UUID | None = None
    source_version_id: UUID | None = None
    source_claim_id: UUID | None = None
    source_clause_id: str | None = None
    target_document_id: UUID | None = None
    target_version_id: UUID | None = None
    target_claim_id: UUID | None = None
    target_clause_id: str | None = None
    evidence_id: UUID
    evidence_reference: str
    relationship_type: GraphEdgeType
    relationship_basis: RelationshipBasis
    confidence: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class RelationshipListResponse(BaseModel):
    """Paginated list of DocumentRelationship records."""

    model_config = ConfigDict(extra="forbid")

    items: list[DocumentRelationshipResponse]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
