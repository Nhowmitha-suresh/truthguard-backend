"""Centralized configuration for TruthGuard loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator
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

    def ensure_directories(self) -> None:
        """Create configured storage directories if absent."""
        self.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        self.PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
        self.CHROMA_PERSIST_DIR.mkdir(parents=True, exist_ok=True)
        self.GRAPH_PERSIST_PATH.parent.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
