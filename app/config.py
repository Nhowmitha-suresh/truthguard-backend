"""Centralized configuration for TruthGuard loaded from environment variables."""

from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, PrivateAttr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.schemas.enums import ExecutionMode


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
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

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

    # LLM configuration (Qwen3 OpenAI-compatible or Deterministic test mode)
    LLM_MODE: Literal["deterministic", "live"] = "deterministic"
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
    def validate_production_secrets(self) -> Settings:
        if self.APP_ENV == "production":
            if len(self.AUTH_SECRET_KEY.strip()) < 32:
                raise ValueError(
                    "AUTH_SECRET_KEY must be set to at least 32 characters in production."
                )
        return self

    @field_validator("LLM_BASE_URL")
    @classmethod
    def normalize_base_url(cls, v: str) -> str:
        return v.strip().rstrip("/")

    @property
    def execution_mode(self) -> ExecutionMode:
        return ExecutionMode.LIVE_LLM if self.LLM_MODE == "live" else ExecutionMode.DETERMINISTIC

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
