"""create_ai_lab_and_decision_trace_tables

Revision ID: b7e3c91d2f40
Revises: 29e25baedf57
Create Date: 2026-12-09 11:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7e3c91d2f40"
down_revision: str | Sequence[str] | None = "29e25baedf57"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create AI Lab training, model registry, evaluation, and decision trace tables."""
    op.create_table(
        "training_datasets",
        sa.Column("dataset_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("version", sa.String(length=40), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("source_type", sa.String(length=40), nullable=False),
        sa.Column("org_data_approved", sa.Boolean(), nullable=False),
        sa.Column("approved_by", sa.String(length=120), nullable=True),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("file_sha256", sa.String(length=64), nullable=False),
        sa.Column("validation_status", sa.String(length=20), nullable=False),
        sa.Column("total_records", sa.Integer(), nullable=False),
        sa.Column("valid_records", sa.Integer(), nullable=False),
        sa.Column("invalid_records", sa.Integer(), nullable=False),
        sa.Column("duplicate_records", sa.Integer(), nullable=False),
        sa.Column("train_count", sa.Integer(), nullable=False),
        sa.Column("val_count", sa.Integer(), nullable=False),
        sa.Column("test_count", sa.Integer(), nullable=False),
        sa.Column("category_counts", sa.JSON(), nullable=False),
        sa.Column("split_manifest", sa.JSON(), nullable=False),
        sa.Column("validation_errors", sa.JSON(), nullable=False),
        sa.Column("preview_samples", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "source_type IN ('SYNTHETIC', 'ORG_APPROVED', 'UPLOADED_JSONL')",
            name=op.f("ck_training_datasets_ck_training_datasets_source_valid"),
        ),
        sa.CheckConstraint(
            "validation_status IN ('VALID', 'INVALID', 'WARNING')",
            name=op.f("ck_training_datasets_ck_training_datasets_status_valid"),
        ),
        sa.PrimaryKeyConstraint("dataset_id", name=op.f("pk_training_datasets")),
    )
    op.create_index(
        op.f("ix_training_datasets_created_at"), "training_datasets", ["created_at"], unique=False
    )

    op.create_table(
        "training_jobs",
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("dataset_id", sa.String(length=36), nullable=False),
        sa.Column("base_model", sa.String(length=120), nullable=False),
        sa.Column("output_model_name", sa.String(length=160), nullable=False),
        sa.Column("training_method", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("dry_run", sa.Boolean(), nullable=False),
        sa.Column("hyperparameters", sa.JSON(), nullable=False),
        sa.Column("hardware_snapshot", sa.JSON(), nullable=False),
        sa.Column("current_epoch", sa.Integer(), nullable=False),
        sa.Column("total_epochs", sa.Integer(), nullable=False),
        sa.Column("current_step", sa.Integer(), nullable=False),
        sa.Column("total_steps", sa.Integer(), nullable=False),
        sa.Column("training_loss", sa.Float(), nullable=True),
        sa.Column("validation_loss", sa.Float(), nullable=True),
        sa.Column("learning_rate", sa.Float(), nullable=True),
        sa.Column("gpu_memory_mb", sa.Float(), nullable=True),
        sa.Column("elapsed_seconds", sa.Float(), nullable=False),
        sa.Column("eta_seconds", sa.Float(), nullable=True),
        sa.Column("logs", sa.JSON(), nullable=False),
        sa.Column("checkpoint_dir", sa.Text(), nullable=True),
        sa.Column("artifact_dir", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=120), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'VALIDATING', 'RUNNING', 'COMPLETED', 'FAILED', 'CANCELLED')",
            name=op.f("ck_training_jobs_ck_training_jobs_status_valid"),
        ),
        sa.CheckConstraint(
            "training_method IN ('QLoRA', 'LoRA')",
            name=op.f("ck_training_jobs_ck_training_jobs_method_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["training_datasets.dataset_id"],
            name=op.f("fk_training_jobs_dataset_id_training_datasets"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("job_id", name=op.f("pk_training_jobs")),
    )
    op.create_index(
        op.f("ix_training_jobs_created_at"), "training_jobs", ["created_at"], unique=False
    )
    op.create_index(op.f("ix_training_jobs_status"), "training_jobs", ["status"], unique=False)

    op.create_table(
        "training_metrics",
        sa.Column("metric_id", sa.String(length=36), nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("epoch", sa.Integer(), nullable=False),
        sa.Column("step", sa.Integer(), nullable=False),
        sa.Column("training_loss", sa.Float(), nullable=True),
        sa.Column("validation_loss", sa.Float(), nullable=True),
        sa.Column("learning_rate", sa.Float(), nullable=True),
        sa.Column("gpu_memory_mb", sa.Float(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["training_jobs.job_id"],
            name=op.f("fk_training_metrics_job_id_training_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("metric_id", name=op.f("pk_training_metrics")),
    )
    op.create_index(
        op.f("ix_training_metrics_job_id"), "training_metrics", ["job_id"], unique=False
    )

    op.create_table(
        "model_artifacts",
        sa.Column("artifact_id", sa.String(length=36), nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=True),
        sa.Column("artifact_type", sa.String(length=40), nullable=False),
        sa.Column("local_path", sa.Text(), nullable=False),
        sa.Column("modelfile_path", sa.Text(), nullable=True),
        sa.Column("ollama_model_tag", sa.String(length=160), nullable=True),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "artifact_type IN ('BASE_PRETRAINED', 'LORA_ADAPTER', 'MERGED_MODEL', 'GGUF_EXPORT')",
            name=op.f("ck_model_artifacts_ck_model_artifacts_type_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["training_jobs.job_id"],
            name=op.f("fk_model_artifacts_job_id_training_jobs"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("artifact_id", name=op.f("pk_model_artifacts")),
    )

    op.create_table(
        "model_registry_entries",
        sa.Column("model_id", sa.String(length=36), nullable=False),
        sa.Column("model_name", sa.String(length=160), nullable=False),
        sa.Column("base_model", sa.String(length=120), nullable=False),
        sa.Column("model_version", sa.String(length=40), nullable=False),
        sa.Column("training_method", sa.String(length=40), nullable=False),
        sa.Column("is_pretrained_baseline", sa.Boolean(), nullable=False),
        sa.Column("dataset_id", sa.String(length=36), nullable=True),
        sa.Column("dataset_version", sa.String(length=40), nullable=True),
        sa.Column("artifact_id", sa.String(length=36), nullable=True),
        sa.Column("evaluation_metrics", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("deployment_status", sa.String(length=30), nullable=False),
        sa.Column("ollama_model_tag", sa.String(length=160), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("promoted_by", sa.String(length=120), nullable=True),
        sa.Column("promoted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("training_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('PRETRAINED', 'REGISTERED', 'EVALUATED', 'DEPLOYED', 'ARCHIVED')",
            name=op.f("ck_model_registry_entries_ck_model_registry_status_valid"),
        ),
        sa.CheckConstraint(
            "deployment_status IN ('ACTIVE', 'STANDBY', 'ROLLED_BACK', 'NOT_DEPLOYED')",
            name=op.f("ck_model_registry_entries_ck_model_registry_deploy_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["artifact_id"],
            ["model_artifacts.artifact_id"],
            name=op.f("fk_model_registry_entries_artifact_id_model_artifacts"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["training_datasets.dataset_id"],
            name=op.f("fk_model_registry_entries_dataset_id_training_datasets"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("model_id", name=op.f("pk_model_registry_entries")),
    )
    op.create_index(
        op.f("ix_model_registry_created_at"), "model_registry_entries", ["created_at"], unique=False
    )

    op.create_table(
        "model_evaluations",
        sa.Column("evaluation_id", sa.String(length=36), nullable=False),
        sa.Column("baseline_model_id", sa.String(length=36), nullable=False),
        sa.Column("candidate_model_id", sa.String(length=36), nullable=True),
        sa.Column("dataset_id", sa.String(length=36), nullable=True),
        sa.Column("execution_mode", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("metrics_baseline", sa.JSON(), nullable=False),
        sa.Column("metrics_candidate", sa.JSON(), nullable=False),
        sa.Column("metric_deltas", sa.JSON(), nullable=False),
        sa.Column("confusion_matrix", sa.JSON(), nullable=False),
        sa.Column("per_category", sa.JSON(), nullable=False),
        sa.Column("failed_examples", sa.JSON(), nullable=False),
        sa.Column("latency_ms_baseline", sa.Float(), nullable=True),
        sa.Column("latency_ms_candidate", sa.Float(), nullable=True),
        sa.Column("token_usage", sa.JSON(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('COMPLETED', 'FAILED', 'NOT_RUN')",
            name=op.f("ck_model_evaluations_ck_model_evaluations_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["baseline_model_id"],
            ["model_registry_entries.model_id"],
            name=op.f("fk_model_evaluations_baseline_model_id_model_registry_entries"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_model_id"],
            ["model_registry_entries.model_id"],
            name=op.f("fk_model_evaluations_candidate_model_id_model_registry_entries"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["training_datasets.dataset_id"],
            name=op.f("fk_model_evaluations_dataset_id_training_datasets"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("evaluation_id", name=op.f("pk_model_evaluations")),
    )
    op.create_index(
        op.f("ix_model_evaluations_created_at"), "model_evaluations", ["created_at"], unique=False
    )

    op.create_table(
        "decision_traces",
        sa.Column("trace_id", sa.String(length=36), nullable=False),
        sa.Column("execution_id", sa.String(length=64), nullable=False),
        sa.Column("verification_id", sa.String(length=36), nullable=True),
        sa.Column("reasoning_id", sa.String(length=36), nullable=True),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("decision", sa.String(length=60), nullable=False),
        sa.Column("verification_status", sa.String(length=60), nullable=False),
        sa.Column("decision_summary", sa.Text(), nullable=False),
        sa.Column("model_version_used", sa.String(length=160), nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=True),
        sa.Column("human_review_required", sa.Boolean(), nullable=False),
        sa.Column("abstention_reason", sa.String(length=100), nullable=True),
        sa.Column("retrieval_weights", sa.JSON(), nullable=False),
        sa.Column("retrieval_trace", sa.JSON(), nullable=False),
        sa.Column("claims", sa.JSON(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("relationship_analysis", sa.JSON(), nullable=False),
        sa.Column("temporal_checks", sa.JSON(), nullable=False),
        sa.Column("authority_checks", sa.JSON(), nullable=False),
        sa.Column("llm_summary", sa.Text(), nullable=True),
        sa.Column("verification_checks", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["reasoning_id"],
            ["ai_reasoning_records.reasoning_id"],
            name=op.f("fk_decision_traces_reasoning_id_ai_reasoning_records"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["verification_id"],
            ["verification_records.verification_id"],
            name=op.f("fk_decision_traces_verification_id_verification_records"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("trace_id", name=op.f("pk_decision_traces")),
    )
    op.create_index(
        op.f("ix_decision_traces_created_at"), "decision_traces", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_decision_traces_reasoning_id"), "decision_traces", ["reasoning_id"], unique=False
    )
    op.create_index(
        op.f("ix_decision_traces_verification_id"),
        "decision_traces",
        ["verification_id"],
        unique=False,
    )

    op.create_table(
        "decision_trace_steps",
        sa.Column("step_id", sa.String(length=36), nullable=False),
        sa.Column("trace_id", sa.String(length=36), nullable=False),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("stage_key", sa.String(length=60), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("beginner_title", sa.String(length=160), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("service_name", sa.String(length=120), nullable=False),
        sa.Column("simple_explanation", sa.Text(), nullable=False),
        sa.Column("technical_explanation", sa.Text(), nullable=False),
        sa.Column("input_summary", sa.JSON(), nullable=False),
        sa.Column("output_summary", sa.JSON(), nullable=False),
        sa.Column("source_references", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "status IN ('PASSED', 'FAILED', 'WARNING', 'NOT_AVAILABLE')",
            name=op.f("ck_decision_trace_steps_ck_decision_trace_steps_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["trace_id"],
            ["decision_traces.trace_id"],
            name=op.f("fk_decision_trace_steps_trace_id_decision_traces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("step_id", name=op.f("pk_decision_trace_steps")),
    )
    op.create_index(
        op.f("ix_decision_trace_steps_trace_id"), "decision_trace_steps", ["trace_id"], unique=False
    )


def downgrade() -> None:
    """Drop AI Lab tables safely."""
    op.drop_index(op.f("ix_decision_trace_steps_trace_id"), table_name="decision_trace_steps")
    op.drop_table("decision_trace_steps")
    op.drop_index(op.f("ix_decision_traces_verification_id"), table_name="decision_traces")
    op.drop_index(op.f("ix_decision_traces_reasoning_id"), table_name="decision_traces")
    op.drop_index(op.f("ix_decision_traces_created_at"), table_name="decision_traces")
    op.drop_table("decision_traces")
    op.drop_index(op.f("ix_model_evaluations_created_at"), table_name="model_evaluations")
    op.drop_table("model_evaluations")
    op.drop_index(op.f("ix_model_registry_created_at"), table_name="model_registry_entries")
    op.drop_table("model_registry_entries")
    op.drop_table("model_artifacts")
    op.drop_index(op.f("ix_training_metrics_job_id"), table_name="training_metrics")
    op.drop_table("training_metrics")
    op.drop_index(op.f("ix_training_jobs_status"), table_name="training_jobs")
    op.drop_index(op.f("ix_training_jobs_created_at"), table_name="training_jobs")
    op.drop_table("training_jobs")
    op.drop_index(op.f("ix_training_datasets_created_at"), table_name="training_datasets")
    op.drop_table("training_datasets")
