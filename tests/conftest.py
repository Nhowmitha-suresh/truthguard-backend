"""Shared pytest fixtures for Stage 0 foundation tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    """Return isolated deterministic Settings writing into a temp directory."""
    return Settings(
        APP_ENV="testing",
        DATABASE_URL=f"sqlite:///{tmp_path / 'test.db'}",
        CHROMA_PERSIST_DIR=tmp_path / "chroma",
        GRAPH_PERSIST_PATH=tmp_path / "processed" / "graph.json",
        UPLOAD_DIR=tmp_path / "uploads",
        PROCESSED_DIR=tmp_path / "processed",
        LLM_MODE="deterministic",
        LLM_API_KEY="",
    )


@pytest.fixture
def client(test_settings: Settings) -> TestClient:
    """Return an HTTPX-backed FastAPI TestClient using isolated test settings."""
    app = create_app(test_settings)
    with TestClient(app) as test_client:
        yield test_client
