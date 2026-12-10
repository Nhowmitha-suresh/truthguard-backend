"""Report export routes (PDF, JSON, CSV) with safe download headers and audit logging."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.repositories.audit import record_audit_event
from app.schemas.enums import ReportFormat
from app.schemas.verification import ErrorResponse
from app.security.auth import AuthenticatedUser, get_current_user
from app.security.rate_limit import resolve_client_ip
from app.services.reports import (
    generate_document_report,
    generate_reasoning_report,
    generate_verification_report,
)

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])


def _safe_report_response(content: bytes, media_type: str, filename: str) -> Response:
    safe_name = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in filename)
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/verification/{verification_id}",
    summary="Export verification run report (PDF, JSON, CSV)",
    responses={404: {"model": ErrorResponse, "description": "Verification record not found"}},
)
def export_verification_report_endpoint(
    request: Request,
    verification_id: UUID,
    report_format: ReportFormat = Query(default=ReportFormat.PDF, alias="format"),
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Generate and stream a verification audit report."""
    content, media_type, filename = generate_verification_report(
        db, str(verification_id), report_format.value
    )
    if inspect(db.connection()).has_table("audit_events"):
        record_audit_event(
            db,
            entity_type="verification_record",
            entity_id=str(verification_id),
            action="REPORT_EXPORTED",
            actor=user.username,
            actor_role=user.role.value,
            request_id=getattr(request.state, "request_id", None),
            ip_address=resolve_client_ip(request),
            payload={"format": report_format.value, "filename": filename},
        )
    return _safe_report_response(content, media_type, filename)


@router.get(
    "/reasoning/{reasoning_id}",
    summary="Export Phase 5 AI reasoning explanation report (PDF, JSON, CSV)",
    responses={404: {"model": ErrorResponse, "description": "Reasoning record not found"}},
)
def export_reasoning_report_endpoint(
    request: Request,
    reasoning_id: UUID,
    report_format: ReportFormat = Query(default=ReportFormat.PDF, alias="format"),
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Generate and stream a safety-constrained AI reasoning audit report."""
    content, media_type, filename = generate_reasoning_report(
        db, str(reasoning_id), report_format.value
    )
    if inspect(db.connection()).has_table("audit_events"):
        record_audit_event(
            db,
            entity_type="ai_reasoning_record",
            entity_id=str(reasoning_id),
            action="REPORT_EXPORTED",
            actor=user.username,
            actor_role=user.role.value,
            request_id=getattr(request.state, "request_id", None),
            ip_address=resolve_client_ip(request),
            payload={"format": report_format.value, "filename": filename},
        )
    return _safe_report_response(content, media_type, filename)


@router.get(
    "/documents/{document_id}",
    summary="Export document provenance dossier (PDF or JSON)",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def export_document_report_endpoint(
    request: Request,
    document_id: UUID,
    report_format: ReportFormat = Query(default=ReportFormat.PDF, alias="format"),
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Generate and stream a document metadata and chunk sample dossier."""
    fmt_value = "json" if report_format == ReportFormat.JSON else "pdf"
    content, media_type, filename = generate_document_report(db, str(document_id), fmt_value)
    if inspect(db.connection()).has_table("audit_events"):
        record_audit_event(
            db,
            entity_type="document",
            entity_id=str(document_id),
            action="REPORT_EXPORTED",
            actor=user.username,
            actor_role=user.role.value,
            request_id=getattr(request.state, "request_id", None),
            ip_address=resolve_client_ip(request),
            payload={"format": fmt_value, "filename": filename},
        )
    return _safe_report_response(content, media_type, filename)
