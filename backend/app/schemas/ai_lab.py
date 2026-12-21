"""Pydantic v2 schemas for the TruthGuard AI Training, Model Registry, and Explainability Lab."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

TRAINING_CATEGORIES: tuple[str, ...] = (
    "CLAIM_EXTRACTION",
    "CLAIM_NORMALISATION",
    "AMENDMENT_DETECTION",
    "CONFLICT_CLASSIFICATION",
    "TEMPORAL_REASONING",
    "AUTHORITY_INTERPRETATION",
    "EVIDENCE_GROUNDED_ANSWERING",
    "ABSTENTION",
    "STRUCTURED_OUTPUT_GENERATION",
)


class EnvironmentDiagnosticResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    readiness_status: Literal["READY", "WARNING", "NOT_READY"]
    summary: str
    python_version: str
    os_platform: str
    cpu_count: int
    system_ram_gb: float | None = None
    cuda_available: bool
    gpu_name: str | None = None
    gpu_memory_gb: float | None = None
    torch_version: str | None = None
    transformers_version: str | None = None
    peft_available: bool
    trl_available: bool
    bitsandbytes_available: bool
    unsloth_available: bool
    datasets_available: bool
    accelerate_available: bool
    ollama_cli_available: bool
    ollama_reachable: bool
    ollama_models: list[str] = Field(default_factory=list)
    configured_base_url: str
    configured_base_model: str
    configured_execution_mode: str
    missing_requirements: list[str] = Field(default_factory=list)
    install_guidance: list[str] = Field(default_factory=list)
    cloud_workflow_recommended: bool = False


class DatasetRecordPreview(BaseModel):
    line_number: int
    category: str | None = None
    group_key: str | None = None
    split: str | None = None
    user_preview: str
    assistant_preview: str
    valid: bool
    errors: list[str] = Field(default_factory=list)


class DatasetResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    name: str
    version: str
    description: str
    source_type: str
    org_data_approved: bool
    approved_by: str | None = None
    validation_status: str
    total_records: int
    valid_records: int
    invalid_records: int
    duplicate_records: int
    train_count: int
    val_count: int
    test_count: int
    category_counts: dict[str, int] = Field(default_factory=dict)
    split_manifest: dict[str, Any] = Field(default_factory=dict)
    validation_errors: list[dict[str, Any]] = Field(default_factory=list)
    preview_samples: list[dict[str, Any]] = Field(default_factory=list)
    created_by: str
    created_at: datetime


class DatasetListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[DatasetResponse]
    total: int


class DatasetValidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str | None = None
    jsonl_content: str | None = None
    name: str = Field(default="Inline Validation", max_length=160)
    org_data_approved: bool = False


class SyntheticDatasetCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="TruthGuard Synthetic Starter Corpus", max_length=160)
    version: str = Field(default="v1.0", max_length=40)
    samples_per_category: int = Field(default=3, ge=2, le=25)
    seed: int = Field(default=42, ge=0, le=999999)


class BenchmarkCorpusDatasetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile: Literal["smoke", "standard"] = "standard"
    name: str = Field(default="TruthGuard Curated Benchmark Corpus", max_length=160)
    version: str = Field(default="v1.0", max_length=40)
    max_per_category: int = Field(default=40, ge=2, le=100)
    include_complex_travel: bool = True
    seed: int = Field(default=42, ge=0, le=999999)


class TrainingHyperparameters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    learning_rate: float = Field(default=2e-4, gt=0.0, le=0.1)
    num_epochs: int = Field(default=3, ge=1, le=20)
    batch_size: int = Field(default=2, ge=1, le=64)
    gradient_accumulation_steps: int = Field(default=8, ge=1, le=128)
    max_seq_length: int = Field(default=2048, ge=256, le=32768)
    warmup_ratio: float = Field(default=0.05, ge=0.0, le=0.5)
    lora_rank: int = Field(default=16, ge=4, le=256)
    lora_alpha: int = Field(default=32, ge=4, le=512)
    lora_dropout: float = Field(default=0.05, ge=0.0, le=0.5)
    weight_decay: float = Field(default=0.01, ge=0.0, le=0.5)
    eval_steps: int = Field(default=25, ge=1, le=5000)
    save_steps: int = Field(default=50, ge=1, le=5000)
    seed: int = Field(default=42, ge=0, le=999999)


class TrainingJobCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    base_model: str = Field(default="qwen3:8b", min_length=2, max_length=120)
    output_model_name: str = Field(default="truthguard-qwen3-legal", min_length=2, max_length=160)
    training_method: Literal["QLoRA", "LoRA"] = "QLoRA"
    dry_run: bool = False
    hyperparameters: TrainingHyperparameters = Field(default_factory=TrainingHyperparameters)


class TrainingMetricPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    epoch: int
    step: int
    training_loss: float | None = None
    validation_loss: float | None = None
    learning_rate: float | None = None
    gpu_memory_mb: float | None = None
    recorded_at: datetime


class TrainingJobResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    dataset_id: str
    base_model: str
    output_model_name: str
    training_method: str
    status: str
    dry_run: bool
    hyperparameters: dict[str, Any] = Field(default_factory=dict)
    hardware_snapshot: dict[str, Any] = Field(default_factory=dict)
    current_epoch: int
    total_epochs: int
    current_step: int
    total_steps: int
    training_loss: float | None = None
    validation_loss: float | None = None
    learning_rate: float | None = None
    gpu_memory_mb: float | None = None
    elapsed_seconds: float
    eta_seconds: float | None = None
    logs: list[dict[str, Any]] = Field(default_factory=list)
    checkpoint_dir: str | None = None
    artifact_dir: str | None = None
    error_message: str | None = None
    created_by: str
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    metrics: list[TrainingMetricPoint] = Field(default_factory=list)


class TrainingJobListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[TrainingJobResponse]
    total: int


class ModelRegistryEntryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: str
    model_name: str
    base_model: str
    model_version: str
    training_method: str
    is_pretrained_baseline: bool
    dataset_id: str | None = None
    dataset_version: str | None = None
    artifact_id: str | None = None
    artifact_location: str | None = None
    ollama_model_tag: str | None = None
    evaluation_metrics: dict[str, Any] = Field(default_factory=dict)
    status: str
    deployment_status: str
    notes: str
    promoted_by: str | None = None
    promoted_at: datetime | None = None
    training_date: datetime | None = None
    created_at: datetime


class ModelRegistryListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ModelRegistryEntryResponse]
    active_model_id: str | None = None
    baseline_model_id: str | None = None
    total: int


class ModelEvaluationRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    baseline_model_id: str | None = None
    candidate_model_id: str | None = None
    dataset_id: str | None = None
    notes: str = Field(default="", max_length=500)


class ModelEvaluationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evaluation_id: str
    baseline_model_id: str
    candidate_model_id: str | None = None
    dataset_id: str | None = None
    execution_mode: str
    status: str
    sample_count: int
    metrics_baseline: dict[str, Any] = Field(default_factory=dict)
    metrics_candidate: dict[str, Any] = Field(default_factory=dict)
    metric_deltas: dict[str, Any] = Field(default_factory=dict)
    confusion_matrix: dict[str, Any] = Field(default_factory=dict)
    per_category: list[dict[str, Any]] = Field(default_factory=list)
    failed_examples: list[dict[str, Any]] = Field(default_factory=list)
    latency_ms_baseline: float | None = None
    latency_ms_candidate: float | None = None
    token_usage: dict[str, Any] = Field(default_factory=dict)
    notes: str
    created_by: str
    created_at: datetime


class ModelEvaluationListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ModelEvaluationResponse]
    total: int


class DecisionTraceStepResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_id: str
    step_order: int
    stage_key: str
    title: str
    beginner_title: str
    status: Literal["PASSED", "FAILED", "WARNING", "NOT_AVAILABLE"]
    service_name: str
    simple_explanation: str
    technical_explanation: str
    input_summary: dict[str, Any] = Field(default_factory=dict)
    output_summary: dict[str, Any] = Field(default_factory=dict)
    source_references: list[str] = Field(default_factory=list)


class DecisionTraceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace_id: str
    execution_id: str
    verification_id: str | None = None
    reasoning_id: str | None = None
    query: str
    decision: str
    verification_status: str
    decision_summary: str
    model_version_used: str
    confidence_score: float | None = None
    human_review_required: bool
    abstention_reason: str | None = None
    retrieval_weights: dict[str, float] = Field(default_factory=dict)
    retrieval_trace: list[dict[str, Any]] = Field(default_factory=list)
    claims: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    relationship_analysis: list[dict[str, Any]] = Field(default_factory=list)
    temporal_checks: list[dict[str, Any]] = Field(default_factory=list)
    authority_checks: list[dict[str, Any]] = Field(default_factory=list)
    llm_summary: str | None = None
    verification_checks: list[dict[str, Any]] = Field(default_factory=list)
    steps: list[DecisionTraceStepResponse] = Field(default_factory=list)
    created_at: datetime


class ExecutionSummaryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    execution_id: str
    verification_id: str | None = None
    reasoning_id: str | None = None
    query: str
    decision: str
    verification_status: str
    human_review_required: bool
    model_version_used: str
    created_at: datetime


class ExecutionSummaryListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ExecutionSummaryItem]
    total: int
