"""Repository operations for Phase 6 durable WorkflowRun, WorkflowStage, and WorkflowEvent."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.database.models.document import utc_now
from app.database.models.workflow import WorkflowEvent, WorkflowRun, WorkflowStage
from app.schemas.enums import WorkflowStatus


def get_workflow_by_id(db: Session, workflow_id: str) -> WorkflowRun | None:
    """Return a WorkflowRun with eagerly loaded stages and chronological events."""
    statement = (
        select(WorkflowRun)
        .options(selectinload(WorkflowRun.stages), selectinload(WorkflowRun.events))
        .where(WorkflowRun.workflow_id == workflow_id)
    )
    return db.scalar(statement)


def get_workflow_by_idempotency_key(db: Session, idempotency_key: str) -> WorkflowRun | None:
    """Lookup an existing workflow run matching an idempotency key."""
    statement = (
        select(WorkflowRun)
        .options(selectinload(WorkflowRun.stages), selectinload(WorkflowRun.events))
        .where(WorkflowRun.idempotency_key == idempotency_key)
    )
    return db.scalar(statement)


def create_workflow_run(
    db: Session,
    workflow: WorkflowRun,
    stages: list[WorkflowStage],
    initial_event: WorkflowEvent | None = None,
) -> WorkflowRun:
    """Persist a new WorkflowRun along with its initialized ordered stages."""
    db.add(workflow)
    db.flush()
    for stage in stages:
        stage.workflow_id = workflow.workflow_id
    db.add_all(stages)
    if initial_event is not None:
        initial_event.workflow_id = workflow.workflow_id
        db.add(initial_event)
    db.commit()
    return get_workflow_by_id(db, workflow.workflow_id) or workflow


def list_workflows(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 20,
    workflow_type: str | None = None,
    status: str | None = None,
    document_id: str | None = None,
) -> list[WorkflowRun]:
    """List workflows newest first with optional type, status, and document filters."""
    statement = select(WorkflowRun)
    if workflow_type is not None:
        statement = statement.where(WorkflowRun.workflow_type == workflow_type)
    if status is not None:
        statement = statement.where(WorkflowRun.status == status)
    if document_id is not None:
        statement = statement.where(WorkflowRun.document_id == document_id)
    statement = (
        statement.order_by(WorkflowRun.created_at.desc(), WorkflowRun.workflow_id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


def count_workflows(
    db: Session,
    *,
    workflow_type: str | None = None,
    status: str | None = None,
    document_id: str | None = None,
) -> int:
    """Count workflows matching filters."""
    statement = select(func.count()).select_from(WorkflowRun)
    if workflow_type is not None:
        statement = statement.where(WorkflowRun.workflow_type == workflow_type)
    if status is not None:
        statement = statement.where(WorkflowRun.status == status)
    if document_id is not None:
        statement = statement.where(WorkflowRun.document_id == document_id)
    return db.scalar(statement) or 0


def list_incomplete_workflows(db: Session) -> list[WorkflowRun]:
    """Return workflow runs in QUEUED, RUNNING, or RETRYING state for startup recovery."""
    incomplete_states = (
        WorkflowStatus.QUEUED.value,
        WorkflowStatus.RUNNING.value,
        WorkflowStatus.RETRYING.value,
    )
    statement = (
        select(WorkflowRun)
        .options(selectinload(WorkflowRun.stages))
        .where(WorkflowRun.status.in_(incomplete_states))
        .order_by(WorkflowRun.created_at.asc())
    )
    return list(db.scalars(statement).all())


def append_workflow_event(db: Session, event: WorkflowEvent) -> WorkflowEvent:
    """Append a chronological WorkflowEvent and commit."""
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


def touch_workflow_updated(db: Session, workflow: WorkflowRun) -> None:
    """Update updated_at timestamp cleanly."""
    workflow.updated_at = utc_now()
    db.flush()
