"""Pydantic v2 schemas for Phase 5 AI Reasoning Engine contracts and persistence."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import (
    AbstentionReasonCode,
    AmendmentFlag,
    ComparisonType,
    DocumentType,
    ExecutionMode,
    GraphEdgeType,
    ProcessingStatus,
    QualityLevel,
    VerificationDecision,
)
from app.schemas.verification import EvidenceQualityReport, RetrievalScoreBreakdown


class ReasoningType(StrEnum):
    """Supported Phase 5 AI reasoning scopes."""

    CLAIM_REASONING = "CLAIM_REASONING"
    DOCUMENT_REASONING = "DOCUMENT_REASONING"
    MULTI_DOCUMENT_REASONING = "MULTI_DOCUMENT_REASONING"


class ReasoningClassification(StrEnum):
    """Fine-grained semantic + safety classification required by Phase 5."""

    SUPPORTED = "SUPPORTED"
    CONTRADICTED = "CONTRADICTED"
    PARTIALLY_SUPPORTED = "PARTIALLY_SUPPORTED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    AMBIGUOUS = "AMBIGUOUS"
    TEMPORALLY_INVALID = "TEMPORALLY_INVALID"
    AMENDMENT_AFFECTED = "AMENDMENT_AFFECTED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"


class EvidenceStance(StrEnum):
    """Role played by a retrieved evidence item relative to the evaluated target."""

    SUPPORTING = "SUPPORTING"
    CONTRADICTING = "CONTRADICTING"
    AMENDMENT = "AMENDMENT"
    CONTEXTUAL = "CONTEXTUAL"
    INJECTED_REJECTED = "INJECTED_REJECTED"


class EvidenceDirectness(StrEnum):
    """Whether an evidence record directly proves/disproves or provides indirect context."""

    DIRECT = "DIRECT"
    INDIRECT = "INDIRECT"


class ReasoningEvidenceContextItem(BaseModel):
    """Traceable persisted evidence entry included in the bounded reasoning context."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: UUID
    document_id: UUID
    version_id: UUID
    document_filename: str = Field(min_length=1)
    document_type: DocumentType
    authority_rank: int = Field(ge=0)
    chunk_id: UUID
    page_number: int = Field(ge=1)
    clause_id: str | None = None
    evidence_category: str = Field(min_length=1)
    evidence_text: str = Field(min_length=1)
    extraction_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    provenance_valid: bool
    injection_flagged: bool = False
    document_effective_date: date | None = None
    ranking_signals: RetrievalScoreBreakdown
    stance_hint: EvidenceStance = EvidenceStance.CONTEXTUAL
    directness_hint: EvidenceDirectness = EvidenceDirectness.INDIRECT
    estimated_tokens: int = Field(ge=1)


class ReasoningClaimContextItem(BaseModel):
    """Persisted normalized claim included in reasoning context."""

    model_config = ConfigDict(extra="forbid")

    claim_id: UUID
    document_id: UUID
    document_version_id: UUID
    evidence_id: UUID
    subject: str = Field(min_length=1)
    predicate: str = Field(min_length=1)
    object_value: str = Field(min_length=1)
    claim_text: str = Field(min_length=1)
    claim_type: str = Field(min_length=1)
    clause_id: str | None = None
    normalized_value: str | None = None
    normalized_unit: str | None = None
    normalized_date: date | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    is_temporally_active: bool | None = None
    is_superseded: bool = False


class ReasoningAmendmentContextItem(BaseModel):
    """Amendment or supersession state affecting the evaluated documents/clauses."""

    model_config = ConfigDict(extra="forbid")

    amendment_id: UUID | None = None
    relationship_id: UUID | None = None
    source_document_id: UUID
    target_document_id: UUID | None = None
    target_clause: str | None = None
    relationship_type: GraphEdgeType
    operation: str | None = None
    scope: str = "clause"
    effective_date: date | None = None
    expiry_date: date | None = None
    is_authoritative: bool
    flags: list[AmendmentFlag] = Field(default_factory=list)
    summary: str = Field(min_length=1)


class ReasoningGraphContextItem(BaseModel):
    """Relevant validated graph relationship connecting evidence/claims/documents."""

    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    relationship_type: GraphEdgeType
    evidence_reference: str = Field(min_length=1)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class ReasoningContextBundle(BaseModel):
    """Deterministic, evidence-aware context bundle passed into LLM reasoning."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=2000)
    reasoning_type: ReasoningType
    as_of_date: date | None = None
    entity: str | None = None
    attribute: str | None = None
    clause_id: str | None = None
    token_budget: int = Field(ge=100)
    tokens_used: int = Field(ge=0)
    truncated_evidence_count: int = Field(default=0, ge=0)
    document_ids: list[UUID] = Field(default_factory=list)
    version_snapshot: dict[str, list[str]] = Field(default_factory=dict)
    claims: list[ReasoningClaimContextItem] = Field(default_factory=list)
    evidence_items: list[ReasoningEvidenceContextItem] = Field(default_factory=list)
    amendments: list[ReasoningAmendmentContextItem] = Field(default_factory=list)
    graph_relationships: list[ReasoningGraphContextItem] = Field(default_factory=list)
    comparison_summaries: list[dict[str, Any]] = Field(default_factory=list)
    authority_summaries: list[dict[str, Any]] = Field(default_factory=list)
    temporal_summaries: list[dict[str, Any]] = Field(default_factory=list)
    deterministic_decision: VerificationDecision
    deterministic_reason_codes: list[AbstentionReasonCode] = Field(default_factory=list)
    deterministic_review_required: bool
    injection_detected: bool = False


class LLMSemanticClaimInterpretation(BaseModel):
    """Structured semantic interpretation produced by the LLM over a claim/context."""

    model_config = ConfigDict(extra="forbid")

    core_meaning: str = Field(min_length=1)
    modality: str = Field(default="factual")
    scope_and_applicability: str = Field(default="")
    conditions_or_exceptions: list[str] = Field(default_factory=list)
    negation_or_reversal_detected: bool = False
    quantitative_terms: list[str] = Field(default_factory=list)
    paraphrase_equivalences: list[str] = Field(default_factory=list)
    clause_references: list[str] = Field(default_factory=list)


class LLMEvidenceRelation(BaseModel):
    """Traceable LLM assessment linking a real persisted evidence_id to the claim."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: UUID
    stance: EvidenceStance
    directness: EvidenceDirectness
    relevance_explanation: str = Field(min_length=1)


class LLMReasoningProposal(BaseModel):
    """Strict Pydantic schema for untrusted LLM reasoning output prior to gate merge."""

    model_config = ConfigDict(extra="forbid")

    proposed_classification: ReasoningClassification
    summary: str = Field(min_length=1)
    semantic_interpretation: LLMSemanticClaimInterpretation
    evidence_relations: list[LLMEvidenceRelation] = Field(default_factory=list)
    supporting_evidence_ids: list[UUID] = Field(default_factory=list)
    contradicting_evidence_ids: list[UUID] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    ambiguities_or_conflicts: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    temporal_assessment: str = Field(default="")
    authority_assessment: str = Field(default="")
    recommended_interpretation: str = Field(min_length=1)
    raw_llm_confidence: float = Field(ge=0.0, le=1.0)
    recommend_abstain: bool = False
    recommend_human_review: bool = False


class GroundedEvidenceLink(BaseModel):
    """Validated, persisted evidence citation verified against SQLite records."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: UUID
    document_id: UUID
    version_id: UUID
    document_filename: str = Field(min_length=1)
    page_number: int = Field(ge=1)
    clause_id: str | None = None
    excerpt: str = Field(min_length=1)
    stance: EvidenceStance
    directness: EvidenceDirectness
    relation_explanation: str = Field(min_length=1)
    provenance_valid: bool
    injection_flagged: bool = False


class ReasoningConfidenceBreakdown(BaseModel):
    """Transparent confidence and uncertainty model separated from deterministic verdict."""

    model_config = ConfigDict(extra="forbid")

    ai_confidence: float = Field(ge=0.0, le=1.0)
    confidence_band: QualityLevel
    llm_raw_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    provenance_factor: float = Field(ge=0.0, le=1.0)
    evidence_consistency_factor: float = Field(ge=0.0, le=1.0)
    extraction_quality_factor: float = Field(ge=0.0, le=1.0)
    deterministic_alignment_factor: float = Field(ge=0.0, le=1.0)
    uncertainty_score: float = Field(ge=0.0, le=1.0)
    uncertainty_factors: list[str] = Field(default_factory=list)
    calibration_note: str = Field(
        default=(
            "Qualitative/composite AI evidence support indicator only; "
            "cannot override deterministic verification or abstention rules."
        )
    )


class ReasoningExplanation(BaseModel):
    """Concise, evidence-grounded explanation avoiding private chain-of-thought."""

    model_config = ConfigDict(extra="forbid")

    evaluated_claim_or_query: str = Field(min_length=1)
    reasoning_summary: str = Field(min_length=1)
    semantic_interpretation: LLMSemanticClaimInterpretation
    supporting_evidence: list[GroundedEvidenceLink] = Field(default_factory=list)
    contradicting_evidence: list[GroundedEvidenceLink] = Field(default_factory=list)
    relevant_documents: list[str] = Field(default_factory=list)
    relevant_clauses: list[str] = Field(default_factory=list)
    temporal_interpretation: str = Field(default="")
    authority_considerations: str = Field(default="")
    missing_information: list[str] = Field(default_factory=list)
    ambiguities_and_conflicts: list[str] = Field(default_factory=list)
    identified_limitations: list[str] = Field(default_factory=list)
    confidence: ReasoningConfidenceBreakdown
    evidence_quality: EvidenceQualityReport
    recommended_interpretation: str = Field(min_length=1)
    review_required: bool
    abstained: bool


class ReasoningRunRequest(BaseModel):
    """Public API request to execute Phase 5 AI reasoning over claims/documents."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=3, max_length=2000)
    document_ids: list[UUID] = Field(default_factory=list)
    claim_ids: list[UUID] = Field(default_factory=list)
    verification_id: UUID | None = None
    as_of_date: date | None = None
    entity: str | None = Field(default=None, min_length=1, max_length=255)
    attribute: str | None = Field(default=None, min_length=1, max_length=255)
    clause_id: str | None = Field(default=None, min_length=1, max_length=100)
    token_budget: int | None = Field(default=None, ge=500, le=128000)

    @model_validator(mode="after")
    def validate_scope_present(self) -> ReasoningRunRequest:
        if not self.document_ids and not self.claim_ids and self.verification_id is None:
            raise ValueError(
                "At least one of document_ids, claim_ids, or verification_id must be provided"
            )
        return self


class ClaimReasoningRequest(BaseModel):
    """Request payload for single-claim AI reasoning endpoint."""

    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(default=None, min_length=3, max_length=2000)
    compare_document_ids: list[UUID] = Field(default_factory=list)
    as_of_date: date | None = None
    token_budget: int | None = Field(default=None, ge=500, le=128000)


class DocumentReasoningRequest(BaseModel):
    """Request payload for document-level AI reasoning endpoint."""

    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(default=None, min_length=3, max_length=2000)
    as_of_date: date | None = None
    entity: str | None = Field(default=None, min_length=1, max_length=255)
    attribute: str | None = Field(default=None, min_length=1, max_length=255)
    clause_id: str | None = Field(default=None, min_length=1, max_length=100)
    token_budget: int | None = Field(default=None, ge=500, le=128000)


class ReasoningRecordResponse(BaseModel):
    """Persisted API representation of a completed Phase 5 AI reasoning run."""

    model_config = ConfigDict(extra="forbid")

    reasoning_id: UUID
    verification_id: UUID | None = None
    primary_claim_id: UUID | None = None
    query: str = Field(min_length=1)
    reasoning_type: ReasoningType
    as_of_date: date | None = None
    status: ProcessingStatus
    classification: ReasoningClassification
    deterministic_decision: VerificationDecision
    primary_abstention_reason: AbstentionReasonCode | None = None
    reason_codes: list[AbstentionReasonCode] = Field(default_factory=list)
    review_required: bool
    abstained: bool
    injection_flagged: bool
    safety_override_applied: bool = False
    ai_confidence: float = Field(ge=0.0, le=1.0)
    execution_mode: ExecutionMode
    execution_mode_label: str
    model_name: str
    prompt_version: str
    token_budget_used: int = Field(ge=0)
    document_ids: list[UUID] = Field(default_factory=list)
    version_snapshot: dict[str, list[str]] = Field(default_factory=dict)
    explanation: ReasoningExplanation
    evidence_links: list[GroundedEvidenceLink] = Field(default_factory=list)
    comparison_types: list[ComparisonType] = Field(default_factory=list)
    error_details: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class ReasoningListResponse(BaseModel):
    """Paginated list of persisted AI reasoning runs."""

    model_config = ConfigDict(extra="forbid")

    items: list[ReasoningRecordResponse]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)


class ReasoningExplanationResponse(BaseModel):
    """Explanation-focused view of a persisted AI reasoning run."""

    model_config = ConfigDict(extra="forbid")

    reasoning_id: UUID
    verification_id: UUID | None = None
    reasoning_type: ReasoningType
    classification: ReasoningClassification
    deterministic_decision: VerificationDecision
    reason_codes: list[AbstentionReasonCode] = Field(default_factory=list)
    review_required: bool
    abstained: bool
    explanation: ReasoningExplanation
    model_name: str
    prompt_version: str
    created_at: datetime
