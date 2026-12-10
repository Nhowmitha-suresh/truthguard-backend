"""Phase 5 AI Reasoning Engine REST API routes for TruthGuard."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy.orm import Session

from app.api.health import get_app_settings
from app.config import Settings
from app.database.session import get_db
from app.schemas.enums import UserRole, VerificationDecision
from app.schemas.reasoning import (
    ClaimReasoningRequest,
    DocumentReasoningRequest,
    ReasoningClassification,
    ReasoningExplanationResponse,
    ReasoningListResponse,
    ReasoningRecordResponse,
    ReasoningRunRequest,
    ReasoningType,
)
from app.schemas.verification import ErrorResponse
from app.security.auth import AuthenticatedUser, get_current_user, require_roles
from app.services.ai_reasoning import (
    get_reasoning_detail,
    get_reasoning_explanation,
    list_claim_reasoning_history,
    list_document_reasoning_history,
    list_reasoning_history,
    run_claim_reasoning,
    run_document_reasoning,
    run_reasoning,
)

router = APIRouter(prefix="/api/v1/reasoning", tags=["reasoning"])


@router.post(
    "/run",
    response_model=ReasoningRecordResponse,
    summary="Run AI reasoning across claim, document, or multi-document context",
    responses={
        404: {"model": ErrorResponse, "description": "Referenced resource not found"},
        422: {"model": ErrorResponse, "description": "Invalid reasoning request"},
    },
)
def run_reasoning_endpoint(
    payload: ReasoningRunRequest,
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> ReasoningRecordResponse:
    """Execute Phase 5 safety-constrained AI reasoning and persist the record."""
    return run_reasoning(db, settings, payload)


@router.post(
    "/claims/{claim_id}",
    response_model=ReasoningRecordResponse,
    summary="Run AI reasoning for a persisted claim",
    responses={
        404: {"model": ErrorResponse, "description": "Claim or document not found"},
        422: {"model": ErrorResponse, "description": "Invalid reasoning request"},
    },
)
def run_claim_reasoning_endpoint(
    claim_id: UUID,
    payload: ClaimReasoningRequest | None = Body(default=None),
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> ReasoningRecordResponse:
    """Execute evidence-grounded AI reasoning for a specific persisted claim."""
    return run_claim_reasoning(db, settings, str(claim_id), payload)


@router.post(
    "/documents/{document_id}",
    response_model=ReasoningRecordResponse,
    summary="Run AI reasoning for a persisted document",
    responses={
        404: {"model": ErrorResponse, "description": "Document not found"},
        422: {"model": ErrorResponse, "description": "Invalid reasoning request"},
    },
)
def run_document_reasoning_endpoint(
    document_id: UUID,
    payload: DocumentReasoningRequest | None = Body(default=None),
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> ReasoningRecordResponse:
    """Execute amendment- and provenance-aware AI reasoning for a document."""
    return run_document_reasoning(db, settings, str(document_id), payload)


@router.get(
    "",
    response_model=ReasoningListResponse,
    summary="List persisted AI reasoning runs",
)
def list_reasoning_endpoint(
    offset: int = Query(default=0, ge=0, description="Number of records to skip."),
    limit: int = Query(default=20, ge=1, le=100, description="Maximum records per page (1-100)."),
    reasoning_type: ReasoningType | None = Query(default=None),
    document_id: UUID | None = Query(default=None),
    claim_id: UUID | None = Query(default=None),
    verification_id: UUID | None = Query(default=None),
    classification: ReasoningClassification | None = Query(default=None),
    decision: VerificationDecision | None = Query(default=None),
    review_required: bool | None = Query(default=None),
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReasoningListResponse:
    """List paginated Phase 5 AI reasoning history with filters."""
    return list_reasoning_history(
        db,
        offset=offset,
        limit=limit,
        reasoning_type=reasoning_type,
        document_id=str(document_id) if document_id is not None else None,
        claim_id=str(claim_id) if claim_id is not None else None,
        verification_id=str(verification_id) if verification_id is not None else None,
        classification=classification,
        decision=decision,
        review_required=review_required,
    )


@router.get(
    "/claims/{claim_id}/history",
    response_model=ReasoningListResponse,
    summary="Get AI reasoning history for a claim",
    responses={404: {"model": ErrorResponse, "description": "Claim not found"}},
)
def get_claim_reasoning_history_endpoint(
    claim_id: UUID,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReasoningListResponse:
    """List paginated AI reasoning history linked to a claim."""
    return list_claim_reasoning_history(db, str(claim_id), offset=offset, limit=limit)


@router.get(
    "/documents/{document_id}/history",
    response_model=ReasoningListResponse,
    summary="Get AI reasoning history for a document",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def get_document_reasoning_history_endpoint(
    document_id: UUID,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReasoningListResponse:
    """List paginated AI reasoning history linked to a document."""
    return list_document_reasoning_history(db, str(document_id), offset=offset, limit=limit)


@router.get(
    "/{reasoning_id}/explanation",
    response_model=ReasoningExplanationResponse,
    summary="Get grounded explanation and evidence references for a reasoning run",
    responses={404: {"model": ErrorResponse, "description": "Reasoning record not found"}},
)
def get_reasoning_explanation_endpoint(
    reasoning_id: UUID,
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReasoningExplanationResponse:
    """Retrieve the structured explanation and cited evidence for an AI reasoning run."""
    return get_reasoning_explanation(db, str(reasoning_id))


@router.get(
    "/{reasoning_id}",
    response_model=ReasoningRecordResponse,
    summary="Get persisted AI reasoning run",
    responses={404: {"model": ErrorResponse, "description": "Reasoning record not found"}},
)
def get_reasoning_endpoint(
    reasoning_id: UUID,
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReasoningRecordResponse:
    """Retrieve a persisted AI reasoning run by ID."""
    return get_reasoning_detail(db, str(reasoning_id))
