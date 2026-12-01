"""Validated semantic and legal DocumentRelationship API routes for TruthGuard."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.enums import GraphEdgeType
from app.schemas.graph import (
    DocumentRelationshipCreate,
    DocumentRelationshipResponse,
    RelationshipListResponse,
)
from app.schemas.verification import ErrorResponse
from app.services.relationship_validation import (
    get_relationship_detail,
    list_relationships_paginated,
    validate_and_create_relationship,
)

router = APIRouter(prefix="/api/v1/relationships", tags=["relationships"])


@router.post(
    "",
    response_model=DocumentRelationshipResponse,
    summary="Validate and create an evidence-backed document relationship",
    responses={
        404: {"model": ErrorResponse, "description": "Referenced resource not found"},
        422: {"model": ErrorResponse, "description": "Invalid provenance or relationship"},
    },
)
def create_relationship_endpoint(
    payload: DocumentRelationshipCreate,
    db: Session = Depends(get_db),
) -> DocumentRelationshipResponse:
    """Deterministically validate provenance/injection rules and persist relationship."""
    return validate_and_create_relationship(db, payload)


@router.get(
    "",
    response_model=RelationshipListResponse,
    summary="List validated document relationships",
)
def list_relationships_endpoint(
    offset: int = Query(default=0, ge=0, description="Number of relationships to skip."),
    limit: int = Query(default=20, ge=1, le=100, description="Maximum items per page (1-100)."),
    relationship_type: GraphEdgeType | None = Query(
        default=None, description="Filter by semantic relationship type."
    ),
    document_id: UUID | None = Query(
        default=None, description="Filter relationships involving a document UUID."
    ),
    claim_id: UUID | None = Query(
        default=None, description="Filter relationships involving a claim UUID."
    ),
    db: Session = Depends(get_db),
) -> RelationshipListResponse:
    """List validated persisted document/claim relationships."""
    return list_relationships_paginated(
        db,
        offset=offset,
        limit=limit,
        relationship_type=relationship_type,
        document_id=str(document_id) if document_id is not None else None,
        claim_id=str(claim_id) if claim_id is not None else None,
    )


@router.get(
    "/{relationship_id}",
    response_model=DocumentRelationshipResponse,
    summary="Get relationship details",
    responses={404: {"model": ErrorResponse, "description": "Relationship not found"}},
)
def get_relationship_endpoint(
    relationship_id: UUID,
    db: Session = Depends(get_db),
) -> DocumentRelationshipResponse:
    """Retrieve a single validated DocumentRelationship by ID."""
    return get_relationship_detail(db, str(relationship_id))
