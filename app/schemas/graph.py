"""Pydantic v2 schemas for the NetworkX evidence-backed knowledge graph."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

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
