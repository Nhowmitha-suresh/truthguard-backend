"""Phase 6 Durable Workflow orchestration API routes & SSE stream."""

from __future__ import annotations

import asyncio
import json
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.health import get_app_settings
from app.config import Settings
from app.database.session import get_db
from app.schemas.enums import UserRole, WorkflowStatus, WorkflowType
from app.schemas.verification import ErrorResponse
from app.schemas.workflow import (
    DocumentWorkflowTriggerRequest,
    WorkflowCreateRequest,
    WorkflowListResponse,
    WorkflowRunResponse,
)
from app.security.auth import AuthenticatedUser, get_current_user, require_roles
from app.services.workflow_engine import (
    WorkflowManager,
    cancel_workflow_run,
    create_and_enqueue_document_workflow,
    create_and_enqueue_workflow,
    get_workflow_detail,
    list_workflows_paginated,
    retry_workflow_run,
)

router = APIRouter(prefix="/api/v1/workflows", tags=["workflows"])


def _get_manager(request: Request) -> WorkflowManager | None:
    return getattr(request.app.state, "workflow_manager", None)


@router.get(
    "",
    response_model=WorkflowListResponse,
    summary="List durable workflow runs",
)
def list_workflows_endpoint(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    workflow_type: WorkflowType | None = Query(default=None),
    status: WorkflowStatus | None = Query(default=None),
    document_id: UUID | None = Query(default=None),
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkflowListResponse:
    """List persisted workflow executions newest first."""
    return list_workflows_paginated(
        db,
        offset=offset,
        limit=limit,
        workflow_type=workflow_type,
        status=status,
        document_id=str(document_id) if document_id else None,
    )


@router.post(
    "",
    response_model=WorkflowRunResponse,
    summary="Trigger a durable background workflow",
)
def create_workflow_endpoint(
    request: Request,
    payload: WorkflowCreateRequest,
    async_mode: bool = Query(
        default=True,
        description="Run in background worker pool when true; execute inline when false.",
    ),
    user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> WorkflowRunResponse:
    """Create and run a persisted multi-stage workflow."""
    return create_and_enqueue_workflow(
        db,
        settings,
        payload,
        actor=user.username,
        workflow_manager=_get_manager(request),
        async_mode=async_mode,
    )


@router.post(
    "/documents/{document_id}/process",
    response_model=WorkflowRunResponse,
    summary="Run complete intelligence pipeline on a document",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def process_document_workflow_endpoint(
    request: Request,
    document_id: UUID,
    payload: DocumentWorkflowTriggerRequest | None = Body(default=None),
    async_mode: bool = Query(default=True),
    user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> WorkflowRunResponse:
    """Run Evidence -> Claims -> Amendments -> Graph -> Verification -> AI Reasoning."""
    return create_and_enqueue_document_workflow(
        db,
        settings,
        str(document_id),
        payload,
        actor=user.username,
        workflow_manager=_get_manager(request),
        async_mode=async_mode,
    )


@router.get(
    "/{workflow_id}",
    response_model=WorkflowRunResponse,
    summary="Get full workflow details, stages, and event logs",
    responses={404: {"model": ErrorResponse, "description": "Workflow run not found"}},
)
def get_workflow_endpoint(
    workflow_id: UUID,
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkflowRunResponse:
    """Retrieve workflow progress, stage timings, and chronological event trail."""
    return get_workflow_detail(db, str(workflow_id))


@router.post(
    "/{workflow_id}/cancel",
    response_model=WorkflowRunResponse,
    summary="Request cooperative cancellation of an active workflow",
)
def cancel_workflow_endpoint(
    workflow_id: UUID,
    user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> WorkflowRunResponse:
    """Cancel a queued or running workflow safely at stage boundary."""
    return cancel_workflow_run(db, str(workflow_id), actor=user.username)


@router.post(
    "/{workflow_id}/retry",
    response_model=WorkflowRunResponse,
    summary="Retry a failed, timed-out, or cancelled workflow",
)
def retry_workflow_endpoint(
    request: Request,
    workflow_id: UUID,
    async_mode: bool = Query(default=True),
    user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> WorkflowRunResponse:
    """Reset incomplete stages and re-dispatch a failed/cancelled workflow."""
    return retry_workflow_run(
        db,
        settings,
        str(workflow_id),
        actor=user.username,
        workflow_manager=_get_manager(request),
        async_mode=async_mode,
    )


@router.get(
    "/{workflow_id}/stream",
    summary="Stream live Server-Sent Events updates for a workflow run",
)
async def stream_workflow_endpoint(
    request: Request,
    workflow_id: UUID,
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Stream Server-Sent Events snapshots until workflow reaches a terminal status."""
    initial = get_workflow_detail(db, str(workflow_id))
    manager = _get_manager(request)

    async def event_generator():
        current = initial
        last_signature = None
        terminal = {
            WorkflowStatus.COMPLETED,
            WorkflowStatus.FAILED,
            WorkflowStatus.CANCELLED,
            WorkflowStatus.TIMED_OUT,
        }
        for _ in range(120):
            sig = (current.status.value, current.progress_pct, len(current.events))
            if sig != last_signature:
                payload = json.dumps(current.model_dump(mode="json"))
                yield f"event: workflow_update\ndata: {payload}\n\n"
                last_signature = sig
            if current.status in terminal:
                break
            await asyncio.sleep(0.5)
            if manager is not None:
                with manager.open_session() as poll_db:
                    current = get_workflow_detail(poll_db, str(workflow_id))
            else:
                db.expire_all()
                current = get_workflow_detail(db, str(workflow_id))

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
