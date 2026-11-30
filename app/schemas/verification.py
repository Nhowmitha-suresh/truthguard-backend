"""Pydantic v2 schemas for verification, citations, quality dimensions, traces, and API errors."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.claims import ClaimComparison, EvidencePassage, NormalizedClaim
from app.schemas.enums import (
    AbstentionReasonCode,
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
