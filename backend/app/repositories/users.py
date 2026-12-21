"""Repository operations for RBAC Users and RefreshSessions."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database.models.user import RefreshSession, User


def count_users(db: Session, *, role: str | None = None) -> int:
    """Count registered users, optionally filtered by role."""
    statement = select(func.count()).select_from(User)
    if role is not None:
        statement = statement.where(User.role == role)
    return db.scalar(statement) or 0


def get_user_by_id(db: Session, user_id: str) -> User | None:
    """Retrieve a user by primary key."""
    return db.get(User, user_id)


def get_user_by_email(db: Session, email: str) -> User | None:
    """Retrieve a user by normalized lowercase email."""
    statement = select(User).where(User.email == email.strip().lower())
    return db.scalar(statement)


def get_user_by_username(db: Session, username: str) -> User | None:
    """Retrieve a user by username."""
    statement = select(User).where(User.username == username.strip())
    return db.scalar(statement)


def get_user_by_identifier(db: Session, identifier: str) -> User | None:
    """Retrieve a user matching either email (case-insensitive) or username."""
    cleaned = identifier.strip()
    lowered = cleaned.lower()
    statement = select(User).where(or_(User.email == lowered, User.username == cleaned))
    return db.scalar(statement)


def create_user(db: Session, user: User) -> User:
    """Persist a new User record."""
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def list_users(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 50,
    role: str | None = None,
) -> list[User]:
    """List users for admin management."""
    statement = select(User)
    if role is not None:
        statement = statement.where(User.role == role)
    statement = (
        statement.order_by(User.created_at.desc(), User.user_id.desc()).offset(offset).limit(limit)
    )
    return list(db.scalars(statement).all())


def create_refresh_session(db: Session, session_row: RefreshSession) -> RefreshSession:
    """Persist a new hashed refresh-token session."""
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    return session_row


def get_refresh_session_by_hash(db: Session, token_hash: str) -> RefreshSession | None:
    """Retrieve a refresh session by its SHA-256 token hash."""
    statement = select(RefreshSession).where(RefreshSession.token_hash == token_hash)
    return db.scalar(statement)


def revoke_user_refresh_sessions(db: Session, user_id: str, revoked_at: datetime) -> int:
    """Revoke all active refresh sessions for a user."""
    statement = select(RefreshSession).where(
        RefreshSession.user_id == user_id, RefreshSession.revoked_at.is_(None)
    )
    sessions = list(db.scalars(statement).all())
    for row in sessions:
        row.revoked_at = revoked_at
    db.flush()
    return len(sessions)
