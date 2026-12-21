"""Validated semantic and legal DocumentRelationship API routes for TruthGuard."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.health import get_app_settings
from app.config import Settings
from app.database.session import get_db
from app.schemas.enums import GraphEdgeType, UserRole
from app.schemas.graph import (
    DocumentRelationshipCreate,
    DocumentRelationshipResponse,
    RelationshipListResponse,
)
from app.schemas.verification import ErrorResponse
from app.security.auth import AuthenticatedUser, get_current_user, require_roles
from app.services.cross_document_analysis import analyze_and_persist_document_relationships
from app.services.knowledge_graph import rebuild_and_persist_graph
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
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> DocumentRelationshipResponse:
    """Deterministically validate provenance/injection rules and persist relationship."""
    return validate_and_create_relationship(db, payload)


@router.post(
    "/analyze",
    response_model=RelationshipListResponse,
    summary="Analyze cross-document claim relationships and refresh knowledge graph",
)
def analyze_relationships_endpoint(
    document_id: UUID | None = Query(
        default=None, description="Optional document UUID to scope analysis."
    ),
    as_of_date: date | None = Query(
        default=None, description="Optional evaluation date for temporal checks."
    ),
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> RelationshipListResponse:
    """Detect and persist cross-document relationships from claims and rebuild graph cache."""
    doc_str = str(document_id) if document_id is not None else None
    analyze_and_persist_document_relationships(
        db,
        document_id=doc_str,
        as_of_date=as_of_date,
    )
    rebuild_and_persist_graph(db, settings.GRAPH_PERSIST_PATH)
    return list_relationships_paginated(db, offset=0, limit=100, document_id=doc_str)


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
    _user: AuthenticatedUser = Depends(get_current_user),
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
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentRelationshipResponse:
    """Retrieve a single validated DocumentRelationship by ID."""
    return get_relationship_detail(db, str(relationship_id))
