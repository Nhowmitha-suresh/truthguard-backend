"""SQLAlchemy ORM models for validated document relationships and amendment records."""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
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


class DocumentRelationship(Base):
    """Evidence-backed semantic/legal relationship with strict typed foreign keys.

    Exactly one typed source FK and one typed target FK must be populated, alongside
    a mandatory evidence_id foreign key so no unchecked polymorphic IDs or
    unprovenanced edges can exist in persistence.
    """

    __tablename__ = "document_relationships"
    __table_args__ = (
        UniqueConstraint("relationship_sha256", name="uq_doc_relationship_sha256"),
        CheckConstraint(
            "(CASE WHEN source_document_id IS NOT NULL THEN 1 ELSE 0 END) + "
            "(CASE WHEN source_version_id IS NOT NULL THEN 1 ELSE 0 END) + "
            "(CASE WHEN source_claim_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="ck_doc_rel_single_source",
        ),
        CheckConstraint(
            "(CASE WHEN target_document_id IS NOT NULL THEN 1 ELSE 0 END) + "
            "(CASE WHEN target_version_id IS NOT NULL THEN 1 ELSE 0 END) + "
            "(CASE WHEN target_claim_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="ck_doc_rel_single_target",
        ),
        CheckConstraint(
            "source_clause_id IS NULL OR source_document_id IS NOT NULL",
            name="ck_doc_rel_source_clause_requires_doc",
        ),
        CheckConstraint(
            "target_clause_id IS NULL OR target_document_id IS NOT NULL",
            name="ck_doc_rel_target_clause_requires_doc",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)",
            name="ck_doc_rel_confidence_range",
        ),
        CheckConstraint(
            "source_claim_id IS NULL OR target_claim_id IS NULL OR "
            "source_claim_id != target_claim_id",
            name="ck_doc_rel_no_claim_self_loop",
        ),
        CheckConstraint(
            "source_version_id IS NULL OR target_version_id IS NULL OR "
            "source_version_id != target_version_id",
            name="ck_doc_rel_no_version_self_loop",
        ),
        Index("ix_doc_rel_type", "relationship_type"),
        Index("ix_doc_rel_evidence_id", "evidence_id"),
        Index("ix_doc_rel_source_doc", "source_document_id"),
        Index("ix_doc_rel_target_doc", "target_document_id"),
        Index("ix_doc_rel_source_claim", "source_claim_id"),
        Index("ix_doc_rel_target_claim", "target_claim_id"),
    )

    relationship_id: Mapped[str] = mapped_column(String(36), primary_key=True)

    # Typed source entity FKs (exactly one non-null)
    source_document_id: Mapped[str | None] = mapped_column(
        ForeignKey("documents.document_id", ondelete="CASCADE"),
        nullable=True,
    )
    source_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("document_versions.version_id", ondelete="CASCADE"),
        nullable=True,
    )
    source_claim_id: Mapped[str | None] = mapped_column(
        ForeignKey("extracted_claims.claim_id", ondelete="CASCADE"),
        nullable=True,
    )
    source_clause_id: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Typed target entity FKs (exactly one non-null)
    target_document_id: Mapped[str | None] = mapped_column(
        ForeignKey("documents.document_id", ondelete="CASCADE"),
        nullable=True,
    )
    target_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("document_versions.version_id", ondelete="CASCADE"),
        nullable=True,
    )
    target_claim_id: Mapped[str | None] = mapped_column(
        ForeignKey("extracted_claims.claim_id", ondelete="CASCADE"),
        nullable=True,
    )
    target_clause_id: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Mandatory validated evidence provenance
    evidence_id: Mapped[str] = mapped_column(
        ForeignKey("evidence_records.evidence_id", ondelete="CASCADE"),
        nullable=False,
    )
    evidence_reference: Mapped[str] = mapped_column(Text, nullable=False)

    relationship_type: Mapped[str] = mapped_column(String(50), nullable=False)
    relationship_basis: Mapped[str] = mapped_column(String(50), nullable=False)
    relationship_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    relationship_metadata: Mapped[dict] = mapped_column(
        "metadata", JSON, nullable=False, default=dict
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    source_document: Mapped[Document | None] = relationship(
        foreign_keys=[source_document_id],
    )
    target_document: Mapped[Document | None] = relationship(
        foreign_keys=[target_document_id],
    )
    source_version: Mapped[DocumentVersion | None] = relationship(
        foreign_keys=[source_version_id],
    )
    target_version: Mapped[DocumentVersion | None] = relationship(
        foreign_keys=[target_version_id],
    )
    source_claim: Mapped[ExtractedClaim | None] = relationship(
        foreign_keys=[source_claim_id],
    )
    target_claim: Mapped[ExtractedClaim | None] = relationship(
        foreign_keys=[target_claim_id],
    )
    evidence: Mapped[EvidenceRecord] = relationship(
        foreign_keys=[evidence_id],
    )


class AmendmentRecord(Base):
    """Immutable extracted amendment linked to source evidence and optional resolved target."""

    __tablename__ = "amendment_records"
    __table_args__ = (
        UniqueConstraint("evidence_id", "amendment_sha256", name="uq_amendment_evidence_hash"),
        CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name="ck_amendment_confidence_range",
        ),
        CheckConstraint(
            "page_number >= 1",
            name="ck_amendment_page_positive",
        ),
        CheckConstraint(
            "expiry_date IS NULL OR effective_date IS NULL OR expiry_date >= effective_date",
            name="ck_amendment_date_order",
        ),
        Index("ix_amendment_records_amendment_doc", "amendment_document_id"),
        Index("ix_amendment_records_target_doc", "target_document_id"),
        Index("ix_amendment_records_effective_date", "effective_date"),
        Index("ix_amendment_records_evidence_id", "evidence_id"),
    )

    amendment_id: Mapped[str] = mapped_column(String(36), primary_key=True)

    amendment_document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.document_id", ondelete="CASCADE"),
        nullable=False,
    )
    amendment_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.version_id", ondelete="CASCADE"),
        nullable=False,
    )
    evidence_id: Mapped[str] = mapped_column(
        ForeignKey("evidence_records.evidence_id", ondelete="CASCADE"),
        nullable=False,
    )
    target_document_id: Mapped[str | None] = mapped_column(
        ForeignKey("documents.document_id", ondelete="SET NULL"),
        nullable=True,
    )

    target_document_ref: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    target_clause: Mapped[str | None] = mapped_column(String(100), nullable=True)
    entity: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attribute: Mapped[str | None] = mapped_column(String(255), nullable=True)

    operation: Mapped[str] = mapped_column(String(50), nullable=False)
    scope: Mapped[str] = mapped_column(String(50), nullable=False, default="clause")

    original_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(100), nullable=True)

    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    source_reference: Mapped[str] = mapped_column(Text, nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    extraction_method: Mapped[str] = mapped_column(String(50), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    flags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    amendment_sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    amendment_document: Mapped[Document] = relationship(
        foreign_keys=[amendment_document_id],
    )
    amendment_version: Mapped[DocumentVersion] = relationship(
        foreign_keys=[amendment_version_id],
    )
    target_document: Mapped[Document | None] = relationship(
        foreign_keys=[target_document_id],
    )
    evidence: Mapped[EvidenceRecord] = relationship(
        foreign_keys=[evidence_id],
    )
