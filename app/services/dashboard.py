"""Database-backed dashboard metrics and readiness diagnostics services."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models.claim import ExtractedClaim
from app.database.models.document import Document
from app.database.models.evidence import EvidenceRecord
from app.database.models.reasoning import AIReasoningRecord
from app.database.models.relationship import AmendmentRecord
from app.database.models.review import HumanReviewCase
from app.database.models.verification import VerificationRecord
from app.database.models.workflow import WorkflowRun
from app.schemas.enums import ReviewStatus, WorkflowStatus
from app.schemas.platform import (
    DashboardSummaryResponse,
    DecisionCountItem,
    PublicRuntimeSettingsResponse,
    ReadinessCheckItem,
    ReadinessResponse,
    RecentVerificationSummary,
    RecentWorkflowSummary,
)


def get_dashboard_summary(db: Session, settings: Settings) -> DashboardSummaryResponse:
    """Compute live SQL aggregate metrics across documents, verification, reviews, and workflows."""
    total_documents = db.scalar(select(func.count()).select_from(Document)) or 0
    archived_documents = (
        db.scalar(select(func.count()).select_from(Document).where(Document.is_archived.is_(True)))
        or 0
    )
    injection_flagged_docs = (
        db.scalar(
            select(func.count()).select_from(Document).where(Document.injection_flagged.is_(True))
        )
        or 0
    )
    total_evidence = db.scalar(select(func.count()).select_from(EvidenceRecord)) or 0
    total_claims = db.scalar(select(func.count()).select_from(ExtractedClaim)) or 0
    total_amendments = db.scalar(select(func.count()).select_from(AmendmentRecord)) or 0
    all_amendments = list(db.scalars(select(AmendmentRecord)).all())
    flagged_amendments = sum(1 for a in all_amendments if bool(a.flags))
    total_verifications = db.scalar(select(func.count()).select_from(VerificationRecord)) or 0
    total_reasoning_runs = db.scalar(select(func.count()).select_from(AIReasoningRecord)) or 0

    pending_reviews = (
        db.scalar(
            select(func.count())
            .select_from(HumanReviewCase)
            .where(HumanReviewCase.status == ReviewStatus.PENDING.value)
        )
        or 0
    )
    completed_reviews = (
        db.scalar(
            select(func.count())
            .select_from(HumanReviewCase)
            .where(HumanReviewCase.status == ReviewStatus.COMPLETED.value)
        )
        or 0
    )

    active_states = (
        WorkflowStatus.QUEUED.value,
        WorkflowStatus.RUNNING.value,
        WorkflowStatus.RETRYING.value,
    )
    active_workflows = (
        db.scalar(
            select(func.count())
            .select_from(WorkflowRun)
            .where(WorkflowRun.status.in_(active_states))
        )
        or 0
    )
    failed_workflows = (
        db.scalar(
            select(func.count())
            .select_from(WorkflowRun)
            .where(
                WorkflowRun.status.in_(
                    (WorkflowStatus.FAILED.value, WorkflowStatus.TIMED_OUT.value)
                )
            )
        )
        or 0
    )

    ver_grouped = db.execute(
        select(VerificationRecord.decision, func.count()).group_by(VerificationRecord.decision)
    ).all()
    verification_breakdown = [
        DecisionCountItem(label=str(row[0]), count=int(row[1])) for row in ver_grouped
    ]

    doc_grouped = db.execute(
        select(Document.document_type, func.count())
        .where(Document.is_archived.is_(False))
        .group_by(Document.document_type)
    ).all()
    document_type_breakdown = [
        DecisionCountItem(label=str(row[0]), count=int(row[1])) for row in doc_grouped
    ]

    wf_grouped = db.execute(
        select(WorkflowRun.status, func.count()).group_by(WorkflowRun.status)
    ).all()
    workflow_status_breakdown = [
        DecisionCountItem(label=str(row[0]), count=int(row[1])) for row in wf_grouped
    ]

    recent_ver_rows = list(
        db.scalars(
            select(VerificationRecord).order_by(VerificationRecord.created_at.desc()).limit(6)
        ).all()
    )
    recent_wf_rows = list(
        db.scalars(select(WorkflowRun).order_by(WorkflowRun.created_at.desc()).limit(6)).all()
    )

    mode = settings.execution_mode
    return DashboardSummaryResponse(
        execution_mode=mode,
        execution_mode_label=mode.display_label,
        total_documents=total_documents,
        archived_documents=archived_documents,
        injection_flagged_documents=injection_flagged_docs,
        total_evidence=total_evidence,
        total_claims=total_claims,
        total_amendments=total_amendments,
        flagged_amendments=flagged_amendments,
        total_verifications=total_verifications,
        total_reasoning_runs=total_reasoning_runs,
        pending_reviews=pending_reviews,
        completed_reviews=completed_reviews,
        active_workflows=active_workflows,
        failed_workflows=failed_workflows,
        verification_breakdown=verification_breakdown,
        document_type_breakdown=document_type_breakdown,
        workflow_status_breakdown=workflow_status_breakdown,
        recent_verifications=[
            RecentVerificationSummary(
                verification_id=r.verification_id,
                query=r.query,
                decision=r.decision,
                primary_abstention_reason=r.primary_abstention_reason,
                review_required=r.review_required,
                injection_flagged=r.injection_flagged,
                created_at=r.created_at,
            )
            for r in recent_ver_rows
        ],
        recent_workflows=[
            RecentWorkflowSummary(
                workflow_id=w.workflow_id,
                workflow_type=w.workflow_type,
                status=w.status,
                progress_pct=w.progress_pct,
                document_id=w.document_id,
                current_stage=w.current_stage,
                created_at=w.created_at,
            )
            for w in recent_wf_rows
        ],
    )


def get_readiness_status(db: Session, settings: Settings) -> ReadinessResponse:
    """Validate SQL connectivity and storage directory availability."""
    checks: list[ReadinessCheckItem] = []

    try:
        db.execute(text("SELECT 1"))
        checks.append(ReadinessCheckItem(name="database", healthy=True, detail="SQLite/SQL ready"))
    except Exception as exc:
        checks.append(ReadinessCheckItem(name="database", healthy=False, detail=type(exc).__name__))

    try:
        settings.ensure_directories()
        uploads_ok = settings.UPLOAD_DIR.exists() and settings.PROCESSED_DIR.exists()
        checks.append(
            ReadinessCheckItem(
                name="storage",
                healthy=uploads_ok,
                detail=f"{settings.STORAGE_BACKEND} storage ready",
            )
        )
    except Exception as exc:
        checks.append(ReadinessCheckItem(name="storage", healthy=False, detail=type(exc).__name__))

    overall_ready = all(item.healthy for item in checks)
    return ReadinessResponse(
        ready=overall_ready,
        checks=checks,
        timestamp=datetime.now(UTC),
    )


def get_public_runtime_settings(settings: Settings) -> PublicRuntimeSettingsResponse:
    """Return non-secret public settings snapshot for UI diagnostics."""
    mode = settings.execution_mode
    weights = settings.retrieval_weights
    return PublicRuntimeSettingsResponse(
        app_name=settings.APP_NAME,
        environment=settings.APP_ENV,
        execution_mode=mode,
        execution_mode_label=mode.display_label,
        llm_model=settings.LLM_MODEL if mode.value == "live" else "rule-based-deterministic",
        embedding_model=settings.EMBEDDING_MODEL,
        storage_backend=settings.STORAGE_BACKEND,
        max_upload_size_mb=settings.MAX_UPLOAD_SIZE_MB,
        classification_confidence_threshold=settings.CLASSIFICATION_CONFIDENCE_THRESHOLD,
        max_agent_iterations=settings.MAX_AGENT_ITERATIONS,
        workflow_max_workers=settings.WORKFLOW_MAX_WORKERS,
        auth_required=settings.is_auth_required,
        rate_limit_enabled=settings.is_rate_limit_enabled,
        retrieval_weights={
            "semantic": weights.semantic,
            "keyword": weights.keyword,
            "graph": weights.graph,
            "authority": weights.authority,
            "temporal": weights.temporal,
        },
    )
