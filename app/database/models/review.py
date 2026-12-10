"""SQLAlchemy ORM model for Human Review overlay cases."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.models.document import utc_now

if TYPE_CHECKING:
    from app.database.models.reasoning import AIReasoningRecord
    from app.database.models.verification import VerificationRecord


class HumanReviewCase(Base):
    """Human oversight queue item linked to an immutable verification run."""

    __tablename__ = "human_review_cases"
    __table_args__ = (
        CheckConstraint(
            "ai_recommendation IN ("
            "'VERIFIED', 'CONTRADICTED', 'PARTIALLY_SUPPORTED', "
            "'UNRESOLVED', 'ABSTAINED', 'HUMAN_REVIEW_REQUIRED'"
            ")",
            name="ck_human_review_ai_rec_valid",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'COMPLETED')",
            name="ck_human_review_status_valid",
        ),
        CheckConstraint(
            "reviewer_decision IS NULL OR reviewer_decision IN ('APPROVE', 'REJECT', 'UNRESOLVED')",
            name="ck_human_review_decision_valid",
        ),
        UniqueConstraint("verification_id", name="uq_human_review_verification_id"),
        Index("ix_human_review_cases_status", "status"),
        Index("ix_human_review_cases_created_at", "created_at"),
    )

    review_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    verification_id: Mapped[str] = mapped_column(
        ForeignKey("verification_records.verification_id", ondelete="CASCADE"),
        nullable=False,
    )
    reasoning_id: Mapped[str | None] = mapped_column(
        ForeignKey("ai_reasoning_records.reasoning_id", ondelete="SET NULL"),
        nullable=True,
    )

    query: Mapped[str] = mapped_column(Text, nullable=False)
    conflicting_claims: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    evidence_passages: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    document_references: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    amendment_interpretation: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    reason_codes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    ai_recommendation: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")

    reviewer_decision: Mapped[str | None] = mapped_column(String(30), nullable=True)
    reviewer_explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(120), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    verification: Mapped[VerificationRecord] = relationship("VerificationRecord")
    reasoning: Mapped[AIReasoningRecord | None] = relationship("AIReasoningRecord")
