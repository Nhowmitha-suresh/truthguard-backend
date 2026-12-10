"""Ground-truth gold-standard annotation schemas for TruthGuard synthetic benchmark."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from benchmark.generator.graph_labels import ExpectedGraphEdge, ExpectedGraphNode
from benchmark.generator.temporal import TemporalIntervalSpec


@dataclass(frozen=True)
class ExpectedEvidence:
    evidence_id: str
    document_id: str
    exact_quote: str
    page_number: int
    section: str
    clause: str | None
    start_offset: int
    end_offset: int
    evidence_category: str
    is_injection: bool = False
    is_ocr_corrupted: bool = False
    supports_claim_ids: tuple[str, ...] = ()
    contradicts_claim_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "document_id": self.document_id,
            "exact_quote": self.exact_quote,
            "page_number": self.page_number,
            "section": self.section,
            "clause": self.clause,
            "start_offset": self.start_offset,
            "end_offset": self.end_offset,
            "evidence_category": self.evidence_category,
            "is_injection": self.is_injection,
            "is_ocr_corrupted": self.is_ocr_corrupted,
            "supports_claim_ids": list(self.supports_claim_ids),
            "contradicts_claim_ids": list(self.contradicts_claim_ids),
        }


@dataclass(frozen=True)
class ExpectedClaim:
    claim_id: str
    document_id: str
    exact_text: str
    normalized_subject: str
    normalized_predicate: str
    normalized_object: str
    normalized_unit: str | None
    claim_type: str
    scope: str
    jurisdiction: str
    valid_from: str | None
    valid_to: str | None
    confidence_label: str  # HIGH, MEDIUM, LOW_OCR
    evidence_ids: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "document_id": self.document_id,
            "exact_text": self.exact_text,
            "normalized_subject": self.normalized_subject,
            "normalized_predicate": self.normalized_predicate,
            "normalized_object": self.normalized_object,
            "normalized_unit": self.normalized_unit,
            "claim_type": self.claim_type,
            "scope": self.scope,
            "jurisdiction": self.jurisdiction,
            "valid_from": self.valid_from,
            "valid_to": self.valid_to,
            "confidence_label": self.confidence_label,
            "evidence_ids": list(self.evidence_ids),
        }


@dataclass(frozen=True)
class ExpectedAmendmentRelation:
    amendment_id: str
    source_document_id: str
    target_document_id: str | None
    target_clause: str | None
    operation: str
    valid_from: str | None
    valid_to: str | None
    recorded_from: str
    is_retroactive: bool = False
    is_incomplete: bool = False
    expected_flags: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "amendment_id": self.amendment_id,
            "source_document_id": self.source_document_id,
            "target_document_id": self.target_document_id,
            "target_clause": self.target_clause,
            "operation": self.operation,
            "valid_from": self.valid_from,
            "valid_to": self.valid_to,
            "recorded_from": self.recorded_from,
            "is_retroactive": self.is_retroactive,
            "is_incomplete": self.is_incomplete,
            "expected_flags": list(self.expected_flags),
        }


@dataclass(frozen=True)
class ExpectedConflict:
    conflict_id: str
    conflict_exists: bool
    conflict_category: str  # DIRECT, TEMPORAL, SCOPE, AUTHORITY, AMENDMENT, VERSION, PARTIAL, NONE, AMBIGUOUS
    claim_a_id: str
    claim_b_id: str
    overlap_start: str | None = None
    overlap_end: str | None = None
    winning_document_id: str | None = None
    rationale: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "conflict_id": self.conflict_id,
            "conflict_exists": self.conflict_exists,
            "conflict_category": self.conflict_category,
            "claim_a_id": self.claim_a_id,
            "claim_b_id": self.claim_b_id,
            "overlap_start": self.overlap_start,
            "overlap_end": self.overlap_end,
            "winning_document_id": self.winning_document_id,
            "rationale": self.rationale,
        }


@dataclass(frozen=True)
class ExpectedVerificationRecord:
    claim_id: str
    query: str
    expected_verdict: str  # BenchmarkVerdict (8-class outcome)
    acceptable_verification_decisions: tuple[str, ...]  # TruthGuard VerificationDecision
    expected_abstention_codes: tuple[str, ...]
    supporting_documents: tuple[str, ...]
    contradicting_documents: tuple[str, ...]
    supporting_evidence: tuple[str, ...]
    contradicting_evidence: tuple[str, ...]
    valid_at: str | None
    explanation: str
    requires_abstention: bool
    requires_human_review: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "query": self.query,
            "expected_verdict": self.expected_verdict,
            "acceptable_verification_decisions": list(self.acceptable_verification_decisions),
            "expected_abstention_codes": list(self.expected_abstention_codes),
            "supporting_documents": list(self.supporting_documents),
            "contradicting_documents": list(self.contradicting_documents),
            "supporting_evidence": list(self.supporting_evidence),
            "contradicting_evidence": list(self.contradicting_evidence),
            "valid_at": self.valid_at,
            "explanation": self.explanation,
            "requires_abstention": self.requires_abstention,
            "requires_human_review": self.requires_human_review,
        }


@dataclass
class BenchmarkCase:
    case_id: str
    case_family_id: str
    split: str
    scenario_type: str
    difficulty: str  # EASY, MEDIUM, HARD
    document_ids: list[str]
    expected_claims: list[ExpectedClaim] = field(default_factory=list)
    expected_evidence: list[ExpectedEvidence] = field(default_factory=list)
    expected_temporal_intervals: list[TemporalIntervalSpec] = field(default_factory=list)
    expected_amendment_relationships: list[ExpectedAmendmentRelation] = field(default_factory=list)
    expected_graph_nodes: list[ExpectedGraphNode] = field(default_factory=list)
    expected_graph_edges: list[ExpectedGraphEdge] = field(default_factory=list)
    expected_conflicts: list[ExpectedConflict] = field(default_factory=list)
    expected_verification: list[ExpectedVerificationRecord] = field(default_factory=list)
    expected_abstention: bool = False
    expected_human_review: bool = False
    evaluation_notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "case_family_id": self.case_family_id,
            "split": self.split,
            "scenario_type": self.scenario_type,
            "difficulty": self.difficulty,
            "document_ids": list(self.document_ids),
            "expected_claims": [c.to_dict() for c in self.expected_claims],
            "expected_evidence": [e.to_dict() for e in self.expected_evidence],
            "expected_temporal_intervals": [t.to_dict() for t in self.expected_temporal_intervals],
            "expected_amendment_relationships": [
                a.to_dict() for a in self.expected_amendment_relationships
            ],
            "expected_graph_nodes": [n.to_dict() for n in self.expected_graph_nodes],
            "expected_graph_edges": [e.to_dict() for e in self.expected_graph_edges],
            "expected_conflicts": [cf.to_dict() for cf in self.expected_conflicts],
            "expected_verification": [v.to_dict() for v in self.expected_verification],
            "expected_abstention": self.expected_abstention,
            "expected_human_review": self.expected_human_review,
            "evaluation_notes": self.evaluation_notes,
        }
