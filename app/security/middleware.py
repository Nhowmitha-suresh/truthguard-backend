"""Security headers, correlation request IDs, and operational metrics middleware."""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from uuid import uuid4

import structlog
from fastapi import Request, Response

from app.config import Settings
from app.security.rate_limit import SlidingWindowRateLimiter, apply_rate_limit_check


class MetricsRegistry:
    """Thread-safe in-process operational metrics store exposed at /metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.total_requests: int = 0
        self.error_responses: int = 0
        self.status_counts: dict[int, int] = defaultdict(int)
        self.total_duration_ms: float = 0.0

    def observe(self, status_code: int, duration_ms: float) -> None:
        with self._lock:
            self.total_requests += 1
            self.status_counts[status_code] += 1
            if status_code >= 500:
                self.error_responses += 1
            self.total_duration_ms += duration_ms

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            avg_ms = (
                round(self.total_duration_ms / self.total_requests, 2)
                if self.total_requests > 0
                else 0.0
            )
            return {
                "total_requests": self.total_requests,
                "error_5xx_responses": self.error_responses,
                "avg_latency_ms": avg_ms,
                "status_counts": {str(k): v for k, v in sorted(self.status_counts.items())},
            }


def attach_security_and_observability_middleware(app, settings: Settings) -> None:
    """Register request ID correlation, rate limiting, security headers, and metrics."""
    limiter = SlidingWindowRateLimiter()
    metrics = MetricsRegistry()
    app.state.rate_limiter = limiter
    app.state.metrics = metrics

    @app.middleware("http")
    async def truthguard_http_middleware(request: Request, call_next) -> Response:
        req_id = request.headers.get("x-request-id") or uuid4().hex
        request.state.request_id = req_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=req_id, path=request.url.path)

        t0 = time.perf_counter()
        active_settings = getattr(request.app.state, "settings", settings)
        limit_resp, limit_headers = apply_rate_limit_check(limiter, request, active_settings)
        if limit_resp is not None:
            response = limit_resp
        else:
            response = await call_next(request)

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        metrics.observe(response.status_code, elapsed_ms)

        response.headers["X-Request-ID"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; base-uri 'self'"
        )
        if request.url.path.startswith("/api/v1/auth"):
            response.headers["Cache-Control"] = "no-store"
        for hdr_key, hdr_val in limit_headers.items():
            response.headers.setdefault(hdr_key, hdr_val)

        structlog.contextvars.clear_contextvars()
        return response
