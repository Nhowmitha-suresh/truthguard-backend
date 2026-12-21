"""FastAPI application entry point for TruthGuard."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.ai_lab import router as ai_lab_router
from app.api.amendments import router as amendments_router
from app.api.audit import router as audit_router
from app.api.auth import router as auth_router
from app.api.claims import router as claims_router
from app.api.dashboard import router as dashboard_router
from app.api.documents import router as documents_router
from app.api.evidence import router as evidence_router
from app.api.graph import router as graph_router
from app.api.health import router as health_router
from app.api.llm import router as llm_router
from app.api.reasoning import router as reasoning_router
from app.api.relationships import router as relationships_router
from app.api.reports import router as reports_router
from app.api.reviews import router as reviews_router
from app.api.temp_sessions import router as temp_sessions_router
from app.api.users import router as users_router
from app.api.verification import router as verification_router
from app.api.workflows import router as workflows_router
from app.config import Settings, get_settings
from app.database.session import (
    SessionLocal,
    create_engine_for_url,
    create_session_factory,
)
from app.exceptions import register_exception_handlers
from app.logging_config import configure_logging, get_logger
from app.security.middleware import attach_security_and_observability_middleware
from app.services.vector_store import (
    reconcile_pending_embeddings,
    shutdown_embedding_worker,
    warmup_embedder_async,
)
from app.services.workflow_engine import (
    WorkflowManager,
    build_default_session_resolver,
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize logging, DB session factory, durable workflow worker, and storage on startup."""
    settings: Settings = app.state.settings
    configure_logging(settings.LOG_LEVEL)
    settings.ensure_directories()

    default_url = get_settings().DATABASE_URL
    if settings.DATABASE_URL == default_url:
        app.state.session_factory = SessionLocal
    else:
        custom_engine = create_engine_for_url(settings.DATABASE_URL)
        app.state.custom_engine = custom_engine
        app.state.session_factory = create_session_factory(custom_engine)

    workflow_manager = WorkflowManager(settings, build_default_session_resolver(app))
    app.state.workflow_manager = workflow_manager
    recovered = workflow_manager.recover_on_startup()
    if settings.APP_ENV != "testing":
        warmup_embedder_async(settings.EMBEDDING_MODEL)
        with app.state.session_factory() as init_db:
            reconcile_pending_embeddings(init_db, app.state.session_factory, settings)

    logger = get_logger(__name__)
    db_path = settings.resolved_database_path()
    logger.info(
        "truthguard_startup",
        version=__version__,
        environment=settings.APP_ENV,
        execution_mode=settings.execution_mode.display_label,
        auth_required=settings.is_auth_required,
        database_path=str(db_path) if db_path else "non-file-sqlite-or-external",
        upload_dir=str(settings.UPLOAD_DIR),
        chroma_dir=str(settings.CHROMA_PERSIST_DIR),
        graph_path=str(settings.GRAPH_PERSIST_PATH),
        ai_lab_dir=str(settings.AI_LAB_DIR),
        recovered_workflows=recovered,
    )
    yield
    shutdown_embedding_worker(wait=True)
    workflow_manager.shutdown(wait=True)
    custom_engine_ref = getattr(app.state, "custom_engine", None)
    if custom_engine_ref is not None:
        custom_engine_ref.dispose()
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

    attach_security_and_observability_middleware(app, resolved_settings)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(llm_router)
    app.include_router(dashboard_router)
    app.include_router(auth_router)
    app.include_router(users_router)
    app.include_router(documents_router, prefix="/api/v1/documents")
    app.include_router(evidence_router)
    app.include_router(claims_router)
    app.include_router(amendments_router)
    app.include_router(relationships_router)
    app.include_router(graph_router)
    app.include_router(verification_router)
    app.include_router(reasoning_router)
    app.include_router(ai_lab_router)
    app.include_router(temp_sessions_router)
    app.include_router(workflows_router)
    app.include_router(reviews_router)
    app.include_router(reports_router)
    app.include_router(audit_router)
    # Preserve Stage 1 /api/documents/* path without duplicating routes or Swagger noise.
    app.include_router(documents_router, prefix="/api/documents", include_in_schema=False)

    return app


app = create_app()
