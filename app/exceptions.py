"""Centralized domain exceptions and FastAPI error handlers."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.logging_config import get_logger
from app.schemas.verification import ErrorResponse

logger = get_logger(__name__)


class TruthGuardError(Exception):
    """Base exception for all TruthGuard domain errors."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code: str = "TRUTHGUARD_ERROR"

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class ValidationError(TruthGuardError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_code = "VALIDATION_ERROR"


class DocumentIngestionError(TruthGuardError):
    status_code = status.HTTP_400_BAD_REQUEST
    error_code = "DOCUMENT_INGESTION_ERROR"


class NotFoundError(TruthGuardError):
    status_code = status.HTTP_404_NOT_FOUND
    error_code = "NOT_FOUND"


class ConflictError(TruthGuardError):
    status_code = status.HTTP_409_CONFLICT
    error_code = "CONFLICT"


class LLMClientError(TruthGuardError):
    status_code = status.HTTP_502_BAD_GATEWAY
    error_code = "LLM_CLIENT_ERROR"


class CitationValidationError(TruthGuardError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_code = "CITATION_VALIDATION_ERROR"


class AuthenticationError(TruthGuardError):
    status_code = status.HTTP_401_UNAUTHORIZED
    error_code = "AUTHENTICATION_ERROR"


class AuthorizationError(TruthGuardError):
    status_code = status.HTTP_403_FORBIDDEN
    error_code = "AUTHORIZATION_ERROR"


class RateLimitError(TruthGuardError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    error_code = "RATE_LIMIT_EXCEEDED"


def register_exception_handlers(app: FastAPI) -> None:
    """Attach centralized JSON error handlers to the FastAPI application."""

    @app.exception_handler(TruthGuardError)
    async def handle_truthguard_error(_request: Request, exc: TruthGuardError) -> JSONResponse:
        logger.warning(
            "domain_error",
            error_code=exc.error_code,
            status_code=exc.status_code,
            message=exc.message,
        )
        payload = ErrorResponse(
            error_code=exc.error_code,
            message=exc.message,
            details=exc.details,
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump(mode="json"))

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        logger.warning("request_validation_error", error_count=len(exc.errors()))
        safe_errors = jsonable_encoder(
            exc.errors(),
            custom_encoder={Exception: str},
        )
        payload = ErrorResponse(
            error_code="REQUEST_VALIDATION_ERROR",
            message="Input validation failed.",
            details={"errors": safe_errors},
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=payload.model_dump(mode="json"),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.error("unexpected_error", exc_type=type(exc).__name__)
        payload = ErrorResponse(
            error_code="INTERNAL_SERVER_ERROR",
            message="An unexpected internal error occurred.",
            details={},
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=payload.model_dump(mode="json"),
        )
