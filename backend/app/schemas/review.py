"""Pydantic v2 schemas for human review overlay and append-only audit events."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.enums import (
    AbstentionReasonCode,
    HumanReviewDecision,
    ReviewStatus,
    VerificationDecision,
)


class HumanReviewCaseSchema(BaseModel):
    """Human review case preserving AI recommendation separately from reviewer overlay."""

    model_config = ConfigDict(extra="forbid")

    review_id: str = Field(min_length=1)
    verification_id: str = Field(min_length=1)
    query: str
    conflicting_claims: list[dict[str, Any]] = Field(default_factory=list)
    evidence_passages: list[dict[str, Any]] = Field(default_factory=list)
    document_references: list[dict[str, Any]] = Field(default_factory=list)
    amendment_interpretation: dict[str, Any] = Field(default_factory=dict)
    reason_codes: list[AbstentionReasonCode] = Field(default_factory=list)
    ai_recommendation: VerificationDecision
    status: ReviewStatus
    reviewer_decision: HumanReviewDecision | None = None
    reviewer_explanation: str | None = None
    reviewed_by: str | None = None
    created_at: datetime
    reviewed_at: datetime | None = None
    workflow_status: Literal["PENDING", "IN_REVIEW", "RESOLVED", "REJECTED"] = "PENDING"
    assigned_reviewer_id: str | None = None
    assigned_reviewer_username: str | None = None
    decision_history: list[dict[str, Any]] = Field(default_factory=list)


class HumanReviewAssignRequest(BaseModel):
    """Admin-only request to assign a human review case to an authorized reviewer."""

    model_config = ConfigDict(extra="forbid")

    reviewer_user_id: UUID


class HumanReviewDecisionRequest(BaseModel):
    """Request body for POST /api/reviews/{review_id}/decision."""

    model_config = ConfigDict(extra="forbid")

    decision: HumanReviewDecision
    explanation: str = Field(min_length=5, max_length=2000)
    reviewer_id: str = Field(default="reviewer", min_length=1, max_length=120)

    @field_validator("explanation")
    @classmethod
    def require_non_blank_explanation(cls, v: str) -> str:
        stripped = v.strip()
        if len(stripped) < 5:
            raise ValueError(
                "A meaningful reviewer explanation (at least 5 characters) is mandatory"
            )
        return stripped


class AuditEventSchema(BaseModel):
    """Append-only audit trail entry."""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1)
    entity_type: str = Field(min_length=1)
    entity_id: str = Field(min_length=1)
    action: str = Field(min_length=1)
    actor: str = Field(min_length=1)
    actor_role: str | None = None
    request_id: str | None = None
    ip_address: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class HumanReviewCreateRequest(BaseModel):
    """Request to manually enqueue a verification run for human review."""

    model_config = ConfigDict(extra="forbid")

    verification_id: str = Field(min_length=1)
    reasoning_id: str | None = None


class HumanReviewListResponse(BaseModel):
    """Paginated list of human review queue cases."""

    model_config = ConfigDict(extra="forbid")

    items: list[HumanReviewCaseSchema]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1)


class AuditEventListResponse(BaseModel):
    """Paginated list of append-only audit log entries."""

    model_config = ConfigDict(extra="forbid")

    items: list[AuditEventSchema]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1)
