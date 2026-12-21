"""Factory for instantiating the configured LLMClientProtocol adapter."""

from __future__ import annotations

from app.config import Settings, get_settings
from app.llm.deterministic_client import DeterministicLLMClient
from app.llm.gemini_client import GeminiLLMClient
from app.llm.live_client import LiveQwenLLMClient
from app.llm.protocol import LLMClientProtocol
from app.schemas.enums import ExecutionMode


def create_llm_client(settings: Settings | None = None) -> LLMClientProtocol:
    """Return GeminiLLMClient, LiveQwenLLMClient, or DeterministicLLMClient by settings."""
    cfg = settings or get_settings()
    if cfg.execution_mode is ExecutionMode.LIVE_LLM:
        use_gemini = cfg.LLM_PROVIDER == "gemini" or (
            cfg.LLM_PROVIDER == "auto" and bool(cfg.GEMINI_API_KEY.strip())
        )
        if use_gemini:
            return GeminiLLMClient(
                api_key=cfg.GEMINI_API_KEY,
                model=cfg.GEMINI_MODEL,
                timeout=cfg.LLM_TIMEOUT,
                max_retries=cfg.LLM_MAX_RETRIES,
                retry_backoff_seconds=cfg.LLM_RETRY_BACKOFF_SECONDS,
                max_concurrency=cfg.LLM_MAX_CONCURRENCY,
            )
        return LiveQwenLLMClient(
            base_url=cfg.LLM_BASE_URL,
            model=cfg.LLM_MODEL,
            api_key=cfg.LLM_API_KEY,
            timeout=cfg.LLM_TIMEOUT,
            max_retries=cfg.LLM_MAX_RETRIES,
            retry_backoff_seconds=cfg.LLM_RETRY_BACKOFF_SECONDS,
            max_concurrency=cfg.LLM_MAX_CONCURRENCY,
        )
    return DeterministicLLMClient()
