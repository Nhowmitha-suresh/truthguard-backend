"""Pydantic v2 schemas for Phase 6 durable workflows, stages, events, and triggers."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.enums import WorkflowStageName, WorkflowStageStatus, WorkflowStatus, WorkflowType


class WorkflowStageSchema(BaseModel):
    """Per-stage execution checkpoint persisted for a WorkflowRun."""

    model_config = ConfigDict(extra="forbid")

    stage_id: str
    workflow_id: str
    stage_order: int = Field(ge=0)
    stage_name: WorkflowStageName
    status: WorkflowStageStatus
    attempt_count: int = Field(ge=0)
    duration_ms: float | None = None
    input_summary: dict[str, Any] = Field(default_factory=dict)
    output_summary: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class WorkflowEventSchema(BaseModel):
    """Chronological execution log entry for a workflow."""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    workflow_id: str
    stage_name: WorkflowStageName | None = None
    level: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class WorkflowRunResponse(BaseModel):
    """Complete persisted WorkflowRun state with stage progress and event log."""

    model_config = ConfigDict(extra="forbid")

    workflow_id: str
    workflow_type: WorkflowType
    status: WorkflowStatus
    idempotency_key: str | None = None
    trigger_source: str
    created_by: str
    document_id: str | None = None
    verification_id: str | None = None
    verification_decision: str | None = None
    reasoning_id: str | None = None
    input_payload: dict[str, Any] = Field(default_factory=dict)
    output_payload: dict[str, Any] = Field(default_factory=dict)
    current_stage: WorkflowStageName | None = None
    progress_pct: int = Field(ge=0, le=100)
    attempt_count: int = Field(ge=0)
    max_retries: int = Field(ge=0)
    timeout_seconds: int = Field(ge=1)
    cancel_requested: bool = False
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    stages: list[WorkflowStageSchema] = Field(default_factory=list)
    events: list[WorkflowEventSchema] = Field(default_factory=list)


class WorkflowRunSummary(BaseModel):
    """Lightweight summary item for paginated workflow lists."""

    model_config = ConfigDict(extra="forbid")

    workflow_id: str
    workflow_type: WorkflowType
    status: WorkflowStatus
    idempotency_key: str | None = None
    trigger_source: str
    created_by: str
    document_id: str | None = None
    verification_id: str | None = None
    verification_decision: str | None = None
    reasoning_id: str | None = None
    current_stage: WorkflowStageName | None = None
    progress_pct: int = Field(ge=0, le=100)
    attempt_count: int = Field(ge=0)
    max_retries: int = Field(ge=0)
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class WorkflowListResponse(BaseModel):
    """Paginated list of WorkflowRun summaries."""

    model_config = ConfigDict(extra="forbid")

    items: list[WorkflowRunSummary]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1)


class DocumentWorkflowTriggerRequest(BaseModel):
    """Request body for running the full document intelligence workflow."""

    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(default=None, max_length=2000)
    as_of_date: date | None = None
    run_reasoning: bool = True
    run_verification: bool = True
    create_relationships: bool = True
    use_llm: bool = True
    force_reprocess: bool = False
    max_retries: int | None = Field(default=None, ge=0, le=10)
    timeout_seconds: int | None = Field(default=None, ge=5, le=3600)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class WorkflowCreateRequest(BaseModel):
    """Generic workflow trigger supporting document, verification, reasoning, or graph rebuild."""

    model_config = ConfigDict(extra="forbid")

    workflow_type: WorkflowType
    document_id: UUID | None = None
    document_ids: list[UUID] = Field(default_factory=list)
    claim_ids: list[UUID] = Field(default_factory=list)
    claim_id: UUID | None = None
    query: str | None = Field(default=None, max_length=2000)
    as_of_date: date | None = None
    run_reasoning: bool = True
    run_verification: bool = True
    use_llm: bool = True
    max_retries: int | None = Field(default=None, ge=0, le=10)
    timeout_seconds: int | None = Field(default=None, ge=5, le=3600)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)
