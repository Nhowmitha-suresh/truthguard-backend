"""FastAPI application entry point for TruthGuard."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.amendments import router as amendments_router
from app.api.claims import router as claims_router
from app.api.documents import router as documents_router
from app.api.evidence import router as evidence_router
from app.api.graph import router as graph_router
from app.api.health import router as health_router
from app.api.relationships import router as relationships_router
from app.api.verification import router as verification_router
from app.config import Settings, get_settings
from app.exceptions import register_exception_handlers
from app.logging_config import configure_logging, get_logger


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize logging and required storage directories on startup."""
    settings: Settings = app.state.settings
    configure_logging(settings.LOG_LEVEL)
    settings.ensure_directories()
    logger = get_logger(__name__)
    logger.info(
        "truthguard_startup",
        version=__version__,
        environment=settings.APP_ENV,
        execution_mode=settings.execution_mode.display_label,
    )
    yield
    logger.info("truthguard_shutdown")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()

    app = FastAPI(
        title="TruthGuard API",
        description=(
            "Agentic AI-powered cross-document verification and evidence intelligence platform."
        ),
        version=__version__,
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(documents_router, prefix="/api/v1/documents")
    app.include_router(evidence_router)
    app.include_router(claims_router)
    app.include_router(amendments_router)
    app.include_router(relationships_router)
    app.include_router(graph_router)
    app.include_router(verification_router)
    # Preserve Stage 1 /api/documents/* path without duplicating routes or Swagger noise.
    app.include_router(documents_router, prefix="/api/documents", include_in_schema=False)

    return app


app = create_app()
