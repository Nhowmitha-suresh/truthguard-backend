"""SQLAlchemy ORM models for immutable verification runs and typed provenance links."""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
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
    from app.database.models.relationship import AmendmentRecord


class VerificationRecord(Base):
    """Immutable historical verification outcome with ordered abstention precedence."""

    __tablename__ = "verification_records"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('VERIFIED', 'CONTRADICTED', 'PARTIALLY_SUPPORTED', "
            "'UNRESOLVED', 'ABSTAINED', 'HUMAN_REVIEW_REQUIRED')",
            name="ck_ver_rec_decision_valid",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED')",
            name="ck_ver_rec_status_valid",
        ),
        CheckConstraint(
            "primary_abstention_reason IS NULL OR primary_abstention_reason IN ("
            "'NO_EVIDENCE', 'INVALID_CITATION', 'UNCOVERED_MATERIAL_CLAIM', "
            "'LINEAGE_UNKNOWN', 'AUTHORITY_UNKNOWN', 'DATE_UNRESOLVED', "
            "'UNSUPPORTED_INFERENCE', 'CRITICAL_CONFLICT_UNRESOLVED', "
            "'AMENDMENT_SCOPE_AMBIGUOUS', 'MULTI_AUTHORITY_CONFLICT', "
            "'INCOMPLETE_REFERENCE', 'LOW_EXTRACTION_QUALITY', "
            "'INJECTION_SUSPECTED', 'MAX_ITERATIONS_REACHED')",
            name="ck_ver_rec_primary_valid",
        ),
        CheckConstraint(
            "decision != 'VERIFIED' OR primary_abstention_reason IS NULL",
            name="ck_ver_rec_verified_no_abstention",
        ),
        CheckConstraint(
            "decision != 'VERIFIED' OR injection_flagged = 0",
            name="ck_ver_rec_verified_not_injected",
        ),
        CheckConstraint(
            "decision != 'CONTRADICTED' OR "
            "(primary_abstention_reason IS NULL AND injection_flagged = 0)",
            name="ck_ver_rec_contradicted_clean",
        ),
        CheckConstraint(
            "iterations >= 0",
            name="ck_ver_rec_iterations_non_neg",
        ),
        Index("ix_verification_records_created_at", "created_at"),
        Index("ix_verification_records_decision", "decision"),
        Index("ix_verification_records_primary_reason", "primary_abstention_reason"),
    )

    verification_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    as_of_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    execution_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    decision: Mapped[str] = mapped_column(String(50), nullable=False)

    primary_abstention_reason: Mapped[str | None] = mapped_column(String(50), nullable=True)
    reason_codes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    review_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    injection_flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    resolved_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_unit: Mapped[str | None] = mapped_column(String(100), nullable=True)
    explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    gate_summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    iterations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utc_now
    )

    document_links: Mapped[list[VerificationDocumentLink]] = relationship(
        back_populates="verification",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    claim_links: Mapped[list[VerificationClaimLink]] = relationship(
        back_populates="verification",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    evidence_links: Mapped[list[VerificationEvidenceLink]] = relationship(
        back_populates="verification",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class VerificationDocumentLink(Base):
    """Typed link from a verification run to an evaluated source document and optional version."""

    __tablename__ = "verification_document_links"
    __table_args__ = (
        UniqueConstraint("verification_id", "document_id", "role", name="uq_ver_doc_link"),
        Index("ix_ver_doc_links_verification_id", "verification_id"),
        Index("ix_ver_doc_links_document_id", "document_id"),
        Index("ix_ver_doc_links_version_id", "version_id"),
    )

    link_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    verification_id: Mapped[str] = mapped_column(
        ForeignKey("verification_records.verification_id", ondelete="CASCADE"),
        nullable=False,
    )
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.document_id", ondelete="RESTRICT"),
        nullable=False,
    )
    version_id: Mapped[str | None] = mapped_column(
        ForeignKey("document_versions.version_id", ondelete="RESTRICT"),
        nullable=True,
    )
    role: Mapped[str] = mapped_column(String(50), nullable=False, default="evaluated")

    verification: Mapped[VerificationRecord] = relationship(back_populates="document_links")
    document: Mapped[Document] = relationship(foreign_keys=[document_id])
    version: Mapped[DocumentVersion | None] = relationship(foreign_keys=[version_id])


class VerificationClaimLink(Base):
    """Typed link from a verification run to an evaluated claim and optional source evidence."""

    __tablename__ = "verification_claim_links"
    __table_args__ = (
        UniqueConstraint("verification_id", "claim_id", "role", name="uq_ver_claim_link"),
        Index("ix_ver_claim_links_verification_id", "verification_id"),
        Index("ix_ver_claim_links_claim_id", "claim_id"),
        Index("ix_ver_claim_links_evidence_id", "evidence_id"),
    )

    link_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    verification_id: Mapped[str] = mapped_column(
        ForeignKey("verification_records.verification_id", ondelete="CASCADE"),
        nullable=False,
    )
    claim_id: Mapped[str] = mapped_column(
        ForeignKey("extracted_claims.claim_id", ondelete="RESTRICT"),
        nullable=False,
    )
    evidence_id: Mapped[str | None] = mapped_column(
        ForeignKey("evidence_records.evidence_id", ondelete="RESTRICT"),
        nullable=True,
    )
    role: Mapped[str] = mapped_column(String(50), nullable=False, default="evaluated")

    verification: Mapped[VerificationRecord] = relationship(back_populates="claim_links")
    claim: Mapped[ExtractedClaim] = relationship(foreign_keys=[claim_id])
    evidence: Mapped[EvidenceRecord | None] = relationship(foreign_keys=[evidence_id])


class VerificationEvidenceLink(Base):
    """Typed link from a verification run to provenance evidence and optional amendment record."""

    __tablename__ = "verification_evidence_links"
    __table_args__ = (
        UniqueConstraint("verification_id", "evidence_id", "role", name="uq_ver_ev_link"),
        Index("ix_ver_ev_links_verification_id", "verification_id"),
        Index("ix_ver_ev_links_evidence_id", "evidence_id"),
        Index("ix_ver_ev_links_document_id", "document_id"),
        Index("ix_ver_ev_links_amendment_id", "amendment_id"),
    )

    link_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    verification_id: Mapped[str] = mapped_column(
        ForeignKey("verification_records.verification_id", ondelete="CASCADE"),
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
    amendment_id: Mapped[str | None] = mapped_column(
        ForeignKey("amendment_records.amendment_id", ondelete="RESTRICT"),
        nullable=True,
    )
    provenance_valid: Mapped[bool] = mapped_column(Boolean, nullable=False)
    injection_flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    role: Mapped[str] = mapped_column(String(50), nullable=False, default="supporting")

    verification: Mapped[VerificationRecord] = relationship(back_populates="evidence_links")
    evidence: Mapped[EvidenceRecord] = relationship(foreign_keys=[evidence_id])
    document: Mapped[Document] = relationship(foreign_keys=[document_id])
    amendment: Mapped[AmendmentRecord | None] = relationship(foreign_keys=[amendment_id])
