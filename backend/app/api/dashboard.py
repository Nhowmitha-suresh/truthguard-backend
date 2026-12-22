"""Dashboard aggregates, global search, runtime settings, readiness, and metrics routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.health import get_app_settings
from app.config import Settings
from app.database.session import get_db
from app.schemas.platform import (
    DashboardSummaryResponse,
    GlobalSearchResponse,
    PersistenceIntegrityResponse,
    PublicRuntimeSettingsResponse,
    ReadinessResponse,
)
from app.security.auth import AuthenticatedUser, get_current_user
from app.services.dashboard import (
    get_dashboard_summary,
    get_public_runtime_settings,
    get_readiness_status,
)
from app.services.dashboard_roles import get_role_dashboard_overview
from app.services.document_access import get_accessible_document_ids
from app.services.persistence_integrity import inspect_persistence_integrity
from app.services.search import search_platform

router = APIRouter(tags=["platform"])


@router.get(
    "/api/v1/dashboard/summary",
    response_model=DashboardSummaryResponse,
    summary="Get real SQL-backed executive dashboard metrics and activity feeds",
)
def dashboard_summary_endpoint(
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> DashboardSummaryResponse:
    """Return live aggregate metrics computed strictly from persisted database records."""
    return get_dashboard_summary(db, settings)


@router.get(
    "/api/v1/dashboard/role-overview",
    summary="Get role-specific dashboard metrics scoped to the authenticated user",
)
def role_dashboard_overview_endpoint(
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return real SQL-backed dashboard data adapted to ADMIN, MANAGER/REVIEWER, or EMPLOYEE."""
    return get_role_dashboard_overview(db, user)


@router.get(
    "/api/v1/search",
    response_model=GlobalSearchResponse,
    summary="Unified search across documents, evidence, claims, amendments, and verifications",
)
def global_search_endpoint(
    q: str = Query(..., min_length=1, max_length=255),
    limit: int = Query(default=25, ge=1, le=100),
    types: str | None = Query(
        default=None,
        description=(
            "Optional comma-separated subset: document,evidence,claim,amendment,verification"
        ),
    ),
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GlobalSearchResponse:
    """Search persisted TruthGuard intelligence entities."""
    parsed_types = [t.strip() for t in types.split(",") if t.strip()] if types else None
    allowed = get_accessible_document_ids(db, user)
    return search_platform(
        db,
        query=q,
        limit=limit,
        types=parsed_types,
        allowed_doc_ids=allowed,
    )


@router.get(
    "/api/v1/settings",
    response_model=PublicRuntimeSettingsResponse,
    summary="Inspect non-secret runtime configuration and execution mode",
)
def runtime_settings_endpoint(
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> PublicRuntimeSettingsResponse:
    """Return non-secret public configuration values."""
    return get_public_runtime_settings(settings)


@router.get(
    "/api/v1/health/ready",
    response_model=ReadinessResponse,
    summary="Readiness check verifying DB connectivity and storage readiness",
)
def readiness_endpoint(
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
):
    """Return component readiness report (HTTP 503 if unhealthy)."""
    result = get_readiness_status(db, settings)
    if not result.ready:
        return JSONResponse(status_code=503, content=result.model_dump(mode="json"))
    return result


@router.get(
    "/api/v1/health/integrity",
    response_model=PersistenceIntegrityResponse,
    summary="Audit consistency across SQLite, uploads, ChromaDB, and Knowledge Graph",
)
def persistence_integrity_endpoint(
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> PersistenceIntegrityResponse:
    """Return non-destructive integrity diagnostics across all persistence stores."""
    return inspect_persistence_integrity(db, settings)


@router.get(
    "/metrics",
    summary="Operational service request counters and latency metrics",
)
def metrics_endpoint(request: Request) -> dict[str, object]:
    """Return sanitized in-process HTTP metrics without exposing PII or secrets."""
    registry = getattr(request.app.state, "metrics", None)
    if registry is None:
        return {"total_requests": 0, "error_5xx_responses": 0, "avg_latency_ms": 0.0}
    return registry.snapshot()
