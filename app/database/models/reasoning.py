"""SQLAlchemy ORM models for Phase 5 persisted AI reasoning runs and evidence links."""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.models.document import utc_now

if TYPE_CHECKING:
    from app.database.models.claim import ExtractedClaim
    from app.database.models.document import Document, DocumentVersion
    from app.database.models.evidence import EvidenceRecord
    from app.database.models.verification import VerificationRecord


class AIReasoningRecord(Base):
    """Persisted Phase 5 AI reasoning outcome linked to deterministic verification and evidence."""

    __tablename__ = "ai_reasoning_records"
    __table_args__ = (
        CheckConstraint(
            "reasoning_type IN ("
            "'CLAIM_REASONING', 'DOCUMENT_REASONING', 'MULTI_DOCUMENT_REASONING'"
            ")",
            name="ck_ai_reason_type_valid",
        ),
        CheckConstraint(
            "classification IN ('SUPPORTED', 'CONTRADICTED', 'PARTIALLY_SUPPORTED', "
            "'INSUFFICIENT_EVIDENCE', 'AMBIGUOUS', 'TEMPORALLY_INVALID', "
            "'AMENDMENT_AFFECTED', 'REVIEW_REQUIRED')",
            name="ck_ai_reason_classification_valid",
        ),
        CheckConstraint(
            "deterministic_decision IN ('VERIFIED', 'CONTRADICTED', 'PARTIALLY_SUPPORTED', "
            "'UNRESOLVED', 'ABSTAINED', 'HUMAN_REVIEW_REQUIRED')",
            name="ck_ai_reason_det_decision_valid",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED')",
            name="ck_ai_reason_status_valid",
        ),
        CheckConstraint(
            "ai_confidence >= 0.0 AND ai_confidence <= 1.0",
            name="ck_ai_reason_confidence_range",
        ),
        CheckConstraint(
            "token_budget_used >= 0",
            name="ck_ai_reason_tokens_non_neg",
        ),
        CheckConstraint(
            "classification != 'SUPPORTED' OR "
            "(injection_flagged = 0 AND primary_abstention_reason IS NULL)",
            name="ck_ai_reason_supported_safe",
        ),
        Index("ix_ai_reasoning_records_created_at", "created_at"),
        Index("ix_ai_reasoning_records_verification_id", "verification_id"),
        Index("ix_ai_reasoning_records_primary_claim_id", "primary_claim_id"),
        Index("ix_ai_reasoning_records_classification", "classification"),
        Index("ix_ai_reasoning_records_reasoning_type", "reasoning_type"),
    )

    reasoning_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    verification_id: Mapped[str | None] = mapped_column(
        ForeignKey("verification_records.verification_id", ondelete="RESTRICT"),
        nullable=True,
    )
    primary_claim_id: Mapped[str | None] = mapped_column(
        ForeignKey("extracted_claims.claim_id", ondelete="RESTRICT"),
        nullable=True,
    )

    query: Mapped[str] = mapped_column(Text, nullable=False)
    reasoning_type: Mapped[str] = mapped_column(String(40), nullable=False)
    as_of_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    status: Mapped[str] = mapped_column(String(30), nullable=False)
    classification: Mapped[str] = mapped_column(String(40), nullable=False)
    deterministic_decision: Mapped[str] = mapped_column(String(50), nullable=False)
    primary_abstention_reason: Mapped[str | None] = mapped_column(String(50), nullable=True)
    reason_codes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    review_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    abstained: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    injection_flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    safety_override_applied: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    ai_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    execution_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    model_name: Mapped[str] = mapped_column(String(120), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(50), nullable=False)
    token_budget_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    document_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    version_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    structured_result: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    explanation: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    evidence_references: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    comparison_types: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    error_details: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    verification: Mapped[VerificationRecord | None] = relationship(foreign_keys=[verification_id])
    primary_claim: Mapped[ExtractedClaim | None] = relationship(foreign_keys=[primary_claim_id])
    evidence_links: Mapped[list[AIReasoningEvidenceLink]] = relationship(
        back_populates="reasoning",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class AIReasoningEvidenceLink(Base):
    """Typed link between an AIReasoningRecord and persisted evidence/document/version."""

    __tablename__ = "ai_reasoning_evidence_links"
    __table_args__ = (
        UniqueConstraint("reasoning_id", "evidence_id", "stance", name="uq_ai_reason_ev_link"),
        Index("ix_ai_reason_ev_links_reasoning_id", "reasoning_id"),
        Index("ix_ai_reason_ev_links_evidence_id", "evidence_id"),
        Index("ix_ai_reason_ev_links_document_id", "document_id"),
        Index("ix_ai_reason_ev_links_version_id", "version_id"),
    )

    link_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    reasoning_id: Mapped[str] = mapped_column(
        ForeignKey("ai_reasoning_records.reasoning_id", ondelete="CASCADE"),
        nullable=False,
    )
    evidence_id: Mapped[str] = mapped_column(
        ForeignKey("evidence_records.evidence_id", ondelete="RESTRICT"),
        nullable=False,
    )
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.document_id", ondelete="RESTRICT"),
        nullable=False,
    )
    version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.version_id", ondelete="RESTRICT"),
        nullable=False,
    )
    stance: Mapped[str] = mapped_column(String(30), nullable=False)
    directness: Mapped[str] = mapped_column(String(20), nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    clause_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    provenance_valid: Mapped[bool] = mapped_column(Boolean, nullable=False)
    injection_flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    relation_explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")

    reasoning: Mapped[AIReasoningRecord] = relationship(back_populates="evidence_links")
    evidence: Mapped[EvidenceRecord] = relationship(foreign_keys=[evidence_id])
    document: Mapped[Document] = relationship(foreign_keys=[document_id])
    version: Mapped[DocumentVersion] = relationship(foreign_keys=[version_id])
