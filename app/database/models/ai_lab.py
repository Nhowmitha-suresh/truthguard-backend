"""SQLAlchemy ORM models for the TruthGuard AI Training, Model Registry, and Explainability Lab."""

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
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.models.document import utc_now

if TYPE_CHECKING:
    from app.database.models.reasoning import AIReasoningRecord
    from app.database.models.verification import VerificationRecord


class TrainingDataset(Base):
    """Validated JSONL training/validation/test dataset persisted for fine-tuning."""

    __tablename__ = "training_datasets"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('SYNTHETIC', 'ORG_APPROVED', 'UPLOADED_JSONL')",
            name="ck_training_datasets_source_valid",
        ),
        CheckConstraint(
            "validation_status IN ('VALID', 'INVALID', 'WARNING')",
            name="ck_training_datasets_status_valid",
        ),
        Index("ix_training_datasets_created_at", "created_at"),
    )

    dataset_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    version: Mapped[str] = mapped_column(String(40), nullable=False, default="v1.0")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source_type: Mapped[str] = mapped_column(String(40), nullable=False, default="UPLOADED_JSONL")
    org_data_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)

    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    validation_status: Mapped[str] = mapped_column(String(20), nullable=False, default="VALID")

    total_records: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    valid_records: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    invalid_records: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicate_records: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    train_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    val_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    test_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    category_counts: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    split_manifest: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    validation_errors: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    preview_samples: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)

    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class TrainingJob(Base):
    """Isolated QLoRA/LoRA fine-tuning job lifecycle and live metrics tracking."""

    __tablename__ = "training_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('QUEUED', 'VALIDATING', 'RUNNING', 'COMPLETED', 'FAILED', 'CANCELLED')",
            name="ck_training_jobs_status_valid",
        ),
        CheckConstraint(
            "training_method IN ('QLoRA', 'LoRA')",
            name="ck_training_jobs_method_valid",
        ),
        Index("ix_training_jobs_status", "status"),
        Index("ix_training_jobs_created_at", "created_at"),
    )

    job_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(
        ForeignKey("training_datasets.dataset_id", ondelete="RESTRICT"),
        nullable=False,
    )
    base_model: Mapped[str] = mapped_column(String(120), nullable=False, default="qwen3:8b")
    output_model_name: Mapped[str] = mapped_column(String(160), nullable=False)
    training_method: Mapped[str] = mapped_column(String(30), nullable=False, default="QLoRA")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="QUEUED")
    dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    hyperparameters: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    hardware_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    current_epoch: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_epochs: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    current_step: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_steps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    training_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    validation_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    learning_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    gpu_memory_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    elapsed_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    eta_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)

    logs: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    checkpoint_dir: Mapped[str | None] = mapped_column(Text, nullable=True)
    artifact_dir: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    dataset: Mapped[TrainingDataset] = relationship(foreign_keys=[dataset_id])
    metrics: Mapped[list[TrainingMetric]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="TrainingMetric.step",
    )


class TrainingMetric(Base):
    """Per-step training and validation telemetry emitted by a TrainingJob."""

    __tablename__ = "training_metrics"
    __table_args__ = (Index("ix_training_metrics_job_id", "job_id"),)

    metric_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("training_jobs.job_id", ondelete="CASCADE"),
        nullable=False,
    )
    epoch: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    step: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    training_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    validation_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    learning_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    gpu_memory_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    job: Mapped[TrainingJob] = relationship(back_populates="metrics")


class ModelArtifact(Base):
    """Stored adapter, merged weights, or Ollama GGUF/Modelfile export artifact."""

    __tablename__ = "model_artifacts"
    __table_args__ = (
        CheckConstraint(
            "artifact_type IN ('BASE_PRETRAINED', 'LORA_ADAPTER', 'MERGED_MODEL', 'GGUF_EXPORT')",
            name="ck_model_artifacts_type_valid",
        ),
    )

    artifact_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_id: Mapped[str | None] = mapped_column(
        ForeignKey("training_jobs.job_id", ondelete="SET NULL"),
        nullable=True,
    )
    artifact_type: Mapped[str] = mapped_column(String(40), nullable=False)
    local_path: Mapped[str] = mapped_column(Text, nullable=False)
    modelfile_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    ollama_model_tag: Mapped[str | None] = mapped_column(String(160), nullable=True)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class ModelRegistryEntry(Base):
    """Registered pre-trained and fine-tuned models with deployment and rollback tracking."""

    __tablename__ = "model_registry_entries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PRETRAINED', 'REGISTERED', 'EVALUATED', 'DEPLOYED', 'ARCHIVED')",
            name="ck_model_registry_status_valid",
        ),
        CheckConstraint(
            "deployment_status IN ('ACTIVE', 'STANDBY', 'ROLLED_BACK', 'NOT_DEPLOYED')",
            name="ck_model_registry_deploy_valid",
        ),
        Index("ix_model_registry_created_at", "created_at"),
    )

    model_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    model_name: Mapped[str] = mapped_column(String(160), nullable=False)
    base_model: Mapped[str] = mapped_column(String(120), nullable=False, default="qwen3:8b")
    model_version: Mapped[str] = mapped_column(String(40), nullable=False, default="v1.0")
    training_method: Mapped[str] = mapped_column(String(40), nullable=False, default="pre-trained")
    is_pretrained_baseline: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    dataset_id: Mapped[str | None] = mapped_column(
        ForeignKey("training_datasets.dataset_id", ondelete="SET NULL"),
        nullable=True,
    )
    dataset_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    artifact_id: Mapped[str | None] = mapped_column(
        ForeignKey("model_artifacts.artifact_id", ondelete="SET NULL"),
        nullable=True,
    )

    evaluation_metrics: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="REGISTERED")
    deployment_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="NOT_DEPLOYED"
    )
    ollama_model_tag: Mapped[str | None] = mapped_column(String(160), nullable=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")

    promoted_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    training_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    artifact: Mapped[ModelArtifact | None] = relationship(foreign_keys=[artifact_id])


class ModelEvaluation(Base):
    """Held-out evaluation comparing baseline pre-trained vs candidate model."""

    __tablename__ = "model_evaluations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('COMPLETED', 'FAILED', 'NOT_RUN')",
            name="ck_model_evaluations_status_valid",
        ),
        Index("ix_model_evaluations_created_at", "created_at"),
    )

    evaluation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    baseline_model_id: Mapped[str] = mapped_column(
        ForeignKey("model_registry_entries.model_id", ondelete="RESTRICT"),
        nullable=False,
    )
    candidate_model_id: Mapped[str | None] = mapped_column(
        ForeignKey("model_registry_entries.model_id", ondelete="SET NULL"),
        nullable=True,
    )
    dataset_id: Mapped[str | None] = mapped_column(
        ForeignKey("training_datasets.dataset_id", ondelete="SET NULL"),
        nullable=True,
    )
    execution_mode: Mapped[str] = mapped_column(String(40), nullable=False, default="deterministic")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="COMPLETED")

    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    metrics_baseline: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    metrics_candidate: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    metric_deltas: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    confusion_matrix: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    per_category: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    failed_examples: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)

    latency_ms_baseline: Mapped[float | None] = mapped_column(Float, nullable=True)
    latency_ms_candidate: Mapped[float | None] = mapped_column(Float, nullable=True)
    token_usage: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")

    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class DecisionTrace(Base):
    """Immutable audit trace capturing how TruthGuard produced a verification/reasoning decision."""

    __tablename__ = "decision_traces"
    __table_args__ = (
        Index("ix_decision_traces_verification_id", "verification_id"),
        Index("ix_decision_traces_reasoning_id", "reasoning_id"),
        Index("ix_decision_traces_created_at", "created_at"),
    )

    trace_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    execution_id: Mapped[str] = mapped_column(String(64), nullable=False)
    verification_id: Mapped[str | None] = mapped_column(
        ForeignKey("verification_records.verification_id", ondelete="CASCADE"),
        nullable=True,
    )
    reasoning_id: Mapped[str | None] = mapped_column(
        ForeignKey("ai_reasoning_records.reasoning_id", ondelete="CASCADE"),
        nullable=True,
    )

    query: Mapped[str] = mapped_column(Text, nullable=False)
    decision: Mapped[str] = mapped_column(String(60), nullable=False)
    verification_status: Mapped[str] = mapped_column(String(60), nullable=False)
    decision_summary: Mapped[str] = mapped_column(Text, nullable=False)
    model_version_used: Mapped[str] = mapped_column(String(160), nullable=False)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    human_review_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    abstention_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)

    retrieval_weights: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    retrieval_trace: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    claims: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    evidence: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    relationship_analysis: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    temporal_checks: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    authority_checks: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    llm_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_checks: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    verification: Mapped[VerificationRecord | None] = relationship(foreign_keys=[verification_id])
    reasoning: Mapped[AIReasoningRecord | None] = relationship(foreign_keys=[reasoning_id])
    steps: Mapped[list[DecisionTraceStep]] = relationship(
        back_populates="trace",
        cascade="all, delete-orphan",
        order_by="DecisionTraceStep.step_order",
    )


class DecisionTraceStep(Base):
    """Single stage inside the 13-step Explainable AI Decision Explorer pipeline."""

    __tablename__ = "decision_trace_steps"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PASSED', 'FAILED', 'WARNING', 'NOT_AVAILABLE')",
            name="ck_decision_trace_steps_status_valid",
        ),
        Index("ix_decision_trace_steps_trace_id", "trace_id"),
    )

    step_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    trace_id: Mapped[str] = mapped_column(
        ForeignKey("decision_traces.trace_id", ondelete="CASCADE"),
        nullable=False,
    )
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    stage_key: Mapped[str] = mapped_column(String(60), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    beginner_title: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    service_name: Mapped[str] = mapped_column(String(120), nullable=False)
    simple_explanation: Mapped[str] = mapped_column(Text, nullable=False)
    technical_explanation: Mapped[str] = mapped_column(Text, nullable=False)
    input_summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    output_summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    source_references: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    trace: Mapped[DecisionTrace] = relationship(back_populates="steps")
