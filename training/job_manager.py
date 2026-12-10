"""Isolated training job lifecycle management, dry-run validation, and telemetry."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.database.models.ai_lab import (
    ModelArtifact,
    ModelRegistryEntry,
    TrainingJob,
    TrainingMetric,
)
from app.database.models.document import utc_now
from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.schemas.ai_lab import (
    TrainingJobCreateRequest,
    TrainingJobListResponse,
    TrainingJobResponse,
    TrainingMetricPoint,
)
from training.config import validate_hyperparameters_for_hardware
from training.dataset_loader import get_dataset_or_404
from training.hardware_check import diagnose_training_environment, hardware_snapshot_dict
from training.train import render_cloud_qlora_script

_ACTIVE_PROCESSES: dict[str, subprocess.Popen[str]] = {}


def _job_dir(settings: Settings, job_id: str) -> Path:
    path = Path(settings.AI_LAB_DIR) / "jobs" / job_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def _sync_worker_progress(db: Session, settings: Settings, job: TrainingJob) -> None:
    """Pull latest progress/logs/completion from worker status & metrics JSON files safely."""
    if job.dry_run or job.status not in {"QUEUED", "VALIDATING", "RUNNING"}:
        return

    jdir = _job_dir(settings, job.job_id)
    status_path = jdir / "status.json"
    metrics_path = jdir / "metrics.jsonl"
    logs_path = jdir / "logs.jsonl"

    if logs_path.exists():
        lines = [
            line for line in logs_path.read_text(encoding="utf-8").splitlines() if line.strip()
        ]
        job.logs = [json.loads(line) for line in lines[-100:]]

    if metrics_path.exists():
        existing_steps = {m.step for m in job.metrics}
        for line in metrics_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            pt = json.loads(line)
            step = int(pt.get("step", 0))
            if step not in existing_steps:
                existing_steps.add(step)
                db.add(
                    TrainingMetric(
                        metric_id=str(uuid4()),
                        job_id=job.job_id,
                        epoch=int(pt.get("epoch", 0)),
                        step=step,
                        training_loss=pt.get("training_loss"),
                        validation_loss=pt.get("validation_loss"),
                        learning_rate=pt.get("learning_rate"),
                        gpu_memory_mb=pt.get("gpu_memory_mb"),
                    )
                )

    if status_path.exists():
        st = json.loads(status_path.read_text(encoding="utf-8"))
        worker_status = str(st.get("status", job.status))
        job.current_epoch = int(st.get("epoch", job.current_epoch))
        job.current_step = int(st.get("step", job.current_step))
        job.total_steps = int(st.get("total_steps", job.total_steps))
        job.training_loss = st.get("training_loss", job.training_loss)
        job.validation_loss = st.get("validation_loss", job.validation_loss)
        job.learning_rate = st.get("learning_rate", job.learning_rate)
        job.gpu_memory_mb = st.get("gpu_memory_mb", job.gpu_memory_mb)
        job.elapsed_seconds = float(st.get("elapsed_seconds", job.elapsed_seconds))
        job.eta_seconds = st.get("eta_seconds", job.eta_seconds)
        if st.get("error_message"):
            job.error_message = str(st["error_message"])
        if worker_status in {"COMPLETED", "FAILED", "CANCELLED", "RUNNING"}:
            job.status = worker_status
            if worker_status in {"COMPLETED", "FAILED", "CANCELLED"} and job.completed_at is None:
                job.completed_at = utc_now()

    proc = _ACTIVE_PROCESSES.get(job.job_id)
    if proc is not None and proc.poll() is not None:
        _ACTIVE_PROCESSES.pop(job.job_id, None)
        if job.status in {"QUEUED", "RUNNING"}:
            if proc.returncode == 0:
                artifact_dir = Path(job.artifact_dir or (jdir / "artifacts"))
                if any(artifact_dir.glob("*")):
                    job.status = "COMPLETED"
                    _register_trained_artifact(db, job, artifact_dir)
                else:
                    job.status = "FAILED"
                    job.error_message = "Worker exited cleanly without saving adapter artifacts."
            else:
                job.status = "FAILED"
                job.error_message = (
                    job.error_message or f"Worker exited with status {proc.returncode}"
                )
            job.completed_at = utc_now()

    db.commit()
    db.refresh(job)


def _register_trained_artifact(db: Session, job: TrainingJob, artifact_dir: Path) -> None:
    files = [p for p in artifact_dir.rglob("*") if p.is_file()]
    size_bytes = sum(p.stat().st_size for p in files)
    hasher = hashlib.sha256()
    for p in sorted(files):
        hasher.update(p.name.encode("utf-8"))
        hasher.update(str(p.stat().st_size).encode("utf-8"))
    art_id = str(uuid4())
    artifact = ModelArtifact(
        artifact_id=art_id,
        job_id=job.job_id,
        artifact_type="LORA_ADAPTER",
        local_path=str(artifact_dir),
        checksum_sha256=hasher.hexdigest(),
        size_bytes=size_bytes,
    )
    db.add(artifact)
    db.add(
        ModelRegistryEntry(
            model_id=str(uuid4()),
            model_name=job.output_model_name,
            base_model=job.base_model,
            model_version=f"v1-{job.job_id[:6]}",
            training_method=job.training_method,
            is_pretrained_baseline=False,
            dataset_id=job.dataset_id,
            artifact_id=art_id,
            status="REGISTERED",
            deployment_status="NOT_DEPLOYED",
            notes=f"Trained via job {job.job_id}",
            training_date=utc_now(),
        )
    )


def _to_job_response(row: TrainingJob) -> TrainingJobResponse:
    return TrainingJobResponse(
        job_id=row.job_id,
        dataset_id=row.dataset_id,
        base_model=row.base_model,
        output_model_name=row.output_model_name,
        training_method=row.training_method,
        status=row.status,
        dry_run=row.dry_run,
        hyperparameters=dict(row.hyperparameters or {}),
        hardware_snapshot=dict(row.hardware_snapshot or {}),
        current_epoch=row.current_epoch,
        total_epochs=row.total_epochs,
        current_step=row.current_step,
        total_steps=row.total_steps,
        training_loss=row.training_loss,
        validation_loss=row.validation_loss,
        learning_rate=row.learning_rate,
        gpu_memory_mb=row.gpu_memory_mb,
        elapsed_seconds=row.elapsed_seconds,
        eta_seconds=row.eta_seconds,
        logs=list(row.logs or []),
        checkpoint_dir=row.checkpoint_dir,
        artifact_dir=row.artifact_dir,
        error_message=row.error_message,
        created_by=row.created_by,
        started_at=row.started_at,
        completed_at=row.completed_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
        metrics=[
            TrainingMetricPoint(
                epoch=m.epoch,
                step=m.step,
                training_loss=m.training_loss,
                validation_loss=m.validation_loss,
                learning_rate=m.learning_rate,
                gpu_memory_mb=m.gpu_memory_mb,
                recorded_at=m.recorded_at,
            )
            for m in (row.metrics or [])
        ],
    )


def create_training_job(
    db: Session,
    settings: Settings,
    request: TrainingJobCreateRequest,
    *,
    actor: str,
) -> TrainingJobResponse:
    """Validate dataset, config, and hardware, then execute dry-run or spawn isolated trainer."""
    dataset = get_dataset_or_404(db, request.dataset_id)
    if dataset.validation_status == "INVALID" or dataset.train_count < 1:
        raise ValidationError(
            "Dataset failed validation or has zero training samples.",
            details={
                "dataset_id": dataset.dataset_id,
                "validation_status": dataset.validation_status,
            },
        )
    if dataset.source_type == "ORG_APPROVED" and not dataset.org_data_approved:
        raise ValidationError(
            "Organisational dataset requires explicit approval before training.",
            details={"dataset_id": dataset.dataset_id},
        )

    env = diagnose_training_environment(settings)
    hw_issues = validate_hyperparameters_for_hardware(
        request.hyperparameters, env, request.training_method
    )

    job_id = str(uuid4())
    jdir = _job_dir(settings, job_id)
    artifact_dir = jdir / "artifacts"
    checkpoint_dir = jdir / "checkpoints"
    cloud_script_path = jdir / "train_truthguard_qlora.py"
    cloud_script_path.write_text(
        render_cloud_qlora_script(
            base_model=request.base_model,
            output_model_name=request.output_model_name,
            training_method=request.training_method,
            hyperparameters=request.hyperparameters.model_dump(mode="json"),
        ),
        encoding="utf-8",
    )

    if request.dry_run:
        logs = [
            {
                "ts": utc_now().isoformat(),
                "level": "INFO",
                "message": (
                    f"Dry-run validated '{dataset.name}' ({dataset.train_count} train / "
                    f"{dataset.val_count} val / {dataset.test_count} test) and Qwen3 template."
                ),
            },
            {
                "ts": utc_now().isoformat(),
                "level": "WARNING" if hw_issues else "INFO",
                "message": (
                    "Hardware diagnostics notes: " + " | ".join(hw_issues)
                    if hw_issues
                    else "Hardware diagnostics passed cleanly for QLoRA."
                ),
            },
            {
                "ts": utc_now().isoformat(),
                "level": "INFO",
                "message": (
                    f"Cloud training script generated at {cloud_script_path.name}. "
                    "No weights were trained during dry-run."
                ),
            },
        ]
        job = TrainingJob(
            job_id=job_id,
            dataset_id=dataset.dataset_id,
            base_model=request.base_model,
            output_model_name=request.output_model_name,
            training_method=request.training_method,
            status="COMPLETED",
            dry_run=True,
            hyperparameters=request.hyperparameters.model_dump(mode="json"),
            hardware_snapshot=hardware_snapshot_dict(env),
            total_epochs=request.hyperparameters.num_epochs,
            total_steps=max(1, dataset.train_count // max(1, request.hyperparameters.batch_size)),
            logs=logs,
            checkpoint_dir=str(checkpoint_dir),
            artifact_dir=str(artifact_dir),
            created_by=actor,
            started_at=utc_now(),
            completed_at=utc_now(),
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        return _to_dataset_free_job_refresh(db, job)

    # Non-dry-run live training MUST fail closed if CUDA/libs are missing (never pretend success).
    if hw_issues or env.readiness_status == "NOT_READY":
        err_msg = (
            "Cannot start local GPU QLoRA training because required hardware/packages are missing: "
            + " ".join(hw_issues)
            + " Download the Cloud QLoRA Training Bundle to run on an external GPU."
        )
        failed_job = TrainingJob(
            job_id=job_id,
            dataset_id=dataset.dataset_id,
            base_model=request.base_model,
            output_model_name=request.output_model_name,
            training_method=request.training_method,
            status="FAILED",
            dry_run=False,
            hyperparameters=request.hyperparameters.model_dump(mode="json"),
            hardware_snapshot=hardware_snapshot_dict(env),
            total_epochs=request.hyperparameters.num_epochs,
            logs=[{"ts": utc_now().isoformat(), "level": "ERROR", "message": err_msg}],
            checkpoint_dir=str(checkpoint_dir),
            artifact_dir=str(artifact_dir),
            error_message=err_msg,
            created_by=actor,
            started_at=utc_now(),
            completed_at=utc_now(),
        )
        db.add(failed_job)
        db.commit()
        db.refresh(failed_job)
        return _to_job_response(failed_job)

    ds_dir = Path(dataset.file_path).parent
    config_path = jdir / "worker_config.json"
    config_payload: dict[str, Any] = {
        "job_id": job_id,
        "hf_base_model": "Qwen/Qwen3-8B"
        if "qwen3" in request.base_model.lower()
        else request.base_model,
        "training_method": request.training_method,
        "train_path": str(ds_dir / "train.jsonl"),
        "val_path": str(ds_dir / "val.jsonl"),
        "artifact_dir": str(artifact_dir),
        "status_path": str(jdir / "status.json"),
        "metrics_path": str(jdir / "metrics.jsonl"),
        "logs_path": str(jdir / "logs.jsonl"),
        "cancel_flag": str(jdir / "cancel.flag"),
        "hyperparameters": request.hyperparameters.model_dump(mode="json"),
    }
    config_path.write_text(json.dumps(config_payload, indent=2), encoding="utf-8")

    job = TrainingJob(
        job_id=job_id,
        dataset_id=dataset.dataset_id,
        base_model=request.base_model,
        output_model_name=request.output_model_name,
        training_method=request.training_method,
        status="RUNNING",
        dry_run=False,
        hyperparameters=request.hyperparameters.model_dump(mode="json"),
        hardware_snapshot=hardware_snapshot_dict(env),
        total_epochs=request.hyperparameters.num_epochs,
        logs=[
            {
                "ts": utc_now().isoformat(),
                "level": "INFO",
                "message": "Spawned isolated QLoRA training worker subprocess.",
            }
        ],
        checkpoint_dir=str(checkpoint_dir),
        artifact_dir=str(artifact_dir),
        created_by=actor,
        started_at=utc_now(),
    )
    db.add(job)
    db.commit()

    proc = subprocess.Popen(
        [sys.executable, "-m", "training.train", "--config", str(config_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    _ACTIVE_PROCESSES[job_id] = proc
    db.refresh(job)
    return _to_job_response(job)


def _to_dataset_free_job_refresh(db: Session, job: TrainingJob) -> TrainingJobResponse:
    loaded = db.scalar(
        select(TrainingJob)
        .options(selectinload(TrainingJob.metrics))
        .where(TrainingJob.job_id == job.job_id)
    )
    return _to_job_response(loaded or job)


def list_training_jobs(db: Session, settings: Settings) -> TrainingJobListResponse:
    rows = list(
        db.scalars(
            select(TrainingJob)
            .options(selectinload(TrainingJob.metrics))
            .order_by(TrainingJob.created_at.desc())
        ).all()
    )
    for row in rows:
        _sync_worker_progress(db, settings, row)
    return TrainingJobListResponse(items=[_to_job_response(r) for r in rows], total=len(rows))


def get_training_job(db: Session, settings: Settings, job_id: str) -> TrainingJobResponse:
    row = db.scalar(
        select(TrainingJob)
        .options(selectinload(TrainingJob.metrics))
        .where(TrainingJob.job_id == job_id)
    )
    if row is None:
        raise NotFoundError("Training job not found.", details={"job_id": job_id})
    _sync_worker_progress(db, settings, row)
    return _to_job_response(row)


def cancel_training_job(db: Session, settings: Settings, job_id: str) -> TrainingJobResponse:
    row = db.scalar(
        select(TrainingJob)
        .options(selectinload(TrainingJob.metrics))
        .where(TrainingJob.job_id == job_id)
    )
    if row is None:
        raise NotFoundError("Training job not found.", details={"job_id": job_id})
    if row.status in {"COMPLETED", "FAILED", "CANCELLED"}:
        raise ConflictError(f"Training job is already {row.status} and cannot be cancelled.")

    jdir = _job_dir(settings, job_id)
    (jdir / "cancel.flag").write_text("cancel", encoding="utf-8")
    row.status = "CANCELLED"
    row.completed_at = utc_now()
    row.logs = [
        *list(row.logs or []),
        {"ts": utc_now().isoformat(), "level": "WARNING", "message": "Job cancelled by operator."},
    ]
    proc = _ACTIVE_PROCESSES.pop(job_id, None)
    if proc is not None and proc.poll() is None:
        proc.terminate()
    db.commit()
    db.refresh(row)
    return _to_job_response(row)


def get_cloud_training_bundle(db: Session, settings: Settings, job_id: str) -> dict[str, Any]:
    job = get_training_job(db, settings, job_id)
    script = render_cloud_qlora_script(
        base_model=job.base_model,
        output_model_name=job.output_model_name,
        training_method=job.training_method,
        hyperparameters=job.hyperparameters,
    )
    return {
        "job_id": job.job_id,
        "filename": f"train_truthguard_{job.job_id[:8]}.py",
        "requirements": [
            "torch",
            "transformers",
            "peft",
            "trl",
            "bitsandbytes",
            "datasets",
            "accelerate",
        ],
        "script_content": script,
        "hyperparameters": job.hyperparameters,
    }
