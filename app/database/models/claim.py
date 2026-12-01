"""SQLAlchemy ORM models for extracted claims and identified entities."""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.models.document import utc_now

if TYPE_CHECKING:
    from app.database.models.document import Document, DocumentVersion
    from app.database.models.evidence import EvidenceRecord


claim_entities = Table(
    "claim_entities",
    Base.metadata,
    Column(
        "claim_id",
        String(36),
        ForeignKey("extracted_claims.claim_id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "entity_id",
        String(36),
        ForeignKey("entities.entity_id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class EntityRecord(Base):
    """Canonical identified entity normalized conservatively for cross-claim linkage."""

    __tablename__ = "entities"
    __table_args__ = (
        UniqueConstraint("entity_type", "normalized_name", name="uq_entity_type_normalized_name"),
        Index("ix_entities_entity_type", "entity_type"),
        Index("ix_entities_normalized_name", "normalized_name"),
    )

    entity_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    original_name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(255), nullable=False)
    entity_metadata: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    claims: Mapped[list[ExtractedClaim]] = relationship(
        secondary=claim_entities,
        back_populates="entities",
    )


class ExtractedClaim(Base):
    """Structured claim extracted from a persisted EvidenceRecord with full provenance."""

    __tablename__ = "extracted_claims"
    __table_args__ = (
        UniqueConstraint("evidence_id", "claim_sha256", name="uq_claim_evidence_hash"),
        CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name="ck_extracted_claims_confidence_range",
        ),
        Index("ix_extracted_claims_document_id", "document_id"),
        Index("ix_extracted_claims_document_version_id", "document_version_id"),
        Index("ix_extracted_claims_evidence_id", "evidence_id"),
        Index("ix_extracted_claims_claim_type", "claim_type"),
    )

    claim_id: Mapped[str] = mapped_column(String(36), primary_key=True)

    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.document_id", ondelete="CASCADE"),
        nullable=False,
    )
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.version_id", ondelete="CASCADE"),
        nullable=False,
    )
    evidence_id: Mapped[str] = mapped_column(
        ForeignKey("evidence_records.evidence_id", ondelete="CASCADE"),
        nullable=False,
    )

    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    predicate: Mapped[str] = mapped_column(String(120), nullable=False)
    object_value: Mapped[str] = mapped_column(Text, nullable=False)
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)
    claim_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    claim_type: Mapped[str] = mapped_column(String(50), nullable=False)

    normalized_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    normalized_unit: Mapped[str | None] = mapped_column(String(100), nullable=True)
    normalized_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    extraction_method: Mapped[str] = mapped_column(String(50), nullable=False)
    claim_metadata: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    document: Mapped[Document] = relationship(back_populates="extracted_claims")
    version: Mapped[DocumentVersion] = relationship(back_populates="extracted_claims")
    evidence: Mapped[EvidenceRecord] = relationship(back_populates="extracted_claims")
    entities: Mapped[list[EntityRecord]] = relationship(
        secondary=claim_entities,
        back_populates="claims",
    )
