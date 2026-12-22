"""Evidence retrieval API routes for TruthGuard."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.enums import EvidenceCategory
from app.schemas.evidence import EvidenceListResponse, EvidenceSchema
from app.schemas.verification import ErrorResponse
from app.security.auth import AuthenticatedUser, get_current_user
from app.services.document_access import assert_document_access, get_accessible_document_ids
from app.services.evidence_management import get_evidence_detail, list_evidence_paginated

router = APIRouter(prefix="/api/v1/evidence", tags=["evidence"])


@router.get(
    "",
    response_model=EvidenceListResponse,
    summary="List evidence records",
    description=(
        "Return a paginated list of extracted evidence records with optional category, "
        "document, and version filtering."
    ),
)
def list_evidence_endpoint(
    offset: int = Query(default=0, ge=0, description="Number of evidence records to skip."),
    limit: int = Query(default=20, ge=1, le=100, description="Maximum records per page (1-100)."),
    category: EvidenceCategory | None = Query(
        default=None, description="Filter by evidence category."
    ),
    document_id: UUID | None = Query(default=None, description="Filter by source document UUID."),
    version_id: UUID | None = Query(default=None, description="Filter by source version UUID."),
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EvidenceListResponse:
    """List persisted evidence records."""
    if document_id is not None:
        assert_document_access(db, user, str(document_id))
    allowed = get_accessible_document_ids(db, user)
    if allowed is not None and document_id is None:
        if not allowed:
            return EvidenceListResponse(items=[], total=0, offset=offset, limit=limit)
        full = list_evidence_paginated(
            db,
            offset=0,
            limit=100,
            category=category,
            document_id=None,
            version_id=str(version_id) if version_id is not None else None,
        )
        filtered = [e for e in full.items if str(e.document_id) in allowed]
        return EvidenceListResponse(
            items=filtered[offset : offset + limit],
            total=len(filtered),
            offset=offset,
            limit=limit,
        )
    return list_evidence_paginated(
        db,
        offset=offset,
        limit=limit,
        category=category,
        document_id=str(document_id) if document_id is not None else None,
        version_id=str(version_id) if version_id is not None else None,
    )


@router.get(
    "/{evidence_id}",
    response_model=EvidenceSchema,
    summary="Get evidence details",
    responses={404: {"model": ErrorResponse, "description": "Evidence record not found"}},
)
def get_evidence_endpoint(
    evidence_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EvidenceSchema:
    """Retrieve a single persisted evidence record with full source provenance."""
    detail = get_evidence_detail(db, str(evidence_id))
    assert_document_access(db, user, str(detail.document_id))
    return detail
