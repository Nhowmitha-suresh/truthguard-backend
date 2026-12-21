"""Append-only repository operations for security and domain AuditEvent persistence."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models.audit import AuditEvent

_AUDIT_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "access_token",
        "refresh_token",
        "secret",
        "api_key",
        "llm_api_key",
        "authorization",
    }
)


def _sanitize_payload(payload: dict[str, Any] | None) -> dict[str, Any]:
    if not payload:
        return {}
    sanitized: dict[str, Any] = {}
    for key, value in payload.items():
        if key.lower() in _AUDIT_SENSITIVE_KEYS:
            sanitized[key] = "[REDACTED]"
        elif isinstance(value, dict):
            sanitized[key] = _sanitize_payload(value)
        else:
            sanitized[key] = value
    return sanitized


def record_audit_event(
    db: Session,
    *,
    entity_type: str,
    entity_id: str,
    action: str,
    actor: str,
    actor_role: str | None = None,
    request_id: str | None = None,
    ip_address: str | None = None,
    payload: dict[str, Any] | None = None,
    commit: bool = True,
) -> AuditEvent:
    """Append an immutable AuditEvent entry (never updates or deletes existing rows)."""
    event = AuditEvent(
        event_id=str(uuid4()),
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        actor=actor,
        actor_role=actor_role,
        request_id=request_id,
        ip_address=ip_address,
        payload=_sanitize_payload(payload),
    )
    db.add(event)
    if commit:
        db.commit()
        db.refresh(event)
    else:
        db.flush()
    return event


def list_audit_events(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 50,
    entity_type: str | None = None,
    entity_id: str | None = None,
    action: str | None = None,
    actor: str | None = None,
) -> list[AuditEvent]:
    """List chronological append-only audit events newest first."""
    statement = select(AuditEvent)
    if entity_type is not None:
        statement = statement.where(AuditEvent.entity_type == entity_type)
    if entity_id is not None:
        statement = statement.where(AuditEvent.entity_id == entity_id)
    if action is not None:
        statement = statement.where(AuditEvent.action == action)
    if actor is not None:
        statement = statement.where(AuditEvent.actor == actor)
    statement = (
        statement.order_by(AuditEvent.created_at.desc(), AuditEvent.event_id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


def count_audit_events(
    db: Session,
    *,
    entity_type: str | None = None,
    entity_id: str | None = None,
    action: str | None = None,
    actor: str | None = None,
) -> int:
    """Count audit events matching filters."""
    statement = select(func.count()).select_from(AuditEvent)
    if entity_type is not None:
        statement = statement.where(AuditEvent.entity_type == entity_type)
    if entity_id is not None:
        statement = statement.where(AuditEvent.entity_id == entity_id)
    if action is not None:
        statement = statement.where(AuditEvent.action == action)
    if actor is not None:
        statement = statement.where(AuditEvent.actor == actor)
    return db.scalar(statement) or 0
