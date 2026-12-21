"""SQLAlchemy ORM model for isolated temporary document sessions (Quick Ask)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.models.document import utc_now

if TYPE_CHECKING:
    from app.database.models.document import Document


class TemporarySession(Base):
    """Owner-isolated temporary workspace for uploaded ad-hoc documents."""

    __tablename__ = "temporary_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('ACTIVE', 'CLEARED', 'EXPIRED')",
            name="ck_temp_session_status_valid",
        ),
        Index("ix_temporary_sessions_owner_user_id", "owner_user_id"),
        Index("ix_temporary_sessions_owner_username", "owner_username"),
        Index("ix_temporary_sessions_status", "status"),
    )

    session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    owner_username: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="Ask TruthGuard")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="ACTIVE")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    documents: Mapped[list[Document]] = relationship(
        back_populates="temporary_session",
        cascade="all, delete-orphan",
    )
