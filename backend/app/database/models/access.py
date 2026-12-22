"""SQLAlchemy ORM model for document-level IAM access policies."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.database.models.document import utc_now


class DocumentAccessPolicy(Base):
    """Explicit user- or role-based permission grant on a permanent document."""

    __tablename__ = "document_access_policies"
    __table_args__ = (
        CheckConstraint(
            "access_level IN ('READ', 'ANALYZE', 'MANAGE')",
            name="ck_doc_access_level_valid",
        ),
        CheckConstraint(
            "(user_id IS NOT NULL) OR (role IS NOT NULL)",
            name="ck_doc_access_subject_present",
        ),
        Index("ix_doc_access_document_id", "document_id"),
        Index("ix_doc_access_user_id", "user_id"),
        Index("ix_doc_access_role", "role"),
    )

    policy_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.document_id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=True,
    )
    role: Mapped[str | None] = mapped_column(String(30), nullable=True)
    access_level: Mapped[str] = mapped_column(String(20), nullable=False, default="READ")
    granted_by: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
