"""Extended workflow state (assignment and decision history) for HumanReviewCase."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.database.models.document import utc_now


class HumanReviewWorkflowState(Base):
    """Companion workflow state for HumanReviewCase without mutating review.py."""

    __tablename__ = "review_workflow_states"

    review_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("human_review_cases.review_id", ondelete="CASCADE"),
        primary_key=True,
    )
    workflow_status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    assigned_reviewer_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    assigned_reviewer_username: Mapped[str | None] = mapped_column(String(120), nullable=True)
    decision_history: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )
