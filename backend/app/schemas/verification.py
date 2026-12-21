"""Pydantic v2 schemas for verification, citations, quality dimensions, traces, and API errors."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.amendments import (
    AmendmentExtractionResponse,
    AuthorityComparisonResult,
    TemporalResolutionResult,
    TemporalValidityAssessment,
)
from app.schemas.claims import (
    ClaimComparison,
    CrossDocumentClaimComparison,
    EvidencePassage,
    NormalizedClaim,
)
from app.schemas.enums import (
    ABSTENTION_PRECEDENCE,
    AbstentionReasonCode,
    EmbeddingServiceState,
    ExecutionMode,
    ProcessingStatus,
    QualityLevel,
    VerificationDecision,
)


class ErrorResponse(BaseModel):
    """Standardized API error payload."""

    model_config = ConfigDict(extra="forbid")

    error_code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    """Health check payload returned by GET /health."""

    model_config = ConfigDict(extra="forbid")

    status: str
    app_name: str
    version: str
    environment: str
    execution_mode: ExecutionMode
    execution_mode_label: str
    llm_model: str
    embedding_model: str
    embedding_status: EmbeddingServiceState = EmbeddingServiceState.READY
    embedding_error: str | None = None
    vector_service_healthy: bool = True
    timestamp: datetime


class RetrievalScoreBreakdown(BaseModel):
    """Component ranking signals for Hybrid Graph RAG (strictly ranking signals, not truth)."""

    model_config = ConfigDict(extra="forbid")

    semantic_score: float = Field(ge=0.0, le=1.0)
    keyword_score: float = Field(ge=0.0, le=1.0)
    graph_proximity: float = Field(ge=0.0, le=1.0)
    authority_score: float = Field(ge=0.0, le=1.0)
    temporal_validity: float = Field(ge=0.0, le=1.0)
    combined_ranking_signal: float = Field(ge=0.0, le=1.0)
    note: str = "Ranking signal only; not a truth probability."


class CitationCheck(BaseModel):
    """Deterministic validation outcome for a single cited passage."""

    model_config = ConfigDict(extra="forbid")

    citation_id: str = Field(min_length=1)
    document_id: str
    chunk_id: str
    page_number: int = Field(ge=1)
    clause_id: str | None = None
    stated_value: Any = None
    document_exists: bool
    page_exists: bool
    chunk_exists: bool
    is_verbatim_substring: bool
    matches_entity_attribute: bool
    supports_stated_value: bool
    temporally_valid: bool
    is_valid: bool
    failure_reasons: list[str] = Field(default_factory=list)


class EvidenceQualityDimension(BaseModel):
    """Single qualitative evidence quality dimension."""

    model_config = ConfigDict(extra="forbid")

    dimension: str
    level: QualityLevel
    explanation: str


class EvidenceQualityReport(BaseModel):
    """Multi-dimensional evidence quality breakdown without fabricated combined scores."""

    model_config = ConfigDict(extra="forbid")

    source_authority: EvidenceQualityDimension
    source_reliability: EvidenceQualityDimension
    relevance: EvidenceQualityDimension
    temporal_validity: EvidenceQualityDimension
    independent_agreement: EvidenceQualityDimension
    extraction_quality: EvidenceQualityDimension
    citation_validity: EvidenceQualityDimension


class AgentTraceEvent(BaseModel):
    """Persisted trace event for one LangGraph agent step."""

    model_config = ConfigDict(extra="forbid")

    trace_id: str = Field(min_length=1)
    verification_id: str = Field(min_length=1)
    iteration: int = Field(ge=1)
    agent_name: str = Field(min_length=1)
    status: str = Field(min_length=1)
    input_summary: dict[str, Any] = Field(default_factory=dict)
    output_summary: dict[str, Any] = Field(default_factory=dict)
    duration_ms: float = Field(ge=0.0)
    timestamp: datetime


class VerificationEvidenceItem(BaseModel):
    """Evidence passage enriched with retrieval signals and citation status."""

    model_config = ConfigDict(extra="forbid")

    passage: EvidencePassage
    ranking_signals: RetrievalScoreBreakdown
    citation_check: CitationCheck | None = None


class VerificationRunRequest(BaseModel):
    """Request body for POST /api/verification/run."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=3, max_length=2000)
    document_ids: list[str] = Field(default_factory=list)
    as_of_date: date | None = None


class VerificationRunResponse(BaseModel):
    """Immediate response returned when queueing/starting a verification run."""

    model_config = ConfigDict(extra="forbid")

    verification_id: str = Field(min_length=1)
    status: ProcessingStatus
    execution_mode: ExecutionMode
    execution_mode_label: str


class VerificationResultSchema(BaseModel):
    """Complete verifiable output returned for a query."""

    model_config = ConfigDict(extra="forbid")

    verification_id: str = Field(min_length=1)
    query: str
    as_of_date: date | None = None
    status: ProcessingStatus
    decision: VerificationDecision | None = None
    reason_codes: list[AbstentionReasonCode] = Field(default_factory=list)
    review_required: bool = False
    execution_mode: ExecutionMode
    execution_mode_label: str
    resolved_value: Any = None
    resolved_unit: str | None = None
    explanation: str = ""
    claims: list[NormalizedClaim] = Field(default_factory=list)
    comparisons: list[ClaimComparison] = Field(default_factory=list)
    citations: list[CitationCheck] = Field(default_factory=list)
    evidence: list[VerificationEvidenceItem] = Field(default_factory=list)
    evidence_quality: EvidenceQualityReport | None = None
    injection_flagged: bool = False
    iterations: int = Field(default=0, ge=0)
    created_at: datetime
    completed_at: datetime | None = None


_PRECEDENCE_INDEX: dict[AbstentionReasonCode, int] = {
    code: idx for idx, code in enumerate(ABSTENTION_PRECEDENCE)
}


def _validate_reason_code_invariants(
    *,
    reason_codes: list[AbstentionReasonCode],
    primary_abstention_reason: AbstentionReasonCode | None,
    decision: VerificationDecision,
    injection_flagged: bool,
) -> None:
    if len(reason_codes) != len(set(reason_codes)):
        raise ValueError("reason_codes must not contain duplicate AbstentionReasonCode values")
    expected_order = sorted(
        reason_codes,
        key=lambda code: _PRECEDENCE_INDEX.get(code, len(ABSTENTION_PRECEDENCE)),
    )
    if reason_codes != expected_order:
        raise ValueError("reason_codes must be ordered strictly by ABSTENTION_PRECEDENCE")
    expected_primary = reason_codes[0] if reason_codes else None
    if primary_abstention_reason != expected_primary:
        raise ValueError(
            "primary_abstention_reason must match the first entry in ordered reason_codes"
        )
    if decision == VerificationDecision.VERIFIED and (reason_codes or injection_flagged):
        raise ValueError("VERIFIED cannot have triggered abstention reasons or injection flags")
    if decision == VerificationDecision.CONTRADICTED and (reason_codes or injection_flagged):
        raise ValueError(
            "CONTRADICTED cannot have unresolved abstention reasons or injection flags"
        )


class VerificationDocumentRef(BaseModel):
    """Typed reference linking a verification run to a source document and optional version."""

    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    version_id: UUID | None = None
    role: str = Field(default="evaluated", min_length=1, max_length=50)


class VerificationClaimRef(BaseModel):
    """Typed reference linking a verification run to an evaluated claim and optional evidence."""

    model_config = ConfigDict(extra="forbid")

    claim_id: UUID
    evidence_id: UUID | None = None
    role: str = Field(default="evaluated", min_length=1, max_length=50)


class VerificationEvidenceRef(BaseModel):
    """Typed reference linking a verification run to provenance evidence and optional amendment."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: UUID
    document_id: UUID
    amendment_id: UUID | None = None
    provenance_valid: bool
    injection_flagged: bool = False
    role: str = Field(default="supporting", min_length=1, max_length=50)


class AbstentionGateInput(BaseModel):
    """Structured deterministic input bundle evaluated by the Phase 4D abstention gate."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=2000)
    as_of_date: date | None = None
    execution_mode: ExecutionMode = ExecutionMode.DETERMINISTIC
    document_ids: list[UUID] = Field(default_factory=list)
    claim_ids: list[UUID] = Field(default_factory=list)
    evidence_ids: list[UUID] = Field(default_factory=list)
    citations: list[CitationCheck] = Field(default_factory=list)
    comparisons: list[CrossDocumentClaimComparison] = Field(default_factory=list)
    authority_results: list[AuthorityComparisonResult] = Field(default_factory=list)
    temporal_results: list[TemporalResolutionResult] = Field(default_factory=list)
    temporal_validities: list[TemporalValidityAssessment] = Field(default_factory=list)
    amendment_extractions: list[AmendmentExtractionResponse] = Field(default_factory=list)
    evidence_quality: EvidenceQualityReport | None = None
    minimum_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    uncovered_material_claim: bool = False
    incomplete_reference: bool = False
    unsupported_inference: bool = False
    low_extraction_quality: bool = False
    critical_conflict_unresolved: bool = False
    confirmed_contradiction: bool = False
    require_authority_gate: bool = True
    require_temporal_gate: bool = True
    iterations: int = Field(default=1, ge=0)
    max_iterations: int = Field(default=3, ge=1)
    max_iterations_reached: bool = False
    resolved_value: Any = None
    resolved_unit: str | None = None


class AbstentionGateResult(BaseModel):
    """Deterministic output of the Abstention Precedence Gate."""

    model_config = ConfigDict(extra="forbid")

    decision: VerificationDecision
    primary_abstention_reason: AbstentionReasonCode | None = None
    reason_codes: list[AbstentionReasonCode] = Field(default_factory=list)
    review_required: bool
    injection_flagged: bool
    provenance_verified: bool
    temporal_resolved: bool
    authority_resolved: bool
    contradiction_confirmed: bool = False
    resolved_value: Any = None
    resolved_unit: str | None = None
    explanation: str = ""
    gate_summary: dict[str, Any] = Field(default_factory=dict)
    document_links: list[VerificationDocumentRef] = Field(default_factory=list)
    claim_links: list[VerificationClaimRef] = Field(default_factory=list)
    evidence_links: list[VerificationEvidenceRef] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_invariants(self) -> AbstentionGateResult:
        _validate_reason_code_invariants(
            reason_codes=self.reason_codes,
            primary_abstention_reason=self.primary_abstention_reason,
            decision=self.decision,
            injection_flagged=self.injection_flagged,
        )
        if self.decision == VerificationDecision.VERIFIED and (
            not self.provenance_verified
            or not self.temporal_resolved
            or not self.authority_resolved
            or self.contradiction_confirmed
        ):
            raise ValueError(
                "VERIFIED requires provenance_verified, temporal_resolved, "
                "authority_resolved, and no contradiction"
            )
        return self


class VerificationRecordResponse(BaseModel):
    """Persisted immutable verification record returned by repositories and services."""

    model_config = ConfigDict(extra="forbid")

    verification_id: UUID
    query: str = Field(min_length=1)
    as_of_date: date | None = None
    execution_mode: ExecutionMode
    status: ProcessingStatus
    decision: VerificationDecision
    primary_abstention_reason: AbstentionReasonCode | None = None
    reason_codes: list[AbstentionReasonCode] = Field(default_factory=list)
    review_required: bool
    injection_flagged: bool
    resolved_value: str | None = None
    resolved_unit: str | None = None
    explanation: str = ""
    gate_summary: dict[str, Any] = Field(default_factory=dict)
    iterations: int = Field(ge=0)
    document_links: list[VerificationDocumentRef] = Field(default_factory=list)
    claim_links: list[VerificationClaimRef] = Field(default_factory=list)
    evidence_links: list[VerificationEvidenceRef] = Field(default_factory=list)
    created_at: datetime
    completed_at: datetime | None = None

    @model_validator(mode="after")
    def check_invariants(self) -> VerificationRecordResponse:
        _validate_reason_code_invariants(
            reason_codes=self.reason_codes,
            primary_abstention_reason=self.primary_abstention_reason,
            decision=self.decision,
            injection_flagged=self.injection_flagged,
        )
        return self

    def to_verification_result_schema(self) -> VerificationResultSchema:
        """Convert persisted record to the existing Phase 0 VerificationResultSchema contract."""
        return VerificationResultSchema(
            verification_id=str(self.verification_id),
            query=self.query,
            as_of_date=self.as_of_date,
            status=self.status,
            decision=self.decision,
            reason_codes=list(self.reason_codes),
            review_required=self.review_required,
            execution_mode=self.execution_mode,
            execution_mode_label=self.execution_mode.display_label,
            resolved_value=self.resolved_value,
            resolved_unit=self.resolved_unit,
            explanation=self.explanation,
            injection_flagged=self.injection_flagged,
            iterations=self.iterations,
            created_at=self.created_at,
            completed_at=self.completed_at,
        )


class VerificationEvaluateRequest(BaseModel):
    """Strict public API request for server-side deterministic verification.

    Never accepts client-supplied decisions, abstention codes, comparisons,
    or authority/temporal overrides.
    """

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=3, max_length=2000)
    document_ids: list[UUID] = Field(default_factory=list)
    claim_ids: list[UUID] = Field(default_factory=list)
    evidence_ids: list[UUID] = Field(default_factory=list)
    as_of_date: date | None = None
    entity: str | None = Field(default=None, min_length=1, max_length=255)
    attribute: str | None = Field(default=None, min_length=1, max_length=255)
    clause_id: str | None = Field(default=None, min_length=1, max_length=100)


class VerificationHistoryListResponse(BaseModel):
    """Paginated historical list of verification runs."""

    model_config = ConfigDict(extra="forbid")

    items: list[VerificationRecordResponse]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
