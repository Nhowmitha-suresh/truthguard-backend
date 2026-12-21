"""SQLAlchemy ORM model for traceable extracted document evidence."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    CheckConstraint,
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
    from app.database.models.document import Document, DocumentChunk, DocumentVersion


class EvidenceRecord(Base):
    """Canonical record for an extracted, source-traceable evidence span."""

    __tablename__ = "evidence_records"
    __table_args__ = (
        UniqueConstraint("chunk_id", "evidence_sha256", name="uq_evidence_chunk_hash"),
        CheckConstraint(
            "confidence_score IS NULL OR (confidence_score >= 0.0 AND confidence_score <= 1.0)",
            name="ck_evidence_confidence_range",
        ),
        CheckConstraint(
            "start_offset IS NULL OR start_offset >= 0",
            name="ck_evidence_start_non_negative",
        ),
        CheckConstraint(
            "end_offset IS NULL OR start_offset IS NULL OR end_offset > start_offset",
            name="ck_evidence_offset_order",
        ),
        Index("ix_evidence_records_document_id", "document_id"),
        Index("ix_evidence_records_version_id", "version_id"),
        Index("ix_evidence_records_chunk_id", "chunk_id"),
        Index("ix_evidence_records_category", "evidence_category"),
    )

    evidence_id: Mapped[str] = mapped_column(String(36), primary_key=True)

    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.document_id", ondelete="CASCADE"),
        nullable=False,
    )
    version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.version_id", ondelete="CASCADE"),
        nullable=False,
    )
    chunk_id: Mapped[str] = mapped_column(
        ForeignKey("document_chunks.chunk_id", ondelete="CASCADE"),
        nullable=False,
    )

    evidence_text: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_category: Mapped[str] = mapped_column(String(50), nullable=False)

    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    start_offset: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_offset: Mapped[int | None] = mapped_column(Integer, nullable=True)

    extraction_method: Mapped[str] = mapped_column(String(50), nullable=False)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)

    evidence_metadata: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    document: Mapped[Document] = relationship(back_populates="evidence_records")
    version: Mapped[DocumentVersion] = relationship(back_populates="evidence_records")
    chunk: Mapped[DocumentChunk] = relationship(back_populates="evidence_records")
    extracted_claims: Mapped[list[ExtractedClaim]] = relationship(
        back_populates="evidence",
        cascade="all, delete-orphan",
    )
