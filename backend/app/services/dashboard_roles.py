"""Role-specific dashboard aggregates backed strictly by persisted SQLite records."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models.audit import AuditEvent
from app.database.models.claim import ExtractedClaim
from app.database.models.document import Document, utc_now
from app.database.models.relationship import DocumentRelationship
from app.database.models.review import HumanReviewCase
from app.database.models.temp_session import TemporarySession
from app.database.models.user import RefreshSession, User
from app.schemas.enums import GraphEdgeType, UserRole
from app.security.auth import AuthenticatedUser, get_dashboard_persona
from app.services.document_access import get_accessible_document_ids


def get_role_dashboard_overview(db: Session, user: AuthenticatedUser) -> dict[str, Any]:
    """Return real, role-scoped dashboard data without fabricating metrics."""
    persona = get_dashboard_persona(user.role)
    now = utc_now()

    if user.role is UserRole.ADMIN:
        total_users = db.scalar(select(func.count()).select_from(User)) or 0
        active_users = (
            db.scalar(select(func.count()).select_from(User).where(User.is_active.is_(True))) or 0
        )
        inactive_users = max(0, total_users - active_users)
        active_sessions = (
            db.scalar(
                select(func.count())
                .select_from(RefreshSession)
                .where(
                    RefreshSession.revoked_at.is_(None),
                    RefreshSession.expires_at > now,
                )
            )
            or 0
        )
        role_rows = db.execute(select(User.role, func.count()).group_by(User.role)).all()
        role_distribution = {str(r): int(c) for r, c in role_rows}

        recent_logins = [
            {
                "user_id": u.user_id,
                "username": u.username,
                "role": u.role,
                "is_active": u.is_active,
                "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            }
            for u in db.scalars(
                select(User).order_by(User.last_login_at.desc().nullslast()).limit(10)
            ).all()
        ]

        total_docs = (
            db.scalar(
                select(func.count())
                .select_from(Document)
                .where(Document.temporary_session_id.is_(None), Document.is_archived.is_(False))
            )
            or 0
        )
        total_claims = (
            db.scalar(
                select(func.count())
                .select_from(ExtractedClaim)
                .where(ExtractedClaim.document.has(Document.temporary_session_id.is_(None)))
            )
            or 0
        )
        unresolved_conflicts = (
            db.scalar(
                select(func.count())
                .select_from(DocumentRelationship)
                .where(DocumentRelationship.relationship_type == GraphEdgeType.CONTRADICTS.value)
            )
            or 0
        )
        pending_reviews = (
            db.scalar(
                select(func.count())
                .select_from(HumanReviewCase)
                .where(HumanReviewCase.status == "PENDING")
            )
            or 0
        )
        completed_reviews = (
            db.scalar(
                select(func.count())
                .select_from(HumanReviewCase)
                .where(HumanReviewCase.status == "COMPLETED")
            )
            or 0
        )
        recent_audit = [
            {
                "event_id": ev.event_id,
                "entity_type": ev.entity_type,
                "entity_id": ev.entity_id,
                "action": ev.action,
                "actor": ev.actor,
                "actor_role": ev.actor_role,
                "payload": dict(ev.payload or {}),
                "created_at": ev.created_at.isoformat(),
            }
            for ev in db.scalars(
                select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(15)
            ).all()
        ]
        security_actions = {
            "DOCUMENT_ACCESS_DENIED",
            "DOCUMENT_ACCESS_GRANTED",
            "DOCUMENT_ACCESS_REVOKED",
            "USER_UPDATED_BY_ADMIN",
            "USER_SESSIONS_REVOKED",
            "LOGIN_FAILED",
            "LOGIN_LOCKED",
        }
        security_events = [
            {
                "event_id": ev.event_id,
                "entity_type": ev.entity_type,
                "entity_id": ev.entity_id,
                "action": ev.action,
                "actor": ev.actor,
                "actor_role": ev.actor_role,
                "payload": dict(ev.payload or {}),
                "created_at": ev.created_at.isoformat(),
            }
            for ev in db.scalars(
                select(AuditEvent)
                .where(AuditEvent.action.in_(sorted(security_actions)))
                .order_by(AuditEvent.created_at.desc())
                .limit(10)
            ).all()
        ]

        return {
            "persona": persona,
            "role": user.role.value,
            "users": {
                "total": total_users,
                "active": active_users,
                "inactive": inactive_users,
                "active_refresh_sessions": active_sessions,
                "role_distribution": role_distribution,
                "recent_logins": recent_logins,
            },
            "documents": {
                "total": total_docs,
                "total_claims": total_claims,
                "unresolved_conflicts": unresolved_conflicts,
            },
            "human_review": {
                "pending": pending_reviews,
                "completed": completed_reviews,
            },
            "recent_audit_events": recent_audit,
            "recent_security_events": security_events,
        }

    # Non-ADMIN: strictly scoped to authorized documents
    allowed_ids = get_accessible_document_ids(db, user)
    if allowed_ids is None:
        docs: list[Document] = []
    elif not allowed_ids:
        docs = []
    else:
        docs = list(
            db.scalars(
                select(Document)
                .where(
                    Document.document_id.in_(sorted(allowed_ids)),
                    Document.temporary_session_id.is_(None),
                    Document.is_archived.is_(False),
                )
                .order_by(Document.created_at.desc())
                .limit(20)
            ).all()
        )

    doc_items = [
        {
            "document_id": d.document_id,
            "filename": d.filename,
            "document_type": d.document_type,
            "authority_rank": d.authority_rank,
            "claim_count": d.claim_count,
            "status": d.status,
            "created_at": d.created_at.isoformat(),
        }
        for d in docs
    ]

    if user.role is UserRole.REVIEWER:
        pending_reviews = (
            db.scalar(
                select(func.count())
                .select_from(HumanReviewCase)
                .where(HumanReviewCase.status == "PENDING")
            )
            or 0
        )
        completed_reviews = (
            db.scalar(
                select(func.count())
                .select_from(HumanReviewCase)
                .where(HumanReviewCase.status == "COMPLETED")
            )
            or 0
        )
        return {
            "persona": persona,
            "role": user.role.value,
            "authorized_documents": doc_items,
            "authorized_document_count": len(allowed_ids or set()),
            "human_review": {
                "pending": pending_reviews,
                "completed": completed_reviews,
            },
        }

    # EMPLOYEE persona (ANALYST / VIEWER)
    temp_sessions_count = (
        db.scalar(
            select(func.count())
            .select_from(TemporarySession)
            .where(TemporarySession.owner_username == user.username)
        )
        or 0
    )
    return {
        "persona": persona,
        "role": user.role.value,
        "authorized_documents": doc_items,
        "authorized_document_count": len(allowed_ids or set()),
        "temporary_sessions_count": temp_sessions_count,
    }
