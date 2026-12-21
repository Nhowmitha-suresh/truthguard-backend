"""Pydantic v2 schemas for dashboard aggregates, global search, readiness, and settings."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.enums import ExecutionMode


class CanonicalIntelligenceCounts(BaseModel):
    """Single source-of-truth canonical conflict, supersession, and resolution counts."""

    model_config = ConfigDict(extra="forbid")

    detected_conflicts: int = Field(default=0, ge=0)
    actual_contradictions: int = Field(default=0, ge=0)
    verified_contradictions: int = Field(default=0, ge=0)
    temporal_conflicts: int = Field(default=0, ge=0)
    stale_information_count: int = Field(default=0, ge=0)
    superseded_rules: int = Field(default=0, ge=0)
    duplicate_documents: int = Field(default=0, ge=0)
    conditional_exceptions: int = Field(default=0, ge=0)
    verified_agreements: int = Field(default=0, ge=0)
    unsupported_claims: int = Field(default=0, ge=0)
    unresolved_cases: int = Field(default=0, ge=0)
    resolved_conflicts: int = Field(default=0, ge=0)
    escalated_reviews: int = Field(default=0, ge=0)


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
    canonical_counts: CanonicalIntelligenceCounts = Field(
        default_factory=CanonicalIntelligenceCounts
    )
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
    llm_provider: str = "deterministic"
    llm_connection_status: str = "DETERMINISTIC"
    llm_last_success_at: datetime | None = None
    llm_last_error: str | None = None


class PersistenceIntegrityResponse(BaseModel):
    """Non-destructive diagnostic report across SQLite, uploads, Chroma, and Knowledge Graph."""

    model_config = ConfigDict(extra="forbid")

    checked_at: datetime
    backend_root: str
    database_path: str | None = None
    database_exists: bool
    alembic_version: str | None = None
    upload_dir: str
    chroma_dir: str
    graph_path: str
    ai_lab_dir: str
    document_count: int = Field(ge=0)
    chunk_count: int = Field(ge=0)
    missing_upload_files: list[dict[str, Any]] = Field(default_factory=list)
    orphan_upload_files: list[dict[str, Any]] = Field(default_factory=list)
    graph_exists: bool
    graph_in_sync: bool
    graph_node_count: int = Field(default=0, ge=0)
    graph_document_node_count: int = Field(default=0, ge=0)
    missing_graph_document_ids: list[str] = Field(default_factory=list)
    chroma_file_count: int = Field(default=0, ge=0)
    chroma_indexed_chunks: int = Field(default=0, ge=0)
    missing_embedding_chunk_ids: list[str] = Field(default_factory=list)
    embedding_status: str = "READY"
    embedding_error: str | None = None
    pending_embedding_documents: list[str] = Field(default_factory=list)
    accidental_root_db_path: str | None = None
    warnings: list[str] = Field(default_factory=list)
    healthy: bool
