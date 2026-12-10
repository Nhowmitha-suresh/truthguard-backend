"""Model Registry persistence, evaluation-gated promotion, Ollama deployment, and rollback."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.database.models.ai_lab import ModelRegistryEntry
from app.database.models.document import utc_now
from app.exceptions import NotFoundError, ValidationError
from app.schemas.ai_lab import ModelRegistryEntryResponse, ModelRegistryListResponse
from training.export import prepare_ollama_export


def ensure_pretrained_baseline(db: Session, settings: Settings) -> ModelRegistryEntry:
    """Guarantee the original pre-trained Qwen3 8B model entry exists and is never overwritten."""
    baseline = db.scalar(
        select(ModelRegistryEntry).where(ModelRegistryEntry.is_pretrained_baseline.is_(True))
    )
    if baseline is not None:
        return baseline

    # Check if any model is currently ACTIVE
    active_other = db.scalar(
        select(ModelRegistryEntry).where(ModelRegistryEntry.deployment_status == "ACTIVE")
    )
    entry = ModelRegistryEntry(
        model_id=str(uuid4()),
        model_name="Pre-trained Qwen3 8B (Baseline)",
        base_model=settings.LLM_MODEL,
        model_version="base-pretrained",
        training_method="pre-trained",
        is_pretrained_baseline=True,
        evaluation_metrics={},
        status="PRETRAINED",
        deployment_status="STANDBY" if active_other else "ACTIVE",
        ollama_model_tag=settings.LLM_MODEL,
        notes=(
            "Original unmodified Qwen3 8B base model served via OpenAI-compatible/Ollama endpoint "
            f"({settings.LLM_BASE_URL}). Preserved permanently as rollback baseline."
        ),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def _to_entry_response(row: ModelRegistryEntry) -> ModelRegistryEntryResponse:
    return ModelRegistryEntryResponse(
        model_id=row.model_id,
        model_name=row.model_name,
        base_model=row.base_model,
        model_version=row.model_version,
        training_method=row.training_method,
        is_pretrained_baseline=row.is_pretrained_baseline,
        dataset_id=row.dataset_id,
        dataset_version=row.dataset_version,
        artifact_id=row.artifact_id,
        artifact_location=row.artifact.local_path if row.artifact else None,
        ollama_model_tag=row.ollama_model_tag,
        evaluation_metrics=dict(row.evaluation_metrics or {}),
        status=row.status,
        deployment_status=row.deployment_status,
        notes=row.notes,
        promoted_by=row.promoted_by,
        promoted_at=row.promoted_at,
        training_date=row.training_date,
        created_at=row.created_at,
    )


def list_registered_models(db: Session, settings: Settings) -> ModelRegistryListResponse:
    baseline = ensure_pretrained_baseline(db, settings)
    rows = list(
        db.scalars(
            select(ModelRegistryEntry)
            .options(selectinload(ModelRegistryEntry.artifact))
            .order_by(
                ModelRegistryEntry.is_pretrained_baseline.desc(),
                ModelRegistryEntry.created_at.desc(),
            )
        ).all()
    )
    active = next((r for r in rows if r.deployment_status == "ACTIVE"), baseline)
    return ModelRegistryListResponse(
        items=[_to_entry_response(r) for r in rows],
        active_model_id=active.model_id,
        baseline_model_id=baseline.model_id,
        total=len(rows),
    )


def get_registered_model(
    db: Session, settings: Settings, model_id: str
) -> ModelRegistryEntryResponse:
    ensure_pretrained_baseline(db, settings)
    row = db.scalar(
        select(ModelRegistryEntry)
        .options(selectinload(ModelRegistryEntry.artifact))
        .where(ModelRegistryEntry.model_id == model_id)
    )
    if row is None:
        raise NotFoundError("Registered model not found.", details={"model_id": model_id})
    return _to_entry_response(row)


def deploy_registered_model(
    db: Session,
    settings: Settings,
    model_id: str,
    *,
    actor: str,
) -> ModelRegistryEntryResponse:
    """Promote and deploy a validated model after evaluation & Ollama export checks."""
    ensure_pretrained_baseline(db, settings)
    target = db.scalar(
        select(ModelRegistryEntry)
        .options(selectinload(ModelRegistryEntry.artifact))
        .where(ModelRegistryEntry.model_id == model_id)
    )
    if target is None:
        raise NotFoundError("Model not found in registry.", details={"model_id": model_id})

    if not target.is_pretrained_baseline:
        if target.status not in {"EVALUATED", "DEPLOYED"} or not target.evaluation_metrics:
            raise ValidationError(
                "Fine-tuned models must complete evaluation before promotion/deployment.",
                details={"model_id": model_id, "status": target.status},
            )
        if target.artifact is None or not Path(target.artifact.local_path).exists():
            raise ValidationError(
                "Trained model artifact directory does not exist on disk.",
                details={"model_id": model_id},
            )
        tag = (
            target.ollama_model_tag
            or f"{target.model_name}:{target.model_version}".lower().replace(" ", "-")
        )
        modelfile_path, exported_ok, detail = prepare_ollama_export(
            settings,
            artifact_dir=Path(target.artifact.local_path),
            ollama_tag=tag,
            base_model=target.base_model,
        )
        target.artifact.modelfile_path = str(modelfile_path)
        target.artifact.ollama_model_tag = tag
        if not exported_ok:
            db.commit()
            raise ValidationError(
                f"Cannot deploy fine-tuned adapter directly to Ollama: {detail}",
                details={"model_id": model_id, "modelfile_path": str(modelfile_path)},
            )
        target.ollama_model_tag = tag

    all_models = list(db.scalars(select(ModelRegistryEntry)).all())
    for m in all_models:
        if m.model_id != target.model_id and m.deployment_status == "ACTIVE":
            m.deployment_status = "STANDBY"

    target.deployment_status = "ACTIVE"
    if not target.is_pretrained_baseline:
        target.status = "DEPLOYED"
    target.promoted_by = actor
    target.promoted_at = utc_now()
    db.commit()
    db.refresh(target)
    return _to_entry_response(target)


def rollback_to_baseline(
    db: Session,
    settings: Settings,
    model_id: str,
    *,
    actor: str,
) -> ModelRegistryEntryResponse:
    """Safely roll back deployment from a fine-tuned model to original pre-trained Qwen3."""
    baseline = ensure_pretrained_baseline(db, settings)
    row = db.get(ModelRegistryEntry, model_id)
    if row is None:
        raise NotFoundError("Model not found in registry.", details={"model_id": model_id})

    if not row.is_pretrained_baseline:
        row.deployment_status = "ROLLED_BACK"

    all_models = list(db.scalars(select(ModelRegistryEntry)).all())
    for m in all_models:
        if m.model_id != baseline.model_id and m.deployment_status == "ACTIVE":
            m.deployment_status = "STANDBY"

    baseline.deployment_status = "ACTIVE"
    baseline.promoted_by = actor
    baseline.promoted_at = utc_now()
    db.commit()
    db.refresh(baseline)
    return _to_entry_response(baseline)


def get_active_model_label(db: Session, settings: Settings) -> str:
    """Return active model name/version string recorded on verification & reasoning traces."""
    baseline = ensure_pretrained_baseline(db, settings)
    active = db.scalar(
        select(ModelRegistryEntry).where(ModelRegistryEntry.deployment_status == "ACTIVE")
    )
    chosen = active or baseline
    mode_suffix = "live" if settings.execution_mode.value == "live" else "deterministic"
    return f"{chosen.model_name} ({chosen.model_version} · {mode_suffix})"
