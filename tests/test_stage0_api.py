"""Stage 0 tests for FastAPI initialization, health endpoint, and error handlers."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.exceptions import DocumentIngestionError
from app.main import create_app


def test_health_endpoint_returns_200_in_deterministic_mode(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["app_name"] == "TruthGuard"
    assert body["execution_mode"] == "deterministic"
    assert body["execution_mode_label"] == "Deterministic test mode"
    assert body["llm_model"] == "rule-based-deterministic"
    assert "llm_api_key" not in str(body).lower()


def test_health_endpoint_live_mode_does_not_leak_api_key(tmp_path: Path) -> None:
    secret_value = "sk-super-secret-do-not-expose"
    settings = Settings(
        APP_ENV="testing",
        LLM_MODE="live",
        LLM_BASE_URL="http://localhost:11434/v1",
        LLM_MODEL="qwen3:8b",
        LLM_API_KEY=secret_value,
        UPLOAD_DIR=tmp_path / "uploads",
        PROCESSED_DIR=tmp_path / "processed",
        CHROMA_PERSIST_DIR=tmp_path / "chroma",
        GRAPH_PERSIST_PATH=tmp_path / "processed" / "graph.json",
    )
    app = create_app(settings)
    with TestClient(app) as test_client:
        response = test_client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["execution_mode"] == "live"
    assert body["execution_mode_label"] == "Live LLM"
    assert body["llm_model"] == "qwen3:8b"
    assert secret_value not in response.text


def test_centralized_domain_error_handler(test_settings: Settings) -> None:
    app = create_app(test_settings)

    @app.get("/_test_domain_error")
    def trigger_error() -> None:
        raise DocumentIngestionError("Corrupted PDF header", details={"filename": "bad.pdf"})

    with TestClient(app) as test_client:
        response = test_client.get("/_test_domain_error")
    assert response.status_code == 400
    body = response.json()
    assert body["error_code"] == "DOCUMENT_INGESTION_ERROR"
    assert body["message"] == "Corrupted PDF header"
    assert body["details"]["filename"] == "bad.pdf"
