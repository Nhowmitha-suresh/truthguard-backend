"""Sliding-window in-memory rate limiting for API, upload, auth, and AI endpoints."""

from __future__ import annotations

import threading
import time
from collections import deque

from fastapi import Request
from fastapi.responses import JSONResponse

from app.config import Settings
from app.schemas.verification import ErrorResponse


class SlidingWindowRateLimiter:
    """Thread-safe sliding-window rate limiter keyed by (bucket, client_key)."""

    def __init__(self, window_seconds: int = 60) -> None:
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], deque[float]] = {}

    def check(self, bucket: str, client_key: str, limit: int) -> tuple[bool, int, int]:
        """Return (allowed, remaining, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        key = (bucket, client_key)

        with self._lock:
            q = self._buckets.setdefault(key, deque())
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(q[0] + self.window_seconds - now) + 1)
                return False, 0, retry_after
            q.append(now)
            remaining = max(0, limit - len(q))
            return True, remaining, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


def _bucket_and_limit(path: str, settings: Settings) -> tuple[str, int] | None:
    if path in ("/health", "/api/v1/health/ready", "/metrics"):
        return None
    if path.startswith("/api/v1/auth/"):
        return "auth", settings.RATE_LIMIT_AUTH_PER_MINUTE
    if path.endswith("/upload"):
        return "upload", settings.RATE_LIMIT_UPLOAD_PER_MINUTE
    if (
        path.startswith("/api/v1/reasoning")
        or path.startswith("/api/v1/verification/run")
        or path.startswith("/api/v1/workflows")
    ):
        return "ai", settings.RATE_LIMIT_AI_PER_MINUTE
    return "default", settings.RATE_LIMIT_DEFAULT_PER_MINUTE


def resolve_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    if request.client and request.client.host:
        return request.client.host[:64]
    return "unknown"


def apply_rate_limit_check(
    limiter: SlidingWindowRateLimiter,
    request: Request,
    settings: Settings,
) -> tuple[JSONResponse | None, dict[str, str]]:
    """Evaluate rate limiting when enabled and return either an error response or headers."""
    if not settings.is_rate_limit_enabled:
        return None, {}

    resolved = _bucket_and_limit(request.url.path, settings)
    if resolved is None:
        return None, {}

    bucket, limit = resolved
    client_ip = resolve_client_ip(request)
    allowed, remaining, retry_after = limiter.check(bucket, client_ip, limit)
    headers = {
        "X-RateLimit-Limit": str(limit),
        "X-RateLimit-Remaining": str(remaining),
    }
    if not allowed:
        headers["Retry-After"] = str(retry_after)
        payload = ErrorResponse(
            error_code="RATE_LIMIT_EXCEEDED",
            message="Too many requests. Please slow down and retry later.",
            details={"bucket": bucket, "retry_after_seconds": retry_after},
        )
        return JSONResponse(
            status_code=429, content=payload.model_dump(mode="json"), headers=headers
        ), headers
    return None, headers
