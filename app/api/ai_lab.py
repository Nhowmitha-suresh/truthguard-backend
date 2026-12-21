"""AI Fine-Tuning Studio, Model Registry, Evaluation & Explainable AI Lab REST/SSE routes."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.health import get_app_settings
from app.config import Settings
from app.database.session import get_db
from app.schemas.ai_lab import (
    BenchmarkCorpusDatasetRequest,
    DatasetListResponse,
    DatasetResponse,
    DatasetValidateRequest,
    DecisionTraceResponse,
    EnvironmentDiagnosticResponse,
    ExecutionSummaryListResponse,
    ModelEvaluationListResponse,
    ModelEvaluationResponse,
    ModelEvaluationRunRequest,
    ModelRegistryEntryResponse,
    ModelRegistryListResponse,
    SyntheticDatasetCreateRequest,
    TrainingJobCreateRequest,
    TrainingJobListResponse,
    TrainingJobResponse,
)
from app.schemas.enums import UserRole
from app.security.auth import AuthenticatedUser, get_current_user, require_roles
from app.services.decision_trace import build_or_get_decision_trace, list_recent_executions
from training.benchmark_dataset_bridge import generate_benchmark_training_jsonl
from training.dataset_loader import (
    generate_synthetic_starter_jsonl,
    get_dataset_or_404,
    list_datasets,
    save_validated_dataset,
)
from training.dataset_validator import validate_and_split_jsonl
from training.evaluate import list_model_evaluations, run_heldout_evaluation
from training.hardware_check import diagnose_training_environment
from training.job_manager import (
    cancel_training_job,
    create_training_job,
    get_cloud_training_bundle,
    get_training_job,
    list_training_jobs,
)
from training.model_registry import (
    deploy_registered_model,
    get_registered_model,
    list_registered_models,
    rollback_to_baseline,
)

router = APIRouter(prefix="/api/v1/ai-lab", tags=["ai-lab"])

MAX_DATASET_BYTES = 15 * 1024 * 1024  # 15 MB safety bound


@router.get(
    "/environment",
    response_model=EnvironmentDiagnosticResponse,
    summary="Inspect host hardware, CUDA GPU, ML packages, and Ollama availability",
)
def get_environment_diagnostic_endpoint(
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> EnvironmentDiagnosticResponse:
    """Return honest, real-time environment readiness for QLoRA fine-tuning."""
    return diagnose_training_environment(settings)


@router.get(
    "/datasets",
    response_model=DatasetListResponse,
    summary="List validated fine-tuning datasets",
)
def list_datasets_endpoint(
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DatasetListResponse:
    return list_datasets(db)


@router.post(
    "/datasets",
    response_model=DatasetResponse,
    summary="Upload and validate a JSONL dataset",
)
async def upload_dataset_endpoint(
    file: UploadFile = File(...),
    name: str = Form(...),
    version: str = Form(default="v1.0"),
    description: str = Form(default=""),
    source_type: str = Form(default="UPLOADED_JSONL"),
    org_data_approved: bool = Form(default=False),
    user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> DatasetResponse:
    raw = await file.read()
    if len(raw) > MAX_DATASET_BYTES:
        from app.exceptions import ValidationError

        raise ValidationError("Dataset exceeds 15 MB upload limit.")
    content = raw.decode("utf-8", errors="replace")
    safe_source = (
        source_type
        if source_type in {"SYNTHETIC", "ORG_APPROVED", "UPLOADED_JSONL"}
        else "UPLOADED_JSONL"
    )
    return save_validated_dataset(
        db,
        settings,
        name=name.strip() or (file.filename or "Uploaded Dataset"),
        version=version.strip() or "v1.0",
        description=description.strip(),
        jsonl_content=content,
        source_type=safe_source,
        org_data_approved=org_data_approved,
        actor=user.username,
    )


@router.post(
    "/datasets/synthetic-sample",
    response_model=DatasetResponse,
    summary="Generate and persist a synthetic starter Qwen3 chat JSONL dataset",
)
def create_synthetic_dataset_endpoint(
    payload: SyntheticDatasetCreateRequest,
    user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> DatasetResponse:
    jsonl_content = generate_synthetic_starter_jsonl(
        samples_per_category=payload.samples_per_category,
        seed=payload.seed,
    )
    return save_validated_dataset(
        db,
        settings,
        name=payload.name,
        version=payload.version,
        description=(
            "Synthetic deterministic TruthGuard Qwen3 starter dataset across all 9 categories."
        ),
        jsonl_content=jsonl_content,
        source_type="SYNTHETIC",
        org_data_approved=False,
        actor=user.username,
        seed=payload.seed,
    )


@router.post(
    "/datasets/benchmark-corpus",
    response_model=DatasetResponse,
    summary="Build leakage-free Qwen3 fine-tuning dataset from non-test synthetic corpora",
)
def create_benchmark_corpus_dataset_endpoint(
    payload: BenchmarkCorpusDatasetRequest,
    user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> DatasetResponse:
    jsonl_content, meta = generate_benchmark_training_jsonl(
        profile=payload.profile,
        include_complex_travel=payload.include_complex_travel,
        max_per_category=payload.max_per_category,
    )
    return save_validated_dataset(
        db,
        settings,
        name=payload.name,
        version=payload.version,
        description=(
            f"Leakage-audited Qwen3 dataset built from {payload.profile} dev/validation "
            f"splits ({meta['excluded_heldout_test_cases']} held-out test cases excluded)."
        ),
        jsonl_content=jsonl_content,
        source_type="SYNTHETIC",
        org_data_approved=False,
        actor=user.username,
        seed=payload.seed,
    )


@router.post(
    "/datasets/validate",
    summary="Validate inline JSONL or an existing dataset ID without starting training",
)
def validate_dataset_endpoint(
    payload: DatasetValidateRequest,
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if payload.dataset_id:
        row = get_dataset_or_404(db, payload.dataset_id)
        from pathlib import Path

        content = Path(row.file_path).read_text(encoding="utf-8")
    elif payload.jsonl_content:
        content = payload.jsonl_content
    else:
        from app.exceptions import ValidationError

        raise ValidationError("Provide either dataset_id or jsonl_content.")

    res = validate_and_split_jsonl(content, org_data_approved=payload.org_data_approved)
    return {
        "validation_status": res.validation_status,
        "total_records": res.total_records,
        "valid_records": res.valid_records,
        "invalid_records": res.invalid_records,
        "duplicate_records": res.duplicate_records,
        "train_count": len(res.train_records),
        "val_count": len(res.val_records),
        "test_count": len(res.test_records),
        "category_counts": res.category_counts,
        "split_manifest": res.split_manifest,
        "validation_errors": res.validation_errors,
        "preview_samples": res.preview_samples,
    }


@router.get(
    "/training/jobs",
    response_model=TrainingJobListResponse,
    summary="List QLoRA/LoRA training jobs and dry runs",
)
def list_training_jobs_endpoint(
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> TrainingJobListResponse:
    return list_training_jobs(db, settings)


@router.post(
    "/training/jobs",
    response_model=TrainingJobResponse,
    summary="Create a QLoRA/LoRA fine-tuning job or dry-run validation",
)
def create_training_job_endpoint(
    payload: TrainingJobCreateRequest,
    user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> TrainingJobResponse:
    return create_training_job(db, settings, payload, actor=user.username)


@router.get(
    "/training/jobs/{job_id}",
    response_model=TrainingJobResponse,
    summary="Inspect single training job progress, metrics, and logs",
)
def get_training_job_endpoint(
    job_id: str,
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> TrainingJobResponse:
    return get_training_job(db, settings, job_id)


@router.post(
    "/training/jobs/{job_id}/cancel",
    response_model=TrainingJobResponse,
    summary="Cancel an active or queued training job",
)
def cancel_training_job_endpoint(
    job_id: str,
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> TrainingJobResponse:
    return cancel_training_job(db, settings, job_id)


@router.get(
    "/training/jobs/{job_id}/cloud-bundle",
    summary="Export runnable Cloud GPU QLoRA training script for this job",
)
def get_cloud_training_bundle_endpoint(
    job_id: str,
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return get_cloud_training_bundle(db, settings, job_id)


@router.get(
    "/training/jobs/{job_id}/events",
    summary="Stream live SSE training telemetry and log updates",
)
async def stream_training_events_endpoint(
    job_id: str,
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    async def event_stream():
        for _ in range(30):
            job = get_training_job(db, settings, job_id)
            yield f"data: {json.dumps(job.model_dump(mode='json'))}\n\n"
            if job.status in {"COMPLETED", "FAILED", "CANCELLED"}:
                break
            await asyncio.sleep(1.0)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.get(
    "/models",
    response_model=ModelRegistryListResponse,
    summary="List registered pre-trained and fine-tuned models",
)
def list_models_endpoint(
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> ModelRegistryListResponse:
    return list_registered_models(db, settings)


@router.get(
    "/models/{model_id}",
    response_model=ModelRegistryEntryResponse,
    summary="Get registered model entry details",
)
def get_model_endpoint(
    model_id: str,
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> ModelRegistryEntryResponse:
    return get_registered_model(db, settings, model_id)


@router.post(
    "/models/{model_id}/evaluate",
    response_model=ModelEvaluationResponse,
    summary="Evaluate a registered model on a held-out test split",
)
def evaluate_model_endpoint(
    model_id: str,
    payload: ModelEvaluationRunRequest | None = None,
    user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> ModelEvaluationResponse:
    req = payload or ModelEvaluationRunRequest(candidate_model_id=model_id)
    if req.candidate_model_id is None:
        req.candidate_model_id = model_id
    return run_heldout_evaluation(db, settings, req, actor=user.username)


@router.post(
    "/models/{model_id}/deploy",
    response_model=ModelRegistryEntryResponse,
    summary="Promote and deploy a validated model safely (ADMIN only)",
)
def deploy_model_endpoint(
    model_id: str,
    user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> ModelRegistryEntryResponse:
    return deploy_registered_model(db, settings, model_id, actor=user.username)


@router.post(
    "/models/{model_id}/rollback",
    response_model=ModelRegistryEntryResponse,
    summary=(
        "Roll back active model deployment to the original pre-trained Qwen3 baseline (ADMIN only)"
    ),
)
def rollback_model_endpoint(
    model_id: str,
    user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> ModelRegistryEntryResponse:
    return rollback_to_baseline(db, settings, model_id, actor=user.username)


@router.get(
    "/evaluations",
    response_model=ModelEvaluationListResponse,
    summary="List held-out model comparison evaluations",
)
def list_evaluations_endpoint(
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ModelEvaluationListResponse:
    return list_model_evaluations(db)


@router.post(
    "/evaluations",
    response_model=ModelEvaluationResponse,
    summary="Run a held-out baseline vs candidate evaluation comparison",
)
def run_evaluation_endpoint(
    payload: ModelEvaluationRunRequest,
    user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> ModelEvaluationResponse:
    return run_heldout_evaluation(db, settings, payload, actor=user.username)


@router.get(
    "/explanations",
    response_model=ExecutionSummaryListResponse,
    summary="List recent verification/reasoning executions available for decision explanation",
)
def list_explanations_endpoint(
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> ExecutionSummaryListResponse:
    return list_recent_executions(db, settings)


@router.get(
    "/explanations/{execution_id}",
    response_model=DecisionTraceResponse,
    summary="Retrieve full structured Explainable AI decision summary and evidence",
)
def get_explanation_endpoint(
    execution_id: str,
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> DecisionTraceResponse:
    return build_or_get_decision_trace(db, settings, execution_id)


@router.get(
    "/explanations/{execution_id}/trace",
    response_model=DecisionTraceResponse,
    summary="Retrieve the 13-stage Explainable AI decision pipeline trace",
)
def get_explanation_trace_endpoint(
    execution_id: str,
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> DecisionTraceResponse:
    return build_or_get_decision_trace(db, settings, execution_id)
