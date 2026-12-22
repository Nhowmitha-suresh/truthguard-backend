"""Pydantic v2 schemas for owner-isolated temporary document sessions (Ask TruthGuard)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class TempSessionCreateRequest(BaseModel):
    """Request payload to create a new isolated temporary document session."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=255)
    ttl_hours: int = Field(default=24, ge=1, le=168)


class TempSessionDocSummary(BaseModel):
    """Summary of a document uploaded into a temporary session."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    filename: str
    document_type: str
    authority_rank: int
    effective_date: date | None = None
    chunk_count: int = 0
    claim_count: int = 0
    injection_flagged: bool = False
    created_at: datetime


class TempSessionConflictItem(BaseModel):
    """Cross-document relationship or conflict detected strictly within the temporary session."""

    model_config = ConfigDict(extra="forbid")

    relationship_id: str
    relationship_type: str
    source_document_id: str | None = None
    source_filename: str | None = None
    target_document_id: str | None = None
    target_filename: str | None = None
    effective_date: str | None = None
    confidence: float | None = None
    explanation: str


class TempSessionResponse(BaseModel):
    """Complete view of an active isolated temporary session."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    title: str
    status: str
    owner_username: str
    expires_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    documents: list[TempSessionDocSummary] = Field(default_factory=list)
    relationship_count: int = 0
    conflict_count: int = 0
    amendment_count: int = 0


class TempSessionListResponse(BaseModel):
    """Paginated/owned list of active temporary sessions for the current user."""

    model_config = ConfigDict(extra="forbid")

    items: list[TempSessionResponse] = Field(default_factory=list)
    total: int = 0


class TempSessionUploadItemResult(BaseModel):
    """Per-file outcome inside a temporary session multi-file upload."""

    model_config = ConfigDict(extra="forbid")

    filename: str
    document_id: str | None = None
    status: str
    document_type: str | None = None
    is_duplicate: bool = False
    error_message: str | None = None


class TempSessionUploadResponse(BaseModel):
    """Summary of uploading and processing files inside an isolated temporary session."""

    model_config = ConfigDict(extra="forbid")

    session: TempSessionResponse
    uploaded_count: int = 0
    duplicate_count: int = 0
    failed_count: int = 0
    items: list[TempSessionUploadItemResult] = Field(default_factory=list)


class TempSessionAskRequest(BaseModel):
    """Question asked strictly against documents in the target temporary session."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=2, max_length=2000)
    as_of_date: date | None = None


class TempSessionCompareRequest(BaseModel):
    """Optional temporal slice when comparing documents inside a temporary session."""

    model_config = ConfigDict(extra="forbid")

    as_of_date: date | None = None


class TempSessionSourceEvidenceItem(BaseModel):
    """Grounded evidence span cited inside an Ask TruthGuard session answer."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    document_id: str
    filename: str
    page_number: int | None = None
    quote: str
    stance: Literal["SUPPORTS", "CONTRADICTS", "SUPERSEDED", "CONTEXT"]
    effective_date: date | None = None
    authority_rank: int = 0
    evidence_group: (
        Literal[
            "GOVERNING_RULE",
            "APPLICABLE_AMENDMENTS",
            "CONDITIONAL_EXCEPTIONS",
            "CONFLICTING_EVIDENCE",
            "SUPPORTING_CONTEXT",
        ]
        | None
    ) = None


class TempSessionReasoningTraceStep(BaseModel):
    """Human-readable audit trace step for how Ask TruthGuard reached its conclusion."""

    model_config = ConfigDict(extra="forbid")

    step_order: int
    stage: str
    status: Literal["PASSED", "FLAGGED", "SKIPPED"]
    summary: str


class TempSessionAskResponse(BaseModel):
    """Grounded, explainable Q&A response over an isolated temporary session."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    question: str
    as_of_date: date
    temporal_mode: Literal["CURRENT", "HISTORICAL", "FUTURE"]
    answer: str
    classification: str
    confidence: float = Field(ge=0.0, le=1.0)
    abstention_reason: str | None = None
    uncertainty_explanation: str
    active_rule_summary: str | None = None
    supporting_evidence: list[TempSessionSourceEvidenceItem] = Field(default_factory=list)
    contradicting_evidence: list[TempSessionSourceEvidenceItem] = Field(default_factory=list)
    detected_conflicts: list[TempSessionConflictItem] = Field(default_factory=list)
    reasoning_trace: list[TempSessionReasoningTraceStep] = Field(default_factory=list)
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_status: Literal["LIVE_SYNTHESIS", "FALLBACK_ERROR", "DETERMINISTIC", "SKIPPED"] = "SKIPPED"
    llm_error: str | None = None
    decision: str | None = None
    answer_completeness: (
        Literal["VERIFIED", "PARTIALLY_VERIFIED", "UNRESOLVED", "CONTRADICTED"] | None
    ) = None
    short_answer: str | None = None
    detailed_explanation: str | None = None
    structured_analysis: dict[str, Any] | None = None
    response_time_ms: int | None = Field(default=None, ge=0)


class TempSessionCompareResponse(BaseModel):
    """Cross-document conflict and relationship summary for a temporary session."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    as_of_date: date | None = None
    document_count: int
    conflict_count: int
    supersession_count: int
    duplicate_count: int
    agreement_count: int
    relationships: list[TempSessionConflictItem] = Field(default_factory=list)


class TempSessionClearResponse(BaseModel):
    """Confirmation after clearing temporary session documents and storage files."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    deleted_documents: int
    deleted_files: int
    message: str
