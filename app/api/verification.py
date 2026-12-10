"""Verification execution and immutable history API routes for TruthGuard."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.health import get_app_settings
from app.config import Settings
from app.database.session import get_db
from app.schemas.enums import UserRole, VerificationDecision
from app.schemas.verification import (
    ErrorResponse,
    VerificationEvaluateRequest,
    VerificationHistoryListResponse,
    VerificationRecordResponse,
)
from app.security.auth import AuthenticatedUser, get_current_user, require_roles
from app.services.abstention_gate import (
    get_verification_detail,
    list_verification_history,
    run_verification_evaluation,
)

router = APIRouter(prefix="/api/v1/verification", tags=["verification"])


@router.post(
    "/run",
    response_model=VerificationRecordResponse,
    summary="Execute deterministic verification run and persist history",
    responses={
        404: {"model": ErrorResponse, "description": "Referenced resource not found"},
        422: {"model": ErrorResponse, "description": "Invalid verification request"},
    },
)
def run_verification_endpoint(
    payload: VerificationEvaluateRequest,
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> VerificationRecordResponse:
    """Run server-side verification, enforce abstention precedence, and persist run."""
    return run_verification_evaluation(
        db,
        payload,
        execution_mode=settings.execution_mode,
    )


@router.get(
    "",
    response_model=VerificationHistoryListResponse,
    summary="List verification history",
    description=(
        "Return a paginated list of immutable historical verification runs "
        "(newest first) with optional document, claim, and decision filters."
    ),
)
def list_verification_history_endpoint(
    offset: int = Query(default=0, ge=0, description="Number of verification runs to skip."),
    limit: int = Query(default=20, ge=1, le=100, description="Maximum runs per page (1-100)."),
    document_id: UUID | None = Query(
        default=None, description="Filter by linked source document UUID."
    ),
    claim_id: UUID | None = Query(default=None, description="Filter by linked claim UUID."),
    decision: VerificationDecision | None = Query(
        default=None, description="Filter by verification decision."
    ),
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> VerificationHistoryListResponse:
    """List immutable historical verification runs."""
    return list_verification_history(
        db,
        offset=offset,
        limit=limit,
        document_id=str(document_id) if document_id is not None else None,
        claim_id=str(claim_id) if claim_id is not None else None,
        decision=decision,
    )


@router.get(
    "/{verification_id}",
    response_model=VerificationRecordResponse,
    summary="Get verification run details",
    responses={404: {"model": ErrorResponse, "description": "Verification record not found"}},
)
def get_verification_endpoint(
    verification_id: UUID,
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> VerificationRecordResponse:
    """Retrieve a single persisted historical verification run."""
    return get_verification_detail(db, str(verification_id))
