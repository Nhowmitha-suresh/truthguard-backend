"""Read-only API routes for append-only AuditEvent logs."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.repositories.audit import count_audit_events, list_audit_events
from app.schemas.enums import UserRole
from app.schemas.review import AuditEventListResponse, AuditEventSchema
from app.security.auth import AuthenticatedUser, require_roles

router = APIRouter(prefix="/api/v1/audit-logs", tags=["audit"])


@router.get(
    "",
    response_model=AuditEventListResponse,
    summary="List immutable append-only audit trail events",
)
def list_audit_logs_endpoint(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    entity_type: str | None = Query(default=None, max_length=60),
    entity_id: str | None = Query(default=None, max_length=120),
    action: str | None = Query(default=None, max_length=80),
    actor: str | None = Query(default=None, max_length=120),
    _authorized: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.REVIEWER)),
    db: Session = Depends(get_db),
) -> AuditEventListResponse:
    """List append-only security and domain audit trail entries (Admin/Reviewer)."""
    rows = list_audit_events(
        db,
        offset=offset,
        limit=limit,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        actor=actor,
    )
    total = count_audit_events(
        db,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        actor=actor,
    )
    return AuditEventListResponse(
        items=[
            AuditEventSchema(
                event_id=r.event_id,
                entity_type=r.entity_type,
                entity_id=r.entity_id,
                action=r.action,
                actor=r.actor,
                actor_role=r.actor_role,
                request_id=r.request_id,
                ip_address=r.ip_address,
                payload=dict(r.payload or {}),
                created_at=r.created_at,
            )
            for r in rows
        ],
        total=total,
        offset=offset,
        limit=limit,
    )
