"""Evidence-backed NetworkX knowledge graph API routes for TruthGuard."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.health import get_app_settings
from app.config import Settings
from app.database.session import get_db
from app.exceptions import NotFoundError
from app.repositories.documents import get_document_by_id
from app.schemas.enums import GraphEdgeType, GraphNodeType, RelationshipBasis, UserRole
from app.schemas.graph import (
    GraphLineageItem,
    GraphLineageResponse,
    GraphResponseSchema,
)
from app.schemas.verification import ErrorResponse
from app.security.auth import AuthenticatedUser, get_current_user, require_roles
from app.services.dashboard import compute_canonical_counts
from app.services.document_access import (
    assert_document_access,
    filter_graph_for_allowed_documents,
    get_accessible_document_ids,
)
from app.services.knowledge_graph import (
    get_document_subgraph,
    load_or_build_graph,
    rebuild_and_persist_graph,
    to_graph_response,
    trace_amendment_lineage,
)
from app.services.temporal_reasoning import list_unresolved_amendments_for_document

router = APIRouter(prefix="/api/v1/graph", tags=["graph"])


@router.post(
    "/rebuild",
    response_model=GraphResponseSchema,
    summary="Rebuild knowledge graph deterministically from SQLite",
)
def rebuild_graph_endpoint(
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> GraphResponseSchema:
    """Rebuild the entire NetworkX graph from SQLite and update JSON cache."""
    response = rebuild_and_persist_graph(db, settings.GRAPH_PERSIST_PATH)
    return response.model_copy(update={"canonical_counts": compute_canonical_counts(db)})


@router.get(
    "",
    response_model=GraphResponseSchema,
    summary="Retrieve knowledge graph nodes and edges",
)
def get_graph_endpoint(
    node_type: GraphNodeType | None = Query(default=None, description="Filter nodes by type."),
    relationship_type: GraphEdgeType | None = Query(
        default=None, description="Filter edges by relationship type."
    ),
    refresh: bool = Query(
        default=False,
        description="When true, force deterministic rebuild from SQLite before returning.",
    ),
    valid_at: date | None = Query(
        default=None,
        description="Optional valid-time snapshot date (filters nodes/edges active on this date).",
    ),
    transaction_at: datetime | None = Query(
        default=None,
        description=(
            "Optional transaction-time snapshot timestamp "
            "(filters records recorded on or before this timestamp)."
        ),
    ),
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> GraphResponseSchema:
    """Return the knowledge graph from rebuildable cache or SQLite source of truth."""
    graph = load_or_build_graph(db, settings.GRAPH_PERSIST_PATH, refresh=refresh)
    response = to_graph_response(
        graph,
        node_type=node_type,
        relationship_type=relationship_type,
        valid_at=valid_at,
        transaction_at=transaction_at,
    )
    allowed = get_accessible_document_ids(db, user)
    filtered = filter_graph_for_allowed_documents(response, allowed)
    return filtered.model_copy(update={"canonical_counts": compute_canonical_counts(db)})


@router.get(
    "/documents/{document_id}",
    response_model=GraphResponseSchema,
    summary="Get document-centered subgraph",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def get_document_subgraph_endpoint(
    document_id: UUID,
    refresh: bool = Query(
        default=False,
        description="When true, rebuild graph from SQLite before extracting subgraph.",
    ),
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> GraphResponseSchema:
    """Return the local knowledge subgraph centered on a document."""
    assert_document_access(db, user, str(document_id))
    graph = load_or_build_graph(db, settings.GRAPH_PERSIST_PATH, refresh=refresh)
    subgraph = get_document_subgraph(db, graph, str(document_id))
    return filter_graph_for_allowed_documents(subgraph, get_accessible_document_ids(db, user))


@router.get(
    "/lineage/{document_id}",
    response_model=GraphLineageResponse,
    summary="Trace validated amendment lineage for a document or clause",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def get_document_lineage_endpoint(
    document_id: UUID,
    target_clause: str | None = Query(
        default=None, max_length=100, description="Optional target clause ID."
    ),
    refresh: bool = Query(
        default=False,
        description="When true, rebuild graph from SQLite before tracing lineage.",
    ),
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> GraphLineageResponse:
    """Return validated graph amendment lineage alongside flagged unresolved amendments."""
    doc_id_str = str(document_id)
    assert_document_access(db, user, doc_id_str)
    if get_document_by_id(db, doc_id_str) is None:
        raise NotFoundError("Document not found.", details={"document_id": doc_id_str})

    graph = load_or_build_graph(db, settings.GRAPH_PERSIST_PATH, refresh=refresh)
    raw_edges = trace_amendment_lineage(graph, doc_id_str, target_clause=target_clause)
    unresolved = list_unresolved_amendments_for_document(
        db, doc_id_str, target_clause=target_clause
    )
    return GraphLineageResponse(
        document_id=document_id,
        target_clause=target_clause,
        lineage_edges=[
            GraphLineageItem(
                source_node_id=item["source_node_id"],
                source_type=item.get("source_type"),
                source_label=item.get("source_label"),
                relationship_type=GraphEdgeType(item["relationship_type"]),
                relationship_basis=RelationshipBasis(item["relationship_basis"]),
                evidence_reference=item["evidence_reference"],
                metadata=dict(item.get("metadata") or {}),
            )
            for item in raw_edges
        ],
        unresolved_amendments=unresolved,
    )
