"""Human Review Queue and overlay decision API routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.enums import ReviewStatus, UserRole, VerificationDecision
from app.schemas.review import (
    HumanReviewAssignRequest,
    HumanReviewCaseSchema,
    HumanReviewCreateRequest,
    HumanReviewDecisionRequest,
    HumanReviewListResponse,
)
from app.schemas.verification import ErrorResponse
from app.security.auth import AuthenticatedUser, require_roles
from app.security.rate_limit import resolve_client_ip
from app.services.human_review import (
    assign_review_case,
    ensure_review_case_for_verification,
    get_review_case_detail,
    list_review_cases_paginated,
    submit_review_decision,
)

router = APIRouter(prefix="/api/v1/reviews", tags=["reviews"])


@router.get(
    "",
    response_model=HumanReviewListResponse,
    summary="List human review queue cases",
)
def list_reviews_endpoint(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    status: ReviewStatus | None = Query(default=None),
    ai_recommendation: VerificationDecision | None = Query(default=None),
    _user: AuthenticatedUser = Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> HumanReviewListResponse:
    """List paginated human review cases filterable by status and AI decision."""
    return list_review_cases_paginated(
        db,
        offset=offset,
        limit=limit,
        status=status,
        ai_recommendation=ai_recommendation,
    )


@router.post(
    "",
    response_model=HumanReviewCaseSchema,
    summary="Enqueue a verification run for human review",
    responses={404: {"model": ErrorResponse, "description": "Verification not found"}},
)
def enqueue_review_endpoint(
    payload: HumanReviewCreateRequest,
    user: AuthenticatedUser = Depends(
        require_roles(UserRole.ANALYST, UserRole.REVIEWER, UserRole.ADMIN)
    ),
    db: Session = Depends(get_db),
) -> HumanReviewCaseSchema:
    """Create or return an existing HumanReviewCase linked to a verification run."""
    return ensure_review_case_for_verification(
        db,
        payload.verification_id,
        reasoning_id=payload.reasoning_id,
        actor=user.username,
    )


@router.get(
    "/{review_id}",
    response_model=HumanReviewCaseSchema,
    summary="Get human review case detail",
    responses={404: {"model": ErrorResponse, "description": "Review case not found"}},
)
def get_review_endpoint(
    review_id: UUID,
    _user: AuthenticatedUser = Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> HumanReviewCaseSchema:
    """Retrieve a single HumanReviewCase preserving AI decision separately from human overlay."""
    return get_review_case_detail(db, str(review_id))


@router.post(
    "/{review_id}/assign",
    response_model=HumanReviewCaseSchema,
    summary="Assign a human review case to an authorized reviewer (Admin only)",
    responses={404: {"model": ErrorResponse, "description": "Review case or reviewer not found"}},
)
def assign_review_endpoint(
    request: Request,
    review_id: UUID,
    payload: HumanReviewAssignRequest,
    admin: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> HumanReviewCaseSchema:
    """Assign a pending review case to an ADMIN or REVIEWER and mark IN_REVIEW."""
    return assign_review_case(
        db,
        str(review_id),
        str(payload.reviewer_user_id),
        admin_actor=admin.username,
        actor_role=admin.role.value,
        request_id=getattr(request.state, "request_id", None),
        ip_address=resolve_client_ip(request),
    )


@router.post(
    "/{review_id}/decision",
    response_model=HumanReviewCaseSchema,
    summary="Submit human reviewer overlay decision with mandatory explanation",
    responses={
        404: {"model": ErrorResponse, "description": "Review case not found"},
        409: {"model": ErrorResponse, "description": "Review case already completed"},
    },
)
def submit_review_decision_endpoint(
    request: Request,
    review_id: UUID,
    payload: HumanReviewDecisionRequest,
    reviewer: AuthenticatedUser = Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> HumanReviewCaseSchema:
    """Persist human overlay decision and record an append-only AuditEvent."""
    actor = reviewer.username if not reviewer.is_anonymous else payload.reviewer_id
    return submit_review_decision(
        db,
        str(review_id),
        payload,
        reviewer_actor=actor,
        actor_role=reviewer.role.value,
        request_id=getattr(request.state, "request_id", None),
        ip_address=resolve_client_ip(request),
    )
