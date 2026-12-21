"""Thread-safe in-process operational telemetry for configured LLM providers."""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Any

from app.config import Settings
from app.schemas.enums import ExecutionMode


class _LLMTelemetryStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_provider: str | None = None
        self._last_model: str | None = None
        self._last_success_at: datetime | None = None
        self._last_error_at: datetime | None = None
        self._last_error_message: str | None = None
        self._last_error_category: str | None = None
        self._total_live_calls: int = 0
        self._total_live_errors: int = 0

    def record_success(self, provider: str, model: str) -> None:
        with self._lock:
            self._last_provider = provider
            self._last_model = model
            self._last_success_at = datetime.now(UTC)
            self._last_error_message = None
            self._last_error_category = None
            self._total_live_calls += 1

    def record_failure(
        self,
        provider: str,
        model: str,
        error_message: str,
        error_category: str = "api_error",
    ) -> None:
        with self._lock:
            self._last_provider = provider
            self._last_model = model
            self._last_error_at = datetime.now(UTC)
            self._last_error_message = error_message[:500]
            self._last_error_category = error_category
            self._total_live_calls += 1
            self._total_live_errors += 1

    def snapshot(self, settings: Settings) -> dict[str, Any]:
        mode = settings.execution_mode
        if mode is ExecutionMode.DETERMINISTIC:
            return {
                "active_provider": "deterministic",
                "configured_model": "rule-based-deterministic",
                "execution_mode": mode.value,
                "execution_mode_label": mode.display_label,
                "connection_status": "DETERMINISTIC",
                "api_key_configured": False,
                "last_success_at": None,
                "last_error_at": None,
                "last_error_message": None,
                "last_error_category": None,
                "total_live_calls": 0,
                "total_live_errors": 0,
            }

        use_gemini = settings.LLM_PROVIDER == "gemini" or (
            settings.LLM_PROVIDER == "auto" and bool(settings.GEMINI_API_KEY.strip())
        )
        active_provider = "gemini" if use_gemini else "openai_compatible"
        configured_model = settings.active_llm_model
        api_key_configured = (
            bool(settings.GEMINI_API_KEY.strip())
            if use_gemini
            else bool(settings.LLM_API_KEY.strip() or settings.LLM_BASE_URL.strip())
        )

        with self._lock:
            if self._last_error_message and (
                self._last_success_at is None
                or (
                    self._last_error_at is not None
                    and self._last_error_at >= self._last_success_at
                )
            ):
                conn_status = "ERROR"
            elif self._last_success_at is not None:
                conn_status = "CONNECTED"
            else:
                conn_status = "UNVERIFIED"

            return {
                "active_provider": active_provider,
                "configured_model": configured_model,
                "execution_mode": mode.value,
                "execution_mode_label": mode.display_label,
                "connection_status": conn_status,
                "api_key_configured": api_key_configured,
                "last_success_at": self._last_success_at,
                "last_error_at": self._last_error_at,
                "last_error_message": self._last_error_message,
                "last_error_category": self._last_error_category,
                "total_live_calls": self._total_live_calls,
                "total_live_errors": self._total_live_errors,
            }


_TELEMETRY = _LLMTelemetryStore()


def record_llm_success(provider: str, model: str) -> None:
    """Record a verified live LLM inference call."""
    _TELEMETRY.record_success(provider, model)


def record_llm_failure(
    provider: str,
    model: str,
    error_message: str,
    error_category: str = "api_error",
) -> None:
    """Record a sanitized live LLM provider failure."""
    _TELEMETRY.record_failure(provider, model, error_message, error_category)


def get_llm_telemetry_snapshot(settings: Settings) -> dict[str, Any]:
    """Return current non-secret operational telemetry for the configured LLM provider."""
    return _TELEMETRY.snapshot(settings)
