"""Repository operations for Human Review queue cases."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models.review import HumanReviewCase


def get_review_case_by_id(db: Session, review_id: str) -> HumanReviewCase | None:
    """Retrieve a HumanReviewCase by primary key."""
    return db.get(HumanReviewCase, review_id)


def get_review_case_by_verification_id(db: Session, verification_id: str) -> HumanReviewCase | None:
    """Retrieve an existing review case for a verification run."""
    statement = select(HumanReviewCase).where(HumanReviewCase.verification_id == verification_id)
    return db.scalar(statement)


def create_review_case(db: Session, case: HumanReviewCase) -> HumanReviewCase:
    """Persist a new HumanReviewCase."""
    db.add(case)
    db.commit()
    db.refresh(case)
    return case


def list_review_cases(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 20,
    status: str | None = None,
    ai_recommendation: str | None = None,
) -> list[HumanReviewCase]:
    """List review cases ordered with pending oldest first or newest overall."""
    statement = select(HumanReviewCase)
    if status is not None:
        statement = statement.where(HumanReviewCase.status == status)
    if ai_recommendation is not None:
        statement = statement.where(HumanReviewCase.ai_recommendation == ai_recommendation)
    statement = (
        statement.order_by(HumanReviewCase.created_at.desc(), HumanReviewCase.review_id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


def count_review_cases(
    db: Session,
    *,
    status: str | None = None,
    ai_recommendation: str | None = None,
) -> int:
    """Count review cases matching filters."""
    statement = select(func.count()).select_from(HumanReviewCase)
    if status is not None:
        statement = statement.where(HumanReviewCase.status == status)
    if ai_recommendation is not None:
        statement = statement.where(HumanReviewCase.ai_recommendation == ai_recommendation)
    return db.scalar(statement) or 0
