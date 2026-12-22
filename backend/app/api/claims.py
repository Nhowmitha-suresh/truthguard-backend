"""Claims retrieval API routes for TruthGuard."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.claims import (
    ClaimCompareRequest,
    ClaimCompareResponse,
    ClaimListResponse,
    ExtractedClaimResponse,
)
from app.schemas.enums import ClaimType, UserRole
from app.schemas.verification import ErrorResponse
from app.security.auth import AuthenticatedUser, get_current_user, require_roles
from app.services.claim_comparison import compare_claims_request
from app.services.claim_extraction import get_claim_detail, list_claims_paginated
from app.services.document_access import assert_document_access, get_accessible_document_ids

router = APIRouter(prefix="/api/v1/claims", tags=["claims"])


@router.get(
    "",
    response_model=ClaimListResponse,
    summary="List extracted claims",
    description=(
        "Return a paginated list of extracted claims with optional filtering by document, "
        "evidence, claim type, or linked entity name."
    ),
)
def list_claims_endpoint(
    offset: int = Query(default=0, ge=0, description="Number of claims to skip."),
    limit: int = Query(default=20, ge=1, le=100, description="Maximum claims per page (1-100)."),
    document_id: UUID | None = Query(default=None, description="Filter by source document UUID."),
    evidence_id: UUID | None = Query(default=None, description="Filter by source evidence UUID."),
    claim_type: ClaimType | None = Query(default=None, description="Filter by claim type."),
    entity: str | None = Query(
        default=None, max_length=255, description="Filter by linked entity name substring."
    ),
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ClaimListResponse:
    """List persisted claims."""
    if document_id is not None:
        assert_document_access(db, user, str(document_id))
    allowed = get_accessible_document_ids(db, user)
    if allowed is not None and document_id is None:
        if not allowed:
            return ClaimListResponse(items=[], total=0, offset=offset, limit=limit)
        full = list_claims_paginated(
            db,
            offset=0,
            limit=100,
            document_id=None,
            evidence_id=str(evidence_id) if evidence_id is not None else None,
            claim_type=claim_type,
            entity=entity,
        )
        filtered = [c for c in full.items if str(c.document_id) in allowed]
        return ClaimListResponse(
            items=filtered[offset : offset + limit],
            total=len(filtered),
            offset=offset,
            limit=limit,
        )
    return list_claims_paginated(
        db,
        offset=offset,
        limit=limit,
        document_id=str(document_id) if document_id is not None else None,
        evidence_id=str(evidence_id) if evidence_id is not None else None,
        claim_type=claim_type,
        entity=entity,
    )


@router.get(
    "/{claim_id}",
    response_model=ExtractedClaimResponse,
    summary="Get claim details",
    responses={404: {"model": ErrorResponse, "description": "Claim not found"}},
)
def get_claim_endpoint(
    claim_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ExtractedClaimResponse:
    """Retrieve a single extracted claim with normalized values and linked entities."""
    detail = get_claim_detail(db, str(claim_id))
    assert_document_access(db, user, str(detail.document_id))
    return detail


@router.post(
    "/compare",
    response_model=ClaimCompareResponse,
    summary="Compare selected claims deterministically across documents",
    responses={
        404: {"model": ErrorResponse, "description": "Referenced claim not found"},
        422: {"model": ErrorResponse, "description": "Invalid claim comparison request"},
    },
)
def compare_claims_endpoint(
    payload: ClaimCompareRequest,
    _user: AuthenticatedUser = Depends(
        require_roles(UserRole.ANALYST, UserRole.REVIEWER, UserRole.ADMIN)
    ),
    db: Session = Depends(get_db),
) -> ClaimCompareResponse:
    """Run deterministic provenance-backed pairwise cross-document claim comparison."""
    return compare_claims_request(
        db,
        [str(cid) for cid in payload.claim_ids],
        as_of_date=payload.as_of_date,
    )
