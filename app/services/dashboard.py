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
from app.database.models.relationship import AmendmentRecord, DocumentRelationship
from app.database.models.review import HumanReviewCase
from app.database.models.verification import VerificationRecord
from app.database.models.workflow import WorkflowRun
from app.schemas.enums import GraphEdgeType, ReviewStatus, VerificationDecision, WorkflowStatus
from app.schemas.platform import (
    CanonicalIntelligenceCounts,
    DashboardSummaryResponse,
    DecisionCountItem,
    PublicRuntimeSettingsResponse,
    ReadinessCheckItem,
    ReadinessResponse,
    RecentVerificationSummary,
    RecentWorkflowSummary,
)


def compute_canonical_counts(db: Session) -> CanonicalIntelligenceCounts:
    """Compute canonical relationship, verification, and review counts from SQLite."""
    perm_doc_ids = select(Document.document_id).where(Document.temporary_session_id.is_(None))
    rel_rows = db.execute(
        select(DocumentRelationship.relationship_type, func.count())
        .where(
            DocumentRelationship.evidence.has(
                EvidenceRecord.document.has(Document.temporary_session_id.is_(None))
            )
        )
        .group_by(DocumentRelationship.relationship_type)
    ).all()
    rel_map: dict[str, int] = {str(row[0]): int(row[1]) for row in rel_rows}

    ver_rows = db.execute(
        select(VerificationRecord.decision, func.count()).group_by(VerificationRecord.decision)
    ).all()
    ver_map: dict[str, int] = {str(row[0]): int(row[1]) for row in ver_rows}
    _ = perm_doc_ids

    escalated_reviews = (
        db.scalar(
            select(func.count())
            .select_from(HumanReviewCase)
            .where(HumanReviewCase.status == ReviewStatus.PENDING.value)
        )
        or 0
    )
    resolved_conflicts = (
        db.scalar(
            select(func.count())
            .select_from(HumanReviewCase)
            .where(
                HumanReviewCase.status == ReviewStatus.COMPLETED.value,
                HumanReviewCase.reviewer_decision.in_(("APPROVE", "REJECT")),
            )
        )
        or 0
    )

    actual_contradictions = rel_map.get(GraphEdgeType.CONTRADICTS.value, 0)
    temporal_conflicts = rel_map.get(GraphEdgeType.TEMPORALLY_CONFLICTS.value, 0)
    stale_information_count = rel_map.get(GraphEdgeType.STALE_INFORMATION.value, 0)
    superseded_rules = rel_map.get(GraphEdgeType.SUPERSEDES.value, 0) + rel_map.get(
        GraphEdgeType.PARTIALLY_SUPERSEDES.value, 0
    )
    duplicate_documents = rel_map.get(GraphEdgeType.DUPLICATE_OF.value, 0)
    conditional_exceptions = rel_map.get(GraphEdgeType.CONDITIONAL_EXCEPTION.value, 0)
    verified_agreements = rel_map.get(GraphEdgeType.AGREES_WITH.value, 0)
    unsupported_claims = rel_map.get(GraphEdgeType.INSUFFICIENT_EVIDENCE.value, 0)
    verified_contradictions = ver_map.get(VerificationDecision.CONTRADICTED.value, 0)
    unresolved_verifications = (
        ver_map.get(VerificationDecision.UNRESOLVED.value, 0)
        + ver_map.get(VerificationDecision.ABSTAINED.value, 0)
        + ver_map.get(VerificationDecision.HUMAN_REVIEW_REQUIRED.value, 0)
    )
    edge_conflicts = actual_contradictions + temporal_conflicts + stale_information_count
    detected_conflicts = max(edge_conflicts, verified_contradictions)

    return CanonicalIntelligenceCounts(
        detected_conflicts=detected_conflicts,
        actual_contradictions=actual_contradictions,
        verified_contradictions=verified_contradictions,
        temporal_conflicts=temporal_conflicts,
        stale_information_count=stale_information_count,
        superseded_rules=superseded_rules,
        duplicate_documents=duplicate_documents,
        conditional_exceptions=conditional_exceptions,
        verified_agreements=verified_agreements,
        unsupported_claims=unsupported_claims,
        unresolved_cases=escalated_reviews + unresolved_verifications,
        resolved_conflicts=resolved_conflicts,
        escalated_reviews=escalated_reviews,
    )


def get_dashboard_summary(db: Session, settings: Settings) -> DashboardSummaryResponse:
    """Compute live SQL aggregate metrics across permanent KB documents and workflows."""
    perm_docs_filter = Document.temporary_session_id.is_(None)
    total_documents = (
        db.scalar(select(func.count()).select_from(Document).where(perm_docs_filter)) or 0
    )
    archived_documents = (
        db.scalar(
            select(func.count())
            .select_from(Document)
            .where(perm_docs_filter, Document.is_archived.is_(True))
        )
        or 0
    )
    injection_flagged_docs = (
        db.scalar(
            select(func.count())
            .select_from(Document)
            .where(perm_docs_filter, Document.injection_flagged.is_(True))
        )
        or 0
    )
    total_evidence = (
        db.scalar(
            select(func.count())
            .select_from(EvidenceRecord)
            .where(EvidenceRecord.document.has(perm_docs_filter))
        )
        or 0
    )
    total_claims = (
        db.scalar(
            select(func.count())
            .select_from(ExtractedClaim)
            .where(ExtractedClaim.document.has(perm_docs_filter))
        )
        or 0
    )
    all_amendments = list(
        db.scalars(
            select(AmendmentRecord).where(AmendmentRecord.amendment_document.has(perm_docs_filter))
        ).all()
    )
    total_amendments = len(all_amendments)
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
            .where(
                WorkflowRun.status.in_(active_states),
                ~WorkflowRun.document_id.in_(
                    select(Document.document_id).where(Document.temporary_session_id.isnot(None))
                ),
            )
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
                ),
                ~WorkflowRun.document_id.in_(
                    select(Document.document_id).where(Document.temporary_session_id.isnot(None))
                ),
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
        .where(Document.temporary_session_id.is_(None), Document.is_archived.is_(False))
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
    canonical_counts = compute_canonical_counts(db)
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
        canonical_counts=canonical_counts,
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
    from app.llm.telemetry import get_llm_telemetry_snapshot

    mode = settings.execution_mode
    weights = settings.retrieval_weights
    telemetry = get_llm_telemetry_snapshot(settings)
    return PublicRuntimeSettingsResponse(
        app_name=settings.APP_NAME,
        environment=settings.APP_ENV,
        execution_mode=mode,
        execution_mode_label=mode.display_label,
        llm_model=settings.active_llm_model if mode.value == "live" else "rule-based-deterministic",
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
        llm_provider=str(telemetry["active_provider"]),
        llm_connection_status=str(telemetry["connection_status"]),
        llm_last_success_at=telemetry["last_success_at"],
        llm_last_error=telemetry["last_error_message"],
    )
