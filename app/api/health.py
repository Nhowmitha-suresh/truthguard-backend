"""Health check endpoint."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request

from app import __version__
from app.config import Settings, get_settings
from app.schemas.verification import HealthResponse
from app.services.vector_store import get_embedding_health

router = APIRouter(tags=["health"])


def get_app_settings(request: Request) -> Settings:
    """Resolve Settings from app.state if injected, falling back to cached env settings."""
    app_settings = getattr(request.app.state, "settings", None)
    if isinstance(app_settings, Settings):
        return app_settings
    return get_settings()


@router.get("/health", response_model=HealthResponse, summary="Service health check")
def health_check(settings: Settings = Depends(get_app_settings)) -> HealthResponse:
    """Return core app health plus explicit vector embedding service readiness."""
    mode = settings.execution_mode
    vec_health = get_embedding_health(settings)
    return HealthResponse(
        status="ok",
        app_name=settings.APP_NAME,
        version=__version__,
        environment=settings.APP_ENV,
        execution_mode=mode,
        execution_mode_label=mode.display_label,
        llm_model=settings.active_llm_model if mode.value == "live" else "rule-based-deterministic",
        embedding_model=settings.EMBEDDING_MODEL,
        embedding_status=vec_health["embedding_status"],
        embedding_error=vec_health["embedding_error"],
        vector_service_healthy=bool(vec_health["vector_service_healthy"]),
        timestamp=datetime.now(UTC),
    )
