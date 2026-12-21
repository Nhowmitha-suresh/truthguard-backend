"""Centralized configuration for TruthGuard loaded from environment variables."""

from __future__ import annotations
import secrets
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, PrivateAttr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from sqlalchemy.engine import make_url
from app.schemas.enums import ExecutionMode
BACKEND_ROOT = Path(__file__).resolve().parents[1]

class RetrievalWeights(BaseModel):
    """Configurable ranking weights for Hybrid Graph RAG (signals only, never truth scores)."""

    semantic: float = Field(default=0.40, ge=0.0, le=1.0)
    keyword: float = Field(default=0.20, ge=0.0, le=1.0)
    graph: float = Field(default=0.15, ge=0.0, le=1.0)
    authority: float = Field(default=0.15, ge=0.0, le=1.0)
    temporal: float = Field(default=0.10, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_sum(self) -> RetrievalWeights:
        total = self.semantic + self.keyword + self.graph + self.authority + self.temporal
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"Retrieval weights must sum to 1.0, got {total:.4f}")
        return self


class Settings(BaseSettings):
    """Environment-backed application configuration."""

    model_config = SettingsConfigDict(
        env_file=(str(BACKEND_ROOT / ".env"), str(BACKEND_ROOT.parent / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
      
        """Ignore developer .env when APP_ENV='testing' so test suites remain isolated."""
        init_kwargs = getattr(init_settings, "init_kwargs", {})
        if init_kwargs.get("APP_ENV") == "testing":
            return (init_settings, env_settings, file_secret_settings)
        return (init_settings, env_settings, dotenv_settings, file_secret_settings)

    # Application
    APP_NAME: str = "TruthGuard"
    APP_ENV: Literal["development", "testing", "production"] = "development"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = Field(default=8000, ge=1, le=65535)
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Storage paths
    DATABASE_URL: str = "sqlite:///./data/truthguard.db"
    CHROMA_PERSIST_DIR: Path = Path("./data/chroma")
    GRAPH_PERSIST_PATH: Path = Path("./data/processed/knowledge_graph.json")
    UPLOAD_DIR: Path = Path("./data/uploads")
    PROCESSED_DIR: Path = Path("./data/processed")
    MAX_UPLOAD_SIZE_MB: int = Field(default=25, ge=1, le=500)

    # LLM configuration (Google Gemini Flash, OpenAI-compatible Qwen3, or Deterministic mode)
    LLM_MODE: Literal["deterministic", "live"] = "deterministic"
    LLM_PROVIDER: Literal["auto", "gemini", "openai"] = "auto"
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    LLM_BASE_URL: str = "http://localhost:11434/v1"
    LLM_MODEL: str = "qwen3:8b"
    LLM_API_KEY: str = ""
    LLM_TIMEOUT: float = Field(default=60.0, gt=0.0, le=600.0)
    LLM_MAX_RETRIES: int = Field(default=2, ge=0, le=10)
    LLM_RETRY_BACKOFF_SECONDS: float = Field(default=0.5, ge=0.0, le=30.0)
    LLM_MAX_CONCURRENCY: int = Field(default=4, ge=1, le=64)

    # Reasoning & context budgeting
    REASONING_CONTEXT_TOKEN_BUDGET: int = Field(default=6000, ge=500, le=128000)
    REASONING_MAX_EVIDENCE_ITEMS: int = Field(default=25, ge=1, le=200)

    # Embeddings
    EMBEDDING_MODEL: str = "all-MiniLM-L6-v2"
    EMBEDDING_BATCH_SIZE: int = Field(default=32, ge=1, le=512)
    EMBEDDER_INIT_TIMEOUT_SECONDS: float = Field(default=60.0, gt=0.0, le=300.0)
    DEFER_COLD_EMBEDDING_ON_UPLOAD: bool | None = None

    # Verification & orchestration
    CLASSIFICATION_CONFIDENCE_THRESHOLD: float = Field(default=0.65, ge=0.0, le=1.0)
    MAX_AGENT_ITERATIONS: int = Field(default=3, ge=1, le=10)

    # Hybrid retrieval weights
    RETRIEVAL_WEIGHT_SEMANTIC: float = Field(default=0.40, ge=0.0, le=1.0)
    RETRIEVAL_WEIGHT_KEYWORD: float = Field(default=0.20, ge=0.0, le=1.0)
    RETRIEVAL_WEIGHT_GRAPH: float = Field(default=0.15, ge=0.0, le=1.0)
    RETRIEVAL_WEIGHT_AUTHORITY: float = Field(default=0.15, ge=0.0, le=1.0)
    RETRIEVAL_WEIGHT_TEMPORAL: float = Field(default=0.10, ge=0.0, le=1.0)

    # Durable Workflow Engine
    WORKFLOW_MAX_WORKERS: int = Field(default=4, ge=1, le=32)
    WORKFLOW_DEFAULT_TIMEOUT_SECONDS: int = Field(default=180, ge=5, le=3600)
    WORKFLOW_DEFAULT_MAX_RETRIES: int = Field(default=2, ge=0, le=10)
    WORKFLOW_RETRY_BASE_SECONDS: float = Field(default=0.25, ge=0.0, le=30.0)

    # Storage backend
    STORAGE_BACKEND: Literal["local", "s3"] = "local"
    REPORTS_DIR: Path = Path("./data/processed/reports")
    AI_LAB_DIR: Path = Path("./data/ai_lab")

    # Authentication, RBAC & Session Security
    AUTH_REQUIRED: bool | None = None
    AUTH_SECRET_KEY: str = ""
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=30, ge=5, le=1440)
    REFRESH_TOKEN_EXPIRE_DAYS: int = Field(default=7, ge=1, le=90)
    COOKIE_SECURE: bool | None = None
    ALLOW_PUBLIC_REGISTRATION: bool = True
    MAX_FAILED_LOGIN_ATTEMPTS: int = Field(default=5, ge=1, le=20)
    ACCOUNT_LOCKOUT_MINUTES: int = Field(default=15, ge=1, le=1440)

    # Rate limiting
    RATE_LIMIT_ENABLED: bool | None = None
    RATE_LIMIT_DEFAULT_PER_MINUTE: int = Field(default=240, ge=10, le=10000)
    RATE_LIMIT_AUTH_PER_MINUTE: int = Field(default=20, ge=2, le=500)
    RATE_LIMIT_UPLOAD_PER_MINUTE: int = Field(default=30, ge=2, le=500)
    RATE_LIMIT_AI_PER_MINUTE: int = Field(default=60, ge=2, le=1000)

    _ephemeral_secret: str = PrivateAttr(default_factory=lambda: secrets.token_urlsafe(48))

    @model_validator(mode="after")
    def validate_and_anchor_persistence(self) -> Settings:
        if self.APP_ENV == "production":
            if len(self.AUTH_SECRET_KEY.strip()) < 32:
                raise ValueError(
                    "AUTH_SECRET_KEY must be set to at least 32 characters in production."
                )

        # Anchor relative sqlite URLs and ./data/... directories to BACKEND_ROOT
        # so invocation from repo root or scripts never spawns split DBs.
        url = make_url(self.DATABASE_URL)
        if (
            url.get_backend_name() == "sqlite"
            and url.database
            and url.database != ":memory:"
            and not url.database.startswith(("file:", "/"))
            and not Path(url.database).is_absolute()
        ):
            anchored_db = (BACKEND_ROOT / url.database).resolve()
            self.DATABASE_URL = f"sqlite:///{anchored_db.as_posix()}"

        # Protect live BACKEND_ROOT/data stores whenever temp-directory DB/storage
        # paths are configured by redirecting any storage path that would fall
        # into BACKEND_ROOT/data (default or .env) into the active temp base.
        live_data_dir = (BACKEND_ROOT / "data").resolve()
        temp_root = Path(tempfile.gettempdir()).resolve()
        candidate_roots: list[Path] = []
        db_path = self.resolved_database_path()
        if db_path is not None:
            candidate_roots.append(db_path.parent)
        for field_name in ("UPLOAD_DIR", "PROCESSED_DIR", "CHROMA_PERSIST_DIR", "AI_LAB_DIR"):
            if field_name in self.model_fields_set:
                p = Path(getattr(self, field_name))
                resolved = p.resolve() if p.is_absolute() else (BACKEND_ROOT / p).resolve()
                candidate_roots.append(resolved.parent if resolved.parent != resolved else resolved)
        if "GRAPH_PERSIST_PATH" in self.model_fields_set:
            gp = Path(self.GRAPH_PERSIST_PATH)
            g_resolved = gp.resolve() if gp.is_absolute() else (BACKEND_ROOT / gp).resolve()
            candidate_roots.append(g_resolved.parent)

        isolated_base: Path | None = None
        for cand in candidate_roots:
            if cand.is_relative_to(temp_root):
                isolated_base = cand
                break
        if isolated_base is None and self.APP_ENV == "testing" and db_path is None:
            isolated_base = Path(tempfile.mkdtemp(prefix="truthguard_test_")).resolve()

        storage_subpaths: dict[str, Path] = {
            "CHROMA_PERSIST_DIR": Path("chroma"),
            "GRAPH_PERSIST_PATH": Path("processed/knowledge_graph.json"),
            "UPLOAD_DIR": Path("uploads"),
            "PROCESSED_DIR": Path("processed"),
            "REPORTS_DIR": Path("processed/reports"),
            "AI_LAB_DIR": Path("ai_lab"),
        }
        for field_name, rel_subpath in storage_subpaths.items():
            raw_path: Path = getattr(self, field_name)
            raw_str = str(raw_path)
            resolved_path = (
                raw_path.resolve()
                if (raw_path.is_absolute() or raw_str.startswith("/"))
                else (BACKEND_ROOT / raw_path).resolve()
            )
            if isolated_base is not None and resolved_path.is_relative_to(live_data_dir):
                setattr(self, field_name, (isolated_base / rel_subpath).resolve())
            elif not raw_path.is_absolute() and not raw_str.startswith("/"):
                setattr(self, field_name, resolved_path)

        return self

    def resolved_database_path(self) -> Path | None:
        """Return resolved filesystem path when using file-backed SQLite."""
        url = make_url(self.DATABASE_URL)
        if (
            url.get_backend_name() == "sqlite"
            and url.database
            and url.database != ":memory:"
            and not url.database.startswith("file:")
        ):
            return Path(url.database).resolve()
        return None

    @field_validator("LLM_BASE_URL")
    @classmethod
    def normalize_base_url(cls, v: str) -> str:
        return v.strip().rstrip("/")

    @property
    def execution_mode(self) -> ExecutionMode:
        return ExecutionMode.LIVE_LLM if self.LLM_MODE == "live" else ExecutionMode.DETERMINISTIC

    @property
    def active_llm_model(self) -> str:
        if self.LLM_MODE == "live" and (
            self.LLM_PROVIDER == "gemini"
            or (self.LLM_PROVIDER == "auto" and bool(self.GEMINI_API_KEY.strip()))
        ):
            return self.GEMINI_MODEL
        return self.LLM_MODEL

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def retrieval_weights(self) -> RetrievalWeights:
        return RetrievalWeights(
            semantic=self.RETRIEVAL_WEIGHT_SEMANTIC,
            keyword=self.RETRIEVAL_WEIGHT_KEYWORD,
            graph=self.RETRIEVAL_WEIGHT_GRAPH,
            authority=self.RETRIEVAL_WEIGHT_AUTHORITY,
            temporal=self.RETRIEVAL_WEIGHT_TEMPORAL,
        )

    @property
    def is_auth_required(self) -> bool:
        if self.AUTH_REQUIRED is not None:
            return self.AUTH_REQUIRED
        return self.APP_ENV != "testing"

    @property
    def effective_auth_secret(self) -> str:
        secret = self.AUTH_SECRET_KEY.strip()
        if secret:
            return secret
        return self._ephemeral_secret

    @property
    def is_cookie_secure(self) -> bool:
        if self.COOKIE_SECURE is not None:
            return self.COOKIE_SECURE
        return self.APP_ENV == "production"

    @property
    def is_rate_limit_enabled(self) -> bool:
        if self.RATE_LIMIT_ENABLED is not None:
            return self.RATE_LIMIT_ENABLED
        return self.APP_ENV != "testing"

    @property
    def should_defer_cold_embedding(self) -> bool:
        if self.DEFER_COLD_EMBEDDING_ON_UPLOAD is not None:
            return self.DEFER_COLD_EMBEDDING_ON_UPLOAD
        return self.APP_ENV != "testing"

    def ensure_directories(self) -> None:
        """Create configured storage directories if absent."""
        self.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        self.PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
        self.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        self.AI_LAB_DIR.mkdir(parents=True, exist_ok=True)
        self.CHROMA_PERSIST_DIR.mkdir(parents=True, exist_ok=True)
        self.GRAPH_PERSIST_PATH.parent.mkdir(parents=True, exist_ok=True)

@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()


