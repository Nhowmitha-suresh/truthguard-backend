"""SQLAlchemy ORM models for Phase 6 durable workflows, stages, and events."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.models.document import utc_now

if TYPE_CHECKING:
    from app.database.models.document import Document
    from app.database.models.reasoning import AIReasoningRecord
    from app.database.models.verification import VerificationRecord


class WorkflowRun(Base):
    """Durable workflow run persisted in SQLite for execution, retry, recovery, and tracking."""

    __tablename__ = "workflow_runs"
    __table_args__ = (
        CheckConstraint(
            "workflow_type IN ("
            "'FULL_DOCUMENT_PIPELINE', 'VERIFICATION_PIPELINE', "
            "'REASONING_PIPELINE', 'GRAPH_REBUILD'"
            ")",
            name="ck_workflow_run_type_valid",
        ),
        CheckConstraint(
            "status IN ("
            "'QUEUED', 'RUNNING', 'RETRYING', 'COMPLETED', "
            "'FAILED', 'CANCELLED', 'TIMED_OUT'"
            ")",
            name="ck_workflow_run_status_valid",
        ),
        CheckConstraint(
            "progress_pct >= 0 AND progress_pct <= 100",
            name="ck_workflow_run_progress_valid",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_workflow_run_attempts_valid"),
        CheckConstraint("max_retries >= 0", name="ck_workflow_run_max_retries_valid"),
        CheckConstraint("timeout_seconds >= 1", name="ck_workflow_run_timeout_valid"),
        UniqueConstraint("idempotency_key", name="uq_workflow_runs_idempotency_key"),
        Index("ix_workflow_runs_status", "status"),
        Index("ix_workflow_runs_type", "workflow_type"),
        Index("ix_workflow_runs_document_id", "document_id"),
        Index("ix_workflow_runs_created_at", "created_at"),
    )

    workflow_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workflow_type: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="QUEUED")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    trigger_source: Mapped[str] = mapped_column(String(40), nullable=False, default="API")
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")

    document_id: Mapped[str | None] = mapped_column(
        ForeignKey("documents.document_id", ondelete="SET NULL"), nullable=True
    )
    verification_id: Mapped[str | None] = mapped_column(
        ForeignKey("verification_records.verification_id", ondelete="SET NULL"), nullable=True
    )
    reasoning_id: Mapped[str | None] = mapped_column(
        ForeignKey("ai_reasoning_records.reasoning_id", ondelete="SET NULL"), nullable=True
    )

    input_payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    output_payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    current_stage: Mapped[str | None] = mapped_column(String(50), nullable=True)
    progress_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=180)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    document: Mapped[Document | None] = relationship("Document")
    verification: Mapped[VerificationRecord | None] = relationship("VerificationRecord")
    reasoning: Mapped[AIReasoningRecord | None] = relationship("AIReasoningRecord")

    stages: Mapped[list[WorkflowStage]] = relationship(
        back_populates="workflow",
        cascade="all, delete-orphan",
        order_by="WorkflowStage.stage_order",
    )
    events: Mapped[list[WorkflowEvent]] = relationship(
        back_populates="workflow",
        cascade="all, delete-orphan",
        order_by="WorkflowEvent.created_at",
    )


class WorkflowStage(Base):
    """Per-stage execution checkpoint inside a WorkflowRun."""

    __tablename__ = "workflow_stages"
    __table_args__ = (
        CheckConstraint(
            "stage_name IN ("
            "'INGESTION', 'EVIDENCE_EXTRACTION', 'CLAIM_EXTRACTION', "
            "'AMENDMENT_RESOLUTION', 'GRAPH_SYNC', 'VERIFICATION_GATE', "
            "'AI_REASONING', 'HUMAN_REVIEW_ENQUEUE'"
            ")",
            name="ck_workflow_stage_name_valid",
        ),
        CheckConstraint(
            "status IN ("
            "'PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'SKIPPED', 'RETRYING', 'CANCELLED'"
            ")",
            name="ck_workflow_stage_status_valid",
        ),
        UniqueConstraint("workflow_id", "stage_name", name="uq_workflow_stage_unique"),
        Index("ix_workflow_stages_workflow_id", "workflow_id"),
    )

    stage_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(
        ForeignKey("workflow_runs.workflow_id", ondelete="CASCADE"), nullable=False
    )
    stage_order: Mapped[int] = mapped_column(Integer, nullable=False)
    stage_name: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="PENDING")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)

    input_summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    output_summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    workflow: Mapped[WorkflowRun] = relationship(back_populates="stages")


class WorkflowEvent(Base):
    """Chronological execution log entry for workflow observability and SSE streaming."""

    __tablename__ = "workflow_events"
    __table_args__ = (
        Index("ix_workflow_events_workflow_id", "workflow_id"),
        Index("ix_workflow_events_created_at", "created_at"),
    )

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(
        ForeignKey("workflow_runs.workflow_id", ondelete="CASCADE"), nullable=False
    )
    stage_name: Mapped[str | None] = mapped_column(String(50), nullable=True)
    level: Mapped[str] = mapped_column(String(20), nullable=False, default="INFO")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    workflow: Mapped[WorkflowRun] = relationship(back_populates="events")
