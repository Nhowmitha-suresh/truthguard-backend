"""Amendment retrieval and deterministic temporal policy resolution API routes."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.amendments import (
    AmendmentListResponse,
    AmendmentRecordSchema,
    DocumentAmendmentLineageResponse,
    EffectiveClauseState,
    TemporalResolutionRequest,
    TemporalResolutionResult,
    TemporalValidityAssessment,
)
from app.schemas.enums import UserRole
from app.schemas.verification import ErrorResponse
from app.security.auth import AuthenticatedUser, get_current_user, require_roles
from app.services.temporal_reasoning import (
    evaluate_claim_temporal_validity,
    get_amendment_detail,
    get_document_amendment_lineage,
    list_amendments_paginated,
    resolve_clause_state,
    resolve_temporal_policy,
)

router = APIRouter(prefix="/api/v1/amendments", tags=["amendments"])


@router.get(
    "",
    response_model=AmendmentListResponse,
    summary="List extracted amendment records",
    description=(
        "Return paginated amendment records, preserving unresolved/flagged amendments "
        "alongside validated amendments."
    ),
)
def list_amendments_endpoint(
    offset: int = Query(default=0, ge=0, description="Number of amendments to skip."),
    limit: int = Query(default=20, ge=1, le=100, description="Maximum items per page (1-100)."),
    target_document_id: UUID | None = Query(
        default=None, description="Filter by resolved target document UUID."
    ),
    amendment_document_id: UUID | None = Query(
        default=None, description="Filter by source amendment document UUID."
    ),
    target_clause: str | None = Query(
        default=None, max_length=100, description="Filter by target clause ID."
    ),
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AmendmentListResponse:
    """List extracted and flagged amendments."""
    return list_amendments_paginated(
        db,
        offset=offset,
        limit=limit,
        target_document_id=str(target_document_id) if target_document_id is not None else None,
        amendment_document_id=(
            str(amendment_document_id) if amendment_document_id is not None else None
        ),
        target_clause=target_clause,
    )


@router.post(
    "/resolve",
    response_model=TemporalResolutionResult,
    summary="Resolve amendment lineage and effective policy state as of a date",
    responses={404: {"model": ErrorResponse, "description": "Target document not found"}},
)
def resolve_temporal_policy_endpoint(
    payload: TemporalResolutionRequest,
    clause_id: str | None = Query(
        default=None, max_length=100, description="Optional target clause constraint."
    ),
    _user: AuthenticatedUser = Depends(
        require_roles(UserRole.ANALYST, UserRole.REVIEWER, UserRole.ADMIN)
    ),
    db: Session = Depends(get_db),
) -> TemporalResolutionResult:
    """Resolve effective policy value and full lineage on as_of_date."""
    return resolve_temporal_policy(db, payload, clause_id=clause_id)


@router.get(
    "/clauses/{document_id}/{clause_id}",
    response_model=EffectiveClauseState,
    summary="Resolve effective state for a specific document clause",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def resolve_clause_state_endpoint(
    document_id: UUID,
    clause_id: str,
    as_of_date: date = Query(..., description="Evaluation date (ISO YYYY-MM-DD)."),
    entity: str | None = Query(default=None, max_length=255),
    attribute: str | None = Query(default=None, max_length=255),
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EffectiveClauseState:
    """Resolve a specific clause's effective state as of a given date."""
    return resolve_clause_state(
        db,
        target_document_id=str(document_id),
        clause_id=clause_id,
        as_of_date=as_of_date,
        entity=entity,
        attribute=attribute,
    )


@router.get(
    "/claims/{claim_id}/validity",
    response_model=TemporalValidityAssessment,
    summary="Evaluate temporal validity of a claim on a specific date",
    responses={404: {"model": ErrorResponse, "description": "Claim not found"}},
)
def evaluate_claim_validity_endpoint(
    claim_id: UUID,
    as_of_date: date = Query(..., description="Evaluation date (ISO YYYY-MM-DD)."),
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TemporalValidityAssessment:
    """Assess whether a persisted claim is active, superseded, or unresolved on as_of_date."""
    return evaluate_claim_temporal_validity(db, str(claim_id), as_of_date)


@router.get(
    "/documents/{document_id}/lineage",
    response_model=DocumentAmendmentLineageResponse,
    summary="Get chronological document-level amendment lineage",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def get_document_amendment_lineage_endpoint(
    document_id: UUID,
    as_of_date: date | None = Query(
        default=None, description="Optional evaluation date (ISO YYYY-MM-DD)."
    ),
    clause_id: str | None = Query(
        default=None, max_length=100, description="Optional target clause ID filter."
    ),
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentAmendmentLineageResponse:
    """Return chronological amendment and relationship history for a document across clauses."""
    return get_document_amendment_lineage(
        db,
        str(document_id),
        as_of_date=as_of_date,
        clause_id=clause_id,
    )


@router.get(
    "/{amendment_id}",
    response_model=AmendmentRecordSchema,
    summary="Get amendment record details",
    responses={404: {"model": ErrorResponse, "description": "Amendment record not found"}},
)
def get_amendment_endpoint(
    amendment_id: UUID,
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AmendmentRecordSchema:
    """Retrieve a single extracted AmendmentRecord by ID."""
    return get_amendment_detail(db, str(amendment_id))
