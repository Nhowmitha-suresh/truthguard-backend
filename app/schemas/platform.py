"""Pydantic v2 schemas for dashboard aggregates, global search, readiness, and settings."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.enums import ExecutionMode


class DecisionCountItem(BaseModel):
    """Decision breakdown count entry."""

    model_config = ConfigDict(extra="forbid")

    label: str
    count: int = Field(ge=0)


class RecentVerificationSummary(BaseModel):
    """Compact verification summary shown on the executive dashboard."""

    model_config = ConfigDict(extra="forbid")

    verification_id: str
    query: str
    decision: str
    primary_abstention_reason: str | None = None
    review_required: bool
    injection_flagged: bool
    created_at: datetime


class RecentWorkflowSummary(BaseModel):
    """Compact workflow summary shown on the executive dashboard."""

    model_config = ConfigDict(extra="forbid")

    workflow_id: str
    workflow_type: str
    status: str
    progress_pct: int
    document_id: str | None = None
    current_stage: str | None = None
    created_at: datetime


class DashboardSummaryResponse(BaseModel):
    """Live database-backed executive metrics for TruthGuard."""

    model_config = ConfigDict(extra="forbid")

    execution_mode: ExecutionMode
    execution_mode_label: str
    total_documents: int = Field(ge=0)
    archived_documents: int = Field(ge=0)
    injection_flagged_documents: int = Field(ge=0)
    total_evidence: int = Field(ge=0)
    total_claims: int = Field(ge=0)
    total_amendments: int = Field(ge=0)
    flagged_amendments: int = Field(ge=0)
    total_verifications: int = Field(ge=0)
    total_reasoning_runs: int = Field(ge=0)
    pending_reviews: int = Field(ge=0)
    completed_reviews: int = Field(ge=0)
    active_workflows: int = Field(ge=0)
    failed_workflows: int = Field(ge=0)
    verification_breakdown: list[DecisionCountItem] = Field(default_factory=list)
    document_type_breakdown: list[DecisionCountItem] = Field(default_factory=list)
    workflow_status_breakdown: list[DecisionCountItem] = Field(default_factory=list)
    recent_verifications: list[RecentVerificationSummary] = Field(default_factory=list)
    recent_workflows: list[RecentWorkflowSummary] = Field(default_factory=list)


class SearchHit(BaseModel):
    """Unified search match across documents, evidence, claims, amendments, and verifications."""

    model_config = ConfigDict(extra="forbid")

    item_type: str
    item_id: str
    title: str
    snippet: str
    document_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None


class GlobalSearchResponse(BaseModel):
    """Paginated/grouped cross-entity search results."""

    model_config = ConfigDict(extra="forbid")

    query: str
    total: int = Field(ge=0)
    hits: list[SearchHit] = Field(default_factory=list)


class ReadinessCheckItem(BaseModel):
    """Component-level health status check."""

    model_config = ConfigDict(extra="forbid")

    name: str
    healthy: bool
    detail: str


class ReadinessResponse(BaseModel):
    """Readiness probe report validating DB, storage, graph cache, and worker pool."""

    model_config = ConfigDict(extra="forbid")

    ready: bool
    checks: list[ReadinessCheckItem]
    timestamp: datetime


class PublicRuntimeSettingsResponse(BaseModel):
    """Non-secret runtime settings and diagnostic configuration."""

    model_config = ConfigDict(extra="forbid")

    app_name: str
    environment: str
    execution_mode: ExecutionMode
    execution_mode_label: str
    llm_model: str
    embedding_model: str
    storage_backend: str
    max_upload_size_mb: int
    classification_confidence_threshold: float
    max_agent_iterations: int
    workflow_max_workers: int
    auth_required: bool
    rate_limit_enabled: bool
    retrieval_weights: dict[str, float]
