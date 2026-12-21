"""SQLAlchemy ORM models for documents, versions, and extracted chunks."""

from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    Boolean,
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

if TYPE_CHECKING:
    from app.database.models.claim import ExtractedClaim
    from app.database.models.evidence import EvidenceRecord
    from app.database.models.temp_session import TemporarySession


def utc_now() -> datetime:
    """Return the current UTC timestamp."""
    return datetime.now(UTC)


class Document(Base):
    """Canonical record for an uploaded source document."""

    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_sha256", "sha256"),
        Index("ix_documents_document_type", "document_type"),
        Index("ix_documents_status", "status"),
        Index("ix_documents_temporary_session_id", "temporary_session_id"),
    )

    document_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_format: Mapped[str] = mapped_column(String(30), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    document_type: Mapped[str] = mapped_column(String(50), nullable=False)
    classification_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    classification_method: Mapped[str] = mapped_column(String(50), nullable=False)
    classification_evidence_span: Mapped[str] = mapped_column(Text, nullable=False, default="")

    authority_rank: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(50), nullable=False)

    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    is_duplicate_of: Mapped[str | None] = mapped_column(
        ForeignKey("documents.document_id"), nullable=True
    )
    temporary_session_id: Mapped[str | None] = mapped_column(
        ForeignKey("temporary_sessions.session_id", ondelete="CASCADE"),
        nullable=True,
        default=None,
    )

    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    claim_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    injection_flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    document_metadata: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    duplicate_of: Mapped["Document | None"] = relationship(
        "Document",
        remote_side="Document.document_id",
        foreign_keys=[is_duplicate_of],
        back_populates="duplicates",
    )

    duplicates: Mapped[list["Document"]] = relationship(
        "Document",
        foreign_keys=[is_duplicate_of],
        back_populates="duplicate_of",
    )

    versions: Mapped[list["DocumentVersion"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="DocumentVersion.created_at",
    )

    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )

    evidence_records: Mapped[list["EvidenceRecord"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )

    extracted_claims: Mapped[list["ExtractedClaim"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )

    temporary_session: Mapped["TemporarySession | None"] = relationship(
        back_populates="documents",
    )


class DocumentVersion(Base):
    """Immutable version metadata for an uploaded document."""

    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("document_id", "version_label"),
        Index("ix_document_versions_document_id", "document_id"),
    )

    version_id: Mapped[str] = mapped_column(String(36), primary_key=True)

    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.document_id", ondelete="CASCADE"),
        nullable=False,
    )

    version_label: Mapped[str] = mapped_column(String(50), nullable=False)
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    supersedes_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("document_versions.version_id"),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    document: Mapped["Document"] = relationship(back_populates="versions")

    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
    )

    evidence_records: Mapped[list["EvidenceRecord"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
    )

    extracted_claims: Mapped[list["ExtractedClaim"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
    )


class DocumentChunk(Base):
    """Page- and clause-aware extracted document passage."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        Index("ix_document_chunks_document_id", "document_id"),
        Index("ix_document_chunks_version_id", "version_id"),
    )

    chunk_id: Mapped[str] = mapped_column(String(36), primary_key=True)

    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.document_id", ondelete="CASCADE"),
        nullable=False,
    )

    version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.version_id", ondelete="CASCADE"),
        nullable=False,
    )

    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    clause_id: Mapped[str | None] = mapped_column(String(100), nullable=True)

    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)

    text: Mapped[str] = mapped_column(Text, nullable=False)

    injection_flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    injection_patterns: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    document: Mapped["Document"] = relationship(back_populates="chunks")
    version: Mapped["DocumentVersion"] = relationship(back_populates="chunks")
    evidence_records: Mapped[list["EvidenceRecord"]] = relationship(
        back_populates="chunk",
        cascade="all, delete-orphan",
    )
