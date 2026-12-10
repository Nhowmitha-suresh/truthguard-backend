"""Independent Temporal Conflict Graph (TCG) ground-truth node, edge, and negative-edge builders."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ExpectedGraphNode:
    node_id: str
    node_type: str  # DOCUMENT, DOCUMENT_VERSION, CLAIM, EVIDENCE, AMENDMENT, AUTHORITY, CONFLICT, ENTITY
    label: str
    document_id: str | None = None
    properties: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "node_type": self.node_type,
            "label": self.label,
            "document_id": self.document_id,
            "properties": self.properties,
        }


@dataclass(frozen=True)
class ExpectedGraphEdge:
    edge_id: str
    source_node_id: str
    target_node_id: str
    relationship_type: str
    valid_from: str | None
    valid_to: str | None
    recorded_from: str
    recorded_to: str | None
    evidence_id: str | None
    confidence_label: str  # HIGH, MEDIUM, UNCERTAIN
    expected_status: str  # VALID, HISTORICAL, SUPERSESSION_BLOCKED, FORBIDDEN

    def to_dict(self) -> dict[str, Any]:
        return {
            "edge_id": self.edge_id,
            "source_node_id": self.source_node_id,
            "target_node_id": self.target_node_id,
            "relationship_type": self.relationship_type,
            "valid_from": self.valid_from,
            "valid_to": self.valid_to,
            "recorded_from": self.recorded_from,
            "recorded_to": self.recorded_to,
            "evidence_id": self.evidence_id,
            "confidence_label": self.confidence_label,
            "expected_status": self.expected_status,
        }


# Documented mapping from TCG benchmark conceptual node/edge types to TruthGuard backend enum types
BENCHMARK_TO_APP_NODE_TYPE: dict[str, str] = {
    "DOCUMENT": "DOCUMENT",
    "DOCUMENT_VERSION": "VERSION",
    "CLAIM": "CLAIM",
    "EVIDENCE": "EVIDENCE",
    "AMENDMENT": "AMENDMENT",
    "ENTITY": "ENTITY",
    "AUTHORITY": "DOCUMENT",  # TruthGuard models authority rank on DOCUMENT nodes
    "CONFLICT": "VERIFICATION_RESULT",
}

BENCHMARK_TO_APP_EDGE_TYPE: dict[str, str | None] = {
    "SUPPORTS": "SUPPORTS",
    "CONTRADICTS": "CONTRADICTS",
    "AMENDS": "AMENDS",
    "SUPERSEDES": "SUPERSEDES",
    "REFERENCES": "REFERENCES",
    "DERIVED_FROM": "DERIVED_FROM",
    "APPLIES_TO": "APPLIES_TO",
    "DEPENDS_ON": "REFERENCES",
    "INVALIDATES": "SUPERSEDES",
    "AUTHORIZED_BY": "DERIVED_FROM",
    "AFFECTS": "AMENDS",
}
