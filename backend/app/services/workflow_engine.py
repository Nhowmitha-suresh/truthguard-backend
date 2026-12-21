"""Phase 6 durable background workflow orchestration engine with retries, recovery, and tracking."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import inspect
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.database.models.document import utc_now
from app.database.models.workflow import WorkflowEvent, WorkflowRun, WorkflowStage
from app.database.session import SessionLocal, get_db
from app.exceptions import (
    CitationValidationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from app.llm.factory import create_llm_client
from app.logging_config import get_logger
from app.repositories.audit import record_audit_event
from app.repositories.documents import get_document_by_id
from app.repositories.workflows import (
    count_workflows,
    create_workflow_run,
    get_workflow_by_id,
    get_workflow_by_idempotency_key,
    list_incomplete_workflows,
    list_workflows,
)
from app.schemas.claims import ClaimListResponse
from app.schemas.enums import (
    ProcessingStatus,
    WorkflowStageName,
    WorkflowStageStatus,
    WorkflowStatus,
    WorkflowType,
)
from app.schemas.reasoning import (
    ClaimReasoningRequest,
    DocumentReasoningRequest,
    ReasoningRunRequest,
)
from app.schemas.verification import VerificationEvaluateRequest
from app.schemas.workflow import (
    DocumentWorkflowTriggerRequest,
    WorkflowCreateRequest,
    WorkflowEventSchema,
    WorkflowListResponse,
    WorkflowRunResponse,
    WorkflowRunSummary,
    WorkflowStageSchema,
)
from app.services.abstention_gate import run_verification_evaluation
from app.services.ai_reasoning import (
    run_claim_reasoning,
    run_document_reasoning,
    run_reasoning,
)
from app.services.claim_extraction import (
    extract_and_persist_document_claims,
    list_document_claims,
)
from app.services.cross_document_analysis import analyze_and_persist_document_relationships
from app.services.evidence_management import (
    extract_and_store_document_evidence,
    list_document_evidence,
)
from app.services.human_review import ensure_review_case_for_verification
from app.services.knowledge_graph import rebuild_and_persist_graph
from app.services.temporal_reasoning import extract_amendments_from_document

logger = get_logger(__name__)

_NON_RETRYABLE_ERRORS = (NotFoundError, ValidationError, CitationValidationError)


def _stage_order_for_type(workflow_type: WorkflowType) -> list[WorkflowStageName]:
    if workflow_type == WorkflowType.FULL_DOCUMENT_PIPELINE:
        return [
            WorkflowStageName.EVIDENCE_EXTRACTION,
            WorkflowStageName.CLAIM_EXTRACTION,
            WorkflowStageName.AMENDMENT_RESOLUTION,
            WorkflowStageName.GRAPH_SYNC,
            WorkflowStageName.VERIFICATION_GATE,
            WorkflowStageName.AI_REASONING,
            WorkflowStageName.HUMAN_REVIEW_ENQUEUE,
        ]
    if workflow_type == WorkflowType.VERIFICATION_PIPELINE:
        return [
            WorkflowStageName.GRAPH_SYNC,
            WorkflowStageName.VERIFICATION_GATE,
            WorkflowStageName.HUMAN_REVIEW_ENQUEUE,
        ]
    if workflow_type == WorkflowType.REASONING_PIPELINE:
        return [
            WorkflowStageName.GRAPH_SYNC,
            WorkflowStageName.AI_REASONING,
            WorkflowStageName.HUMAN_REVIEW_ENQUEUE,
        ]
    return [WorkflowStageName.GRAPH_SYNC]


def _to_stage_schema(stage: WorkflowStage) -> WorkflowStageSchema:
    return WorkflowStageSchema(
        stage_id=stage.stage_id,
        workflow_id=stage.workflow_id,
        stage_order=stage.stage_order,
        stage_name=WorkflowStageName(stage.stage_name),
        status=WorkflowStageStatus(stage.status),
        attempt_count=stage.attempt_count,
        duration_ms=stage.duration_ms,
        input_summary=dict(stage.input_summary or {}),
        output_summary=dict(stage.output_summary or {}),
        error_message=stage.error_message,
        started_at=stage.started_at,
        completed_at=stage.completed_at,
    )


def _to_event_schema(event: WorkflowEvent) -> WorkflowEventSchema:
    return WorkflowEventSchema(
        event_id=event.event_id,
        workflow_id=event.workflow_id,
        stage_name=WorkflowStageName(event.stage_name) if event.stage_name else None,
        level=event.level,
        message=event.message,
        details=dict(event.details or {}),
        created_at=event.created_at,
    )


def _extract_verification_decision(row: WorkflowRun) -> str | None:
    payload = row.output_payload or {}
    ver_gate = payload.get("VERIFICATION_GATE")
    if isinstance(ver_gate, dict) and ver_gate.get("decision"):
        return str(ver_gate["decision"])
    ai_stage = payload.get("AI_REASONING")
    if isinstance(ai_stage, dict) and ai_stage.get("deterministic_decision"):
        return str(ai_stage["deterministic_decision"])
    return None


def to_workflow_response(row: WorkflowRun) -> WorkflowRunResponse:
    """Convert WorkflowRun ORM into full response schema."""
    return WorkflowRunResponse(
        workflow_id=row.workflow_id,
        workflow_type=WorkflowType(row.workflow_type),
        status=WorkflowStatus(row.status),
        idempotency_key=row.idempotency_key,
        trigger_source=row.trigger_source,
        created_by=row.created_by,
        document_id=row.document_id,
        verification_id=row.verification_id,
        verification_decision=_extract_verification_decision(row),
        reasoning_id=row.reasoning_id,
        input_payload=dict(row.input_payload or {}),
        output_payload=dict(row.output_payload or {}),
        current_stage=WorkflowStageName(row.current_stage) if row.current_stage else None,
        progress_pct=row.progress_pct,
        attempt_count=row.attempt_count,
        max_retries=row.max_retries,
        timeout_seconds=row.timeout_seconds,
        cancel_requested=row.cancel_requested,
        error_message=row.error_message,
        started_at=row.started_at,
        completed_at=row.completed_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
        stages=[_to_stage_schema(s) for s in row.stages],
        events=[_to_event_schema(e) for e in row.events],
    )


def to_workflow_summary(row: WorkflowRun) -> WorkflowRunSummary:
    """Convert WorkflowRun ORM into lightweight paginated summary."""
    return WorkflowRunSummary(
        workflow_id=row.workflow_id,
        workflow_type=WorkflowType(row.workflow_type),
        status=WorkflowStatus(row.status),
        idempotency_key=row.idempotency_key,
        trigger_source=row.trigger_source,
        created_by=row.created_by,
        document_id=row.document_id,
        verification_id=row.verification_id,
        verification_decision=_extract_verification_decision(row),
        reasoning_id=row.reasoning_id,
        current_stage=WorkflowStageName(row.current_stage) if row.current_stage else None,
        progress_pct=row.progress_pct,
        attempt_count=row.attempt_count,
        max_retries=row.max_retries,
        error_message=row.error_message,
        started_at=row.started_at,
        completed_at=row.completed_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _log_workflow_event(
    db: Session,
    workflow_id: str,
    *,
    message: str,
    stage_name: str | None = None,
    level: str = "INFO",
    details: dict[str, Any] | None = None,
) -> None:
    db.add(
        WorkflowEvent(
            event_id=str(uuid4()),
            workflow_id=workflow_id,
            stage_name=stage_name,
            level=level,
            message=message,
            details=details or {},
        )
    )
    db.flush()


class WorkflowManager:
    """Thread-safe durable workflow worker manager bound to FastAPI app lifespan."""

    def __init__(
        self,
        settings: Settings,
        session_resolver: Callable[[], Any] | None = None,
    ) -> None:
        self.settings = settings
        self._session_resolver = session_resolver
        self._executor: ThreadPoolExecutor | None = ThreadPoolExecutor(
            max_workers=settings.WORKFLOW_MAX_WORKERS,
            thread_name_prefix="truthguard-wf",
        )
        self._lock = threading.Lock()
        self._futures: dict[str, Future[None]] = {}
        self._shutting_down = False

    @contextmanager
    def open_session(self):
        """Yield a SQLAlchemy Session using injected factory/override or default SessionLocal."""
        if self._session_resolver is not None:
            resolved = self._session_resolver()
            if isinstance(resolved, sessionmaker):
                db = resolved()
                try:
                    yield db
                finally:
                    db.close()
                return
            if hasattr(resolved, "__next__"):
                db = next(resolved)
                try:
                    yield db
                finally:
                    try:
                        next(resolved, None)
                    except Exception:
                        pass
                return
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def dispatch(self, workflow_id: str) -> None:
        """Queue a WorkflowRun onto the bounded executor if not already active."""
        with self._lock:
            if self._shutting_down or self._executor is None:
                return
            existing = self._futures.get(workflow_id)
            if existing is not None and not existing.done():
                return
            future = self._executor.submit(self._run_worker_task, workflow_id)
            self._futures[workflow_id] = future

    def _run_worker_task(self, workflow_id: str) -> None:
        try:
            with self.open_session() as db:
                execute_workflow_run(db, self.settings, workflow_id)
        except Exception as exc:
            logger.exception(
                "workflow_worker_crashed",
                workflow_id=workflow_id,
                exc_type=type(exc).__name__,
            )
        finally:
            with self._lock:
                self._futures.pop(workflow_id, None)

    def recover_on_startup(self) -> int:
        """Inspect persisted incomplete workflows on startup and resume or mark failed."""
        recovered = 0
        with self.open_session() as db:
            if not inspect(db.connection()).has_table("workflow_runs"):
                return 0
            incomplete = list_incomplete_workflows(db)
            to_dispatch: list[str] = []
            for row in incomplete:
                if row.cancel_requested:
                    row.status = WorkflowStatus.CANCELLED.value
                    row.completed_at = utc_now()
                    _log_workflow_event(
                        db,
                        row.workflow_id,
                        level="WARN",
                        message="Cancelled pending workflow during startup recovery.",
                    )
                    recovered += 1
                    continue

                if row.status == WorkflowStatus.RUNNING.value:
                    if row.attempt_count <= row.max_retries:
                        row.status = WorkflowStatus.RETRYING.value
                        _log_workflow_event(
                            db,
                            row.workflow_id,
                            level="WARN",
                            message="Recovered interrupted RUNNING workflow for safe resumption.",
                        )
                        to_dispatch.append(row.workflow_id)
                    else:
                        row.status = WorkflowStatus.FAILED.value
                        row.error_message = "Workflow interrupted after exhausting max retries."
                        row.completed_at = utc_now()
                        _log_workflow_event(
                            db,
                            row.workflow_id,
                            level="ERROR",
                            message="Marked interrupted workflow as FAILED (retries exhausted).",
                        )
                    recovered += 1
                elif row.status in (
                    WorkflowStatus.QUEUED.value,
                    WorkflowStatus.RETRYING.value,
                ):
                    to_dispatch.append(row.workflow_id)
                    recovered += 1
            db.commit()

        for wf_id in to_dispatch:
            self.dispatch(wf_id)
        return recovered

    def wait_all(self, timeout: float = 10.0) -> None:
        """Wait for active workflow futures (helpful in deterministic tests and shutdown)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                active = [fut for fut in self._futures.values() if not fut.done()]
            if not active:
                return
            for fut in active:
                remaining = max(0.05, deadline - time.monotonic())
                try:
                    fut.result(timeout=remaining)
                except Exception:
                    pass

    def shutdown(self, wait: bool = True) -> None:
        """Gracefully shut down executor pool."""
        with self._lock:
            self._shutting_down = True
            executor = self._executor
            self._executor = None
        if executor is not None:
            executor.shutdown(wait=wait, cancel_futures=False)


def build_default_session_resolver(app) -> Callable[[], Any]:
    """Resolve active SQLAlchemy session source from FastAPI app or test overrides."""

    def _resolve():
        override = app.dependency_overrides.get(get_db)
        if override is not None:
            return override()
        factory = getattr(app.state, "session_factory", None)
        if isinstance(factory, sessionmaker):
            return factory
        return SessionLocal

    return _resolve


def create_and_enqueue_document_workflow(
    db: Session,
    settings: Settings,
    document_id: str,
    request: DocumentWorkflowTriggerRequest | None = None,
    *,
    trigger_source: str = "API",
    actor: str = "system",
    workflow_manager: WorkflowManager | None = None,
    async_mode: bool = True,
) -> WorkflowRunResponse:
    """Create a durable FULL_DOCUMENT_PIPELINE workflow for an existing document."""
    doc = get_document_by_id(db, document_id)
    if doc is None:
        raise NotFoundError("Document not found.", details={"document_id": document_id})

    opts = request or DocumentWorkflowTriggerRequest()
    if opts.idempotency_key:
        existing = get_workflow_by_idempotency_key(db, opts.idempotency_key)
        if existing is not None:
            return to_workflow_response(existing)

    input_payload = {
        "document_id": document_id,
        "query": opts.query or f"Verify claims and compliance for document {doc.filename}",
        "as_of_date": opts.as_of_date.isoformat() if opts.as_of_date else None,
        "run_reasoning": opts.run_reasoning,
        "run_verification": opts.run_verification,
        "create_relationships": opts.create_relationships,
        "use_llm": opts.use_llm,
        "force_reprocess": opts.force_reprocess,
    }
    return _create_and_run_workflow(
        db,
        settings,
        workflow_type=WorkflowType.FULL_DOCUMENT_PIPELINE,
        document_id=document_id,
        input_payload=input_payload,
        idempotency_key=opts.idempotency_key,
        trigger_source=trigger_source,
        actor=actor,
        max_retries=opts.max_retries,
        timeout_seconds=opts.timeout_seconds,
        workflow_manager=workflow_manager,
        async_mode=async_mode,
    )


def create_and_enqueue_workflow(
    db: Session,
    settings: Settings,
    request: WorkflowCreateRequest,
    *,
    actor: str = "system",
    workflow_manager: WorkflowManager | None = None,
    async_mode: bool = True,
) -> WorkflowRunResponse:
    """Create and run any supported Phase 6 workflow type."""
    if request.idempotency_key:
        existing = get_workflow_by_idempotency_key(db, request.idempotency_key)
        if existing is not None:
            return to_workflow_response(existing)

    doc_id_str = str(request.document_id) if request.document_id else None
    if doc_id_str and get_document_by_id(db, doc_id_str) is None:
        raise NotFoundError("Document not found.", details={"document_id": doc_id_str})

    if request.workflow_type == WorkflowType.FULL_DOCUMENT_PIPELINE and doc_id_str is None:
        raise ValidationError("FULL_DOCUMENT_PIPELINE requires document_id.")

    input_payload = {
        "document_id": doc_id_str,
        "document_ids": [str(item) for item in request.document_ids],
        "claim_ids": [str(item) for item in request.claim_ids],
        "claim_id": str(request.claim_id) if request.claim_id else None,
        "query": request.query,
        "as_of_date": request.as_of_date.isoformat() if request.as_of_date else None,
        "run_reasoning": request.run_reasoning,
        "run_verification": request.run_verification,
        "use_llm": request.use_llm,
    }
    return _create_and_run_workflow(
        db,
        settings,
        workflow_type=request.workflow_type,
        document_id=doc_id_str,
        input_payload=input_payload,
        idempotency_key=request.idempotency_key,
        trigger_source="API",
        actor=actor,
        max_retries=request.max_retries,
        timeout_seconds=request.timeout_seconds,
        workflow_manager=workflow_manager,
        async_mode=async_mode,
    )


def _create_and_run_workflow(
    db: Session,
    settings: Settings,
    *,
    workflow_type: WorkflowType,
    document_id: str | None,
    input_payload: dict[str, Any],
    idempotency_key: str | None,
    trigger_source: str,
    actor: str,
    max_retries: int | None,
    timeout_seconds: int | None,
    workflow_manager: WorkflowManager | None,
    async_mode: bool,
) -> WorkflowRunResponse:
    workflow_id = str(uuid4())
    stage_names = _stage_order_for_type(workflow_type)
    run = WorkflowRun(
        workflow_id=workflow_id,
        workflow_type=workflow_type.value,
        status=WorkflowStatus.QUEUED.value,
        idempotency_key=idempotency_key,
        trigger_source=trigger_source,
        created_by=actor,
        document_id=document_id,
        input_payload=input_payload,
        output_payload={},
        progress_pct=0,
        attempt_count=0,
        max_retries=(
            max_retries if max_retries is not None else settings.WORKFLOW_DEFAULT_MAX_RETRIES
        ),
        timeout_seconds=(
            timeout_seconds
            if timeout_seconds is not None
            else settings.WORKFLOW_DEFAULT_TIMEOUT_SECONDS
        ),
    )
    stages = [
        WorkflowStage(
            stage_id=str(uuid4()),
            workflow_id=workflow_id,
            stage_order=idx + 1,
            stage_name=stage_name.value,
            status=WorkflowStageStatus.PENDING.value,
        )
        for idx, stage_name in enumerate(stage_names)
    ]
    initial_event = WorkflowEvent(
        event_id=str(uuid4()),
        workflow_id=workflow_id,
        level="INFO",
        message=f"Workflow {workflow_type.value} queued.",
        details={"stage_count": len(stages), "actor": actor},
    )
    saved = create_workflow_run(db, run, stages, initial_event=initial_event)

    if inspect(db.connection()).has_table("audit_events"):
        record_audit_event(
            db,
            entity_type="workflow_run",
            entity_id=saved.workflow_id,
            action="WORKFLOW_CREATED",
            actor=actor,
            payload={"workflow_type": workflow_type.value, "document_id": document_id},
        )

    if async_mode and workflow_manager is not None:
        workflow_manager.dispatch(saved.workflow_id)
        return to_workflow_response(saved)

    return execute_workflow_run(db, settings, saved.workflow_id)


def _mark_remaining_cancelled(db: Session, run: WorkflowRun) -> None:
    now = utc_now()
    for st in run.stages:
        if st.status in (WorkflowStageStatus.PENDING.value, WorkflowStageStatus.RETRYING.value):
            st.status = WorkflowStageStatus.CANCELLED.value
            st.completed_at = now
    run.status = WorkflowStatus.CANCELLED.value
    run.current_stage = None
    run.completed_at = now
    _log_workflow_event(db, run.workflow_id, level="WARN", message="Workflow cancelled cleanly.")
    db.commit()


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _sync_document_status(
    db: Session,
    run: WorkflowRun,
    status: ProcessingStatus,
    *,
    error_message: str | None = None,
) -> None:
    """Keep Document.status synchronized with its FULL_DOCUMENT_PIPELINE workflow."""
    if run.workflow_type != WorkflowType.FULL_DOCUMENT_PIPELINE.value:
        return
    doc_id = run.document_id or (run.input_payload or {}).get("document_id")
    if not doc_id:
        return
    doc = get_document_by_id(db, str(doc_id))
    if doc is None:
        return
    doc.status = status.value
    if error_message is not None:
        doc.error_message = error_message[:1000]
    elif status == ProcessingStatus.COMPLETED:
        doc.error_message = None


def execute_workflow_run(
    db: Session,
    settings: Settings,
    workflow_id: str,
) -> WorkflowRunResponse:
    """Execute or resume a persisted WorkflowRun with stage checkpoints, retries, and timeout."""
    run = get_workflow_by_id(db, workflow_id)
    if run is None:
        raise NotFoundError("Workflow run not found.", details={"workflow_id": workflow_id})

    if run.status in (WorkflowStatus.COMPLETED.value, WorkflowStatus.CANCELLED.value):
        return to_workflow_response(run)

    while True:
        db.refresh(run)
        if run.cancel_requested:
            _mark_remaining_cancelled(db, run)
            return to_workflow_response(get_workflow_by_id(db, workflow_id) or run)

        run.attempt_count += 1
        run.status = WorkflowStatus.RUNNING.value
        if run.started_at is None:
            run.started_at = utc_now()
        run.error_message = None
        _sync_document_status(db, run, ProcessingStatus.PROCESSING)
        _log_workflow_event(
            db,
            workflow_id,
            message=f"Starting workflow attempt {run.attempt_count}.",
        )
        db.commit()

        deadline = _ensure_utc(run.started_at) + timedelta(seconds=run.timeout_seconds)

        try:
            _execute_stages_loop(db, settings, run, deadline=deadline)
            db.refresh(run)
            if run.status == WorkflowStatus.CANCELLED.value or run.cancel_requested:
                if run.status != WorkflowStatus.CANCELLED.value:
                    _mark_remaining_cancelled(db, run)
                return to_workflow_response(get_workflow_by_id(db, workflow_id) or run)

            run.status = WorkflowStatus.COMPLETED.value
            run.current_stage = None
            run.progress_pct = 100
            run.completed_at = utc_now()
            _sync_document_status(db, run, ProcessingStatus.COMPLETED)
            _log_workflow_event(
                db,
                workflow_id,
                message="Workflow completed successfully.",
                details={"output_keys": sorted(run.output_payload.keys())},
            )
            db.commit()
            return to_workflow_response(get_workflow_by_id(db, workflow_id) or run)

        except TimeoutError as exc:
            db.rollback()
            run = get_workflow_by_id(db, workflow_id) or run
            run.status = WorkflowStatus.TIMED_OUT.value
            run.error_message = str(exc) or "Workflow exceeded timeout_seconds limit."
            run.completed_at = utc_now()
            _sync_document_status(
                db,
                run,
                ProcessingStatus.FAILED,
                error_message=run.error_message,
            )
            _log_workflow_event(
                db,
                workflow_id,
                stage_name=run.current_stage,
                level="ERROR",
                message=run.error_message,
            )
            db.commit()
            return to_workflow_response(get_workflow_by_id(db, workflow_id) or run)

        except _NON_RETRYABLE_ERRORS as exc:
            db.rollback()
            run = get_workflow_by_id(db, workflow_id) or run
            run.status = WorkflowStatus.FAILED.value
            run.error_message = getattr(exc, "message", str(exc))
            run.completed_at = utc_now()
            _sync_document_status(
                db,
                run,
                ProcessingStatus.FAILED,
                error_message=run.error_message,
            )
            _log_workflow_event(
                db,
                workflow_id,
                stage_name=run.current_stage,
                level="ERROR",
                message=f"Workflow failed (non-retryable): {run.error_message}",
            )
            db.commit()
            return to_workflow_response(get_workflow_by_id(db, workflow_id) or run)

        except Exception as exc:
            db.rollback()
            run = get_workflow_by_id(db, workflow_id) or run
            err_msg = getattr(exc, "message", str(exc)) or type(exc).__name__
            if run.attempt_count <= run.max_retries and not run.cancel_requested:
                backoff = min(
                    5.0,
                    settings.WORKFLOW_RETRY_BASE_SECONDS * (2 ** max(0, run.attempt_count - 1)),
                )
                run.status = WorkflowStatus.RETRYING.value
                run.error_message = err_msg
                _log_workflow_event(
                    db,
                    workflow_id,
                    stage_name=run.current_stage,
                    level="WARN",
                    message=(
                        f"Transient failure on attempt {run.attempt_count}: {err_msg}. "
                        f"Retrying in {backoff:.2f}s."
                    ),
                )
                db.commit()
                if backoff > 0:
                    time.sleep(backoff)
                continue

            run.status = WorkflowStatus.FAILED.value
            run.error_message = err_msg
            run.completed_at = utc_now()
            _sync_document_status(
                db,
                run,
                ProcessingStatus.FAILED,
                error_message=err_msg,
            )
            _log_workflow_event(
                db,
                workflow_id,
                stage_name=run.current_stage,
                level="ERROR",
                message=f"Workflow failed after attempt {run.attempt_count}: {err_msg}",
            )
            db.commit()
            return to_workflow_response(get_workflow_by_id(db, workflow_id) or run)


def _execute_stages_loop(
    db: Session,
    settings: Settings,
    run: WorkflowRun,
    *,
    deadline: datetime,
) -> None:
    payload = dict(run.input_payload or {})
    output = dict(run.output_payload or {})
    stages = sorted(run.stages, key=lambda s: s.stage_order)
    total_stages = max(1, len(stages))

    for index, stage in enumerate(stages):
        if stage.status == WorkflowStageStatus.COMPLETED.value:
            continue

        db.refresh(run)
        if run.cancel_requested:
            _mark_remaining_cancelled(db, run)
            return

        if datetime.now(UTC) > deadline:
            stage.status = WorkflowStageStatus.FAILED.value
            stage.error_message = "Workflow timeout deadline exceeded before stage execution."
            stage.completed_at = utc_now()
            db.flush()
            raise TimeoutError(
                f"Workflow timed out before stage {stage.stage_name} after {run.timeout_seconds}s."
            )

        stage.status = WorkflowStageStatus.RUNNING.value
        stage.attempt_count += 1
        stage.error_message = None
        stage.started_at = utc_now()
        run.current_stage = stage.stage_name
        _log_workflow_event(
            db,
            run.workflow_id,
            stage_name=stage.stage_name,
            message=f"Running stage {stage.stage_name}.",
        )
        db.commit()

        t0 = time.perf_counter()
        try:
            stage_result = _run_single_stage(
                db,
                settings,
                run,
                WorkflowStageName(stage.stage_name),
                payload=payload,
                output=output,
            )
        except Exception as exc:
            stage.duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            stage.status = WorkflowStageStatus.FAILED.value
            stage.error_message = getattr(exc, "message", str(exc)) or type(exc).__name__
            stage.completed_at = utc_now()
            db.flush()
            raise

        stage.duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if stage_result.get("skipped"):
            stage.status = WorkflowStageStatus.SKIPPED.value
        else:
            stage.status = WorkflowStageStatus.COMPLETED.value
        stage.output_summary = stage_result
        stage.completed_at = utc_now()

        output[stage.stage_name] = stage_result
        run.output_payload = output
        run.progress_pct = min(99, int(((index + 1) / total_stages) * 100))
        _log_workflow_event(
            db,
            run.workflow_id,
            stage_name=stage.stage_name,
            message=f"Stage {stage.stage_name} {stage.status.lower()}.",
            details=stage_result,
        )
        db.commit()


def _run_single_stage(
    db: Session,
    settings: Settings,
    run: WorkflowRun,
    stage_name: WorkflowStageName,
    *,
    payload: dict[str, Any],
    output: dict[str, Any],
) -> dict[str, Any]:
    llm_client = create_llm_client(settings)
    doc_id: str | None = payload.get("document_id") or run.document_id
    raw_doc_ids = payload.get("document_ids") or ([doc_id] if doc_id else [])
    raw_claim_ids = payload.get("claim_ids") or []
    as_of_raw = payload.get("as_of_date")
    from datetime import date as date_cls

    as_of_date = date_cls.fromisoformat(as_of_raw) if isinstance(as_of_raw, str) else None
    effective_as_of = as_of_date or date_cls.today()
    use_llm = bool(payload.get("use_llm", True))
    force_reprocess = bool(payload.get("force_reprocess", False))

    if stage_name == WorkflowStageName.EVIDENCE_EXTRACTION:
        if not doc_id:
            return {"skipped": True, "reason": "No document_id supplied"}
        existing_ev = list_document_evidence(db, doc_id, offset=0, limit=1)
        if existing_ev.total > 0 and not force_reprocess:
            return {
                "skipped": False,
                "reused_existing": True,
                "total_evidence": existing_ev.total,
            }
        res = extract_and_store_document_evidence(db, doc_id, llm_client=llm_client)
        return {
            "extracted_count": res.extracted_count,
            "saved_count": res.saved_count,
            "skipped_duplicates": res.skipped_duplicates,
        }

    if stage_name == WorkflowStageName.CLAIM_EXTRACTION:
        if not doc_id:
            return {"skipped": True, "reason": "No document_id supplied"}
        existing_claims: ClaimListResponse = list_document_claims(db, doc_id, offset=0, limit=1)
        if existing_claims.total > 0 and not force_reprocess:
            return {
                "skipped": False,
                "reused_existing": True,
                "total_claims": existing_claims.total,
            }
        res = extract_and_persist_document_claims(
            db, doc_id, llm_client=llm_client, use_llm=use_llm
        )
        return {
            "saved_count": res.saved_count,
            "ignored_injection_evidence": res.ignored_injection_evidence,
            "skipped_duplicates": res.skipped_duplicates,
        }

    if stage_name == WorkflowStageName.AMENDMENT_RESOLUTION:
        if not doc_id:
            return {"skipped": True, "reason": "No document_id supplied"}
        res = extract_amendments_from_document(
            db,
            doc_id,
            create_relationships=bool(payload.get("create_relationships", True)),
        )
        return {
            "extracted_count": res.extracted_count,
            "persisted_count": res.persisted_count,
            "created_relationships": res.relationships_created,
        }

    if stage_name == WorkflowStageName.GRAPH_SYNC:
        analyzed = analyze_and_persist_document_relationships(
            db,
            document_id=doc_id,
            as_of_date=effective_as_of,
        )
        graph_res = rebuild_and_persist_graph(db, settings.GRAPH_PERSIST_PATH)
        return {
            "detected_relationships": len(analyzed),
            "node_count": graph_res.node_count,
            "edge_count": graph_res.edge_count,
        }

    if stage_name == WorkflowStageName.VERIFICATION_GATE:
        if not payload.get("run_verification", True):
            return {"skipped": True, "reason": "run_verification disabled"}
        query = payload.get("query") or "Verify compliance, temporal status, and claim consistency"
        req = VerificationEvaluateRequest(
            query=query,
            document_ids=[UUID(d) for d in raw_doc_ids if d],
            claim_ids=[UUID(c) for c in raw_claim_ids if c],
            as_of_date=effective_as_of,
        )
        ver_res = run_verification_evaluation(db, req, execution_mode=settings.execution_mode)
        run.verification_id = str(ver_res.verification_id)
        db.flush()
        return {
            "verification_id": str(ver_res.verification_id),
            "decision": ver_res.decision.value,
            "review_required": ver_res.review_required,
            "injection_flagged": ver_res.injection_flagged,
            "reason_codes": [c.value for c in ver_res.reason_codes],
        }

    if stage_name == WorkflowStageName.AI_REASONING:
        if not payload.get("run_reasoning", True):
            return {"skipped": True, "reason": "run_reasoning disabled"}
        claim_id: str | None = payload.get("claim_id")
        query = payload.get("query")
        if claim_id and not doc_id and not raw_doc_ids:
            reason_res = run_claim_reasoning(
                db,
                settings,
                claim_id,
                ClaimReasoningRequest(as_of_date=effective_as_of, query=query),
            )
        elif doc_id and len(raw_doc_ids) <= 1 and not raw_claim_ids:
            reason_res = run_document_reasoning(
                db,
                settings,
                doc_id,
                DocumentReasoningRequest(as_of_date=effective_as_of, query=query),
            )
        else:
            reason_res = run_reasoning(
                db,
                settings,
                ReasoningRunRequest(
                    query=query or "Cross-document reasoning evaluation",
                    document_ids=[UUID(d) for d in raw_doc_ids if d],
                    claim_ids=[UUID(c) for c in raw_claim_ids if c],
                    as_of_date=effective_as_of,
                ),
            )
        run.reasoning_id = str(reason_res.reasoning_id)
        if not run.verification_id and reason_res.verification_id:
            run.verification_id = str(reason_res.verification_id)
        db.flush()
        return {
            "reasoning_id": str(reason_res.reasoning_id),
            "classification": reason_res.classification.value,
            "deterministic_decision": reason_res.deterministic_decision.value,
            "safety_override_applied": reason_res.safety_override_applied,
        }

    if stage_name == WorkflowStageName.HUMAN_REVIEW_ENQUEUE:
        ver_id = run.verification_id or (output.get("VERIFICATION_GATE") or {}).get(
            "verification_id"
        )
        if not ver_id:
            return {"skipped": True, "reason": "No verification_id produced"}
        ver_gate_info = output.get("VERIFICATION_GATE") or {}
        needs_review = bool(ver_gate_info.get("review_required"))
        if not needs_review and run.reasoning_id:
            # Enqueue if reasoning outcome escalated to review
            r_info = output.get("AI_REASONING") or {}
            needs_review = r_info.get("deterministic_decision") == "HUMAN_REVIEW_REQUIRED"
        if not needs_review:
            return {"skipped": True, "reason": "Verification did not require human review"}
        review_case = ensure_review_case_for_verification(
            db, ver_id, reasoning_id=run.reasoning_id, actor=run.created_by
        )
        return {
            "review_id": review_case.review_id,
            "status": review_case.status.value,
        }

    return {"skipped": True, "reason": f"Unsupported stage {stage_name.value}"}


def get_workflow_detail(db: Session, workflow_id: str) -> WorkflowRunResponse:
    """Return full workflow run with ordered stages and events."""
    row = get_workflow_by_id(db, workflow_id)
    if row is None:
        raise NotFoundError("Workflow run not found.", details={"workflow_id": workflow_id})
    return to_workflow_response(row)


def list_workflows_paginated(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 20,
    workflow_type: WorkflowType | None = None,
    status: WorkflowStatus | None = None,
    document_id: str | None = None,
) -> WorkflowListResponse:
    """Return paginated workflow summaries."""
    type_val = workflow_type.value if workflow_type else None
    status_val = status.value if status else None
    rows = list_workflows(
        db,
        offset=offset,
        limit=limit,
        workflow_type=type_val,
        status=status_val,
        document_id=document_id,
    )
    total = count_workflows(
        db,
        workflow_type=type_val,
        status=status_val,
        document_id=document_id,
    )
    return WorkflowListResponse(
        items=[to_workflow_summary(row) for row in rows],
        total=total,
        offset=offset,
        limit=limit,
    )


def cancel_workflow_run(
    db: Session,
    workflow_id: str,
    *,
    actor: str = "system",
) -> WorkflowRunResponse:
    """Request cancellation of a queued or running workflow."""
    row = get_workflow_by_id(db, workflow_id)
    if row is None:
        raise NotFoundError("Workflow run not found.", details={"workflow_id": workflow_id})
    if row.status in (
        WorkflowStatus.COMPLETED.value,
        WorkflowStatus.FAILED.value,
        WorkflowStatus.CANCELLED.value,
        WorkflowStatus.TIMED_OUT.value,
    ):
        raise ConflictError(
            f"Cannot cancel workflow in terminal status {row.status}.",
            details={"workflow_id": workflow_id, "status": row.status},
        )
    row.cancel_requested = True
    if row.status == WorkflowStatus.QUEUED.value:
        _mark_remaining_cancelled(db, row)
    else:
        _log_workflow_event(
            db,
            workflow_id,
            level="WARN",
            message=f"Cancellation requested by {actor}.",
        )
        db.commit()
    return to_workflow_response(get_workflow_by_id(db, workflow_id) or row)


def retry_workflow_run(
    db: Session,
    settings: Settings,
    workflow_id: str,
    *,
    actor: str = "system",
    workflow_manager: WorkflowManager | None = None,
    async_mode: bool = True,
) -> WorkflowRunResponse:
    """Reset failed/timed-out/cancelled stages cleanly and re-dispatch a WorkflowRun."""
    row = get_workflow_by_id(db, workflow_id)
    if row is None:
        raise NotFoundError("Workflow run not found.", details={"workflow_id": workflow_id})
    if row.status in (WorkflowStatus.QUEUED.value, WorkflowStatus.RUNNING.value):
        raise ConflictError(
            "Workflow is already active.",
            details={"workflow_id": workflow_id, "status": row.status},
        )
    if row.status == WorkflowStatus.COMPLETED.value:
        raise ConflictError(
            "Completed workflow does not need retry.",
            details={"workflow_id": workflow_id, "status": row.status},
        )

    row.cancel_requested = False
    row.error_message = None
    row.completed_at = None
    row.status = WorkflowStatus.RETRYING.value
    for st in row.stages:
        if st.status != WorkflowStageStatus.COMPLETED.value:
            st.status = WorkflowStageStatus.PENDING.value
            st.error_message = None
    _log_workflow_event(
        db,
        workflow_id,
        level="INFO",
        message=f"Manual workflow retry triggered by {actor}.",
    )
    db.commit()

    if async_mode and workflow_manager is not None:
        workflow_manager.dispatch(workflow_id)
        return to_workflow_response(get_workflow_by_id(db, workflow_id) or row)
    return execute_workflow_run(db, settings, workflow_id)
