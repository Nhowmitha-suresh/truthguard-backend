"""Pydantic v2 schemas for documents, versions, classification, and chunks."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import (
    DocumentFormat,
    DocumentType,
    ExtractionMethod,
    ProcessingStatus,
)


class ClassificationResult(BaseModel):
    """Explicit evidence-backed classification output for an ingested document."""

    model_config = ConfigDict(extra="forbid")

    predicted_type: DocumentType
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_span: str = Field(default="")
    method: ExtractionMethod


class ChunkSchema(BaseModel):
    """Page- and clause-aware extracted passage."""

    model_config = ConfigDict(extra="forbid")

    chunk_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    version_id: str = Field(min_length=1)
    filename: str = Field(min_length=1)
    page_number: int = Field(ge=1)
    clause_id: str | None = None
    char_start: int = Field(ge=0)
    char_end: int = Field(gt=0)
    text: str = Field(min_length=1)
    injection_flagged: bool = False
    injection_patterns: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_char_offsets(self) -> ChunkSchema:
        if self.char_end <= self.char_start:
            raise ValueError("char_end must be greater than char_start")
        return self


class DocumentVersionSchema(BaseModel):
    """Immutable version metadata for an uploaded document."""

    model_config = ConfigDict(extra="forbid")

    version_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    version_label: str = Field(min_length=1)
    effective_date: date | None = None
    supersedes_version_id: str | None = None
    created_at: datetime


class DocumentSummary(BaseModel):
    """API summary representation of an ingested document."""

    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1)
    filename: str = Field(min_length=1)
    file_format: DocumentFormat
    file_size_bytes: int = Field(ge=0)
    sha256: str = Field(min_length=64, max_length=64)
    document_type: DocumentType
    classification_confidence: float = Field(ge=0.0, le=1.0)
    classification_method: ExtractionMethod
    authority_rank: int = Field(ge=0)
    status: ProcessingStatus
    effective_date: date | None = None
    version_label: str = "v1"
    is_duplicate_of: str | None = None
    error_message: str | None = None
    chunk_count: int = Field(default=0, ge=0)
    claim_count: int = Field(default=0, ge=0)
    conflict_count: int = Field(default=0, ge=0)
    agreement_count: int = Field(default=0, ge=0)
    supersession_count: int = Field(default=0, ge=0)
    duplicate_count: int = Field(default=0, ge=0)
    temporal_conflict_count: int = Field(default=0, ge=0)
    injection_flagged: bool = False
    is_archived: bool = False
    archived_at: datetime | None = None
    created_at: datetime


class DocumentDetailResponse(DocumentSummary):
    """Detailed view of a document including versions, chunks, and metadata."""

    classification_evidence_span: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    versions: list[DocumentVersionSchema] = Field(default_factory=list)
    chunks: list[ChunkSchema] = Field(default_factory=list)


class DocumentUploadItemResult(BaseModel):
    """Outcome for a single uploaded file within a batch upload request."""

    model_config = ConfigDict(extra="forbid")

    filename: str
    document_id: str | None = None
    status: ProcessingStatus
    document_type: DocumentType | None = None
    is_duplicate: bool = False
    workflow_id: str | None = None
    embedding_status: str | None = None
    error_message: str | None = None


class DocumentUploadResponse(BaseModel):
    """Response returned by POST /api/documents/upload."""

    model_config = ConfigDict(extra="forbid")

    uploaded_count: int = Field(ge=0)
    duplicate_count: int = Field(default=0, ge=0)
    failed_count: int = Field(ge=0)
    items: list[DocumentUploadItemResult]


class DocumentListResponse(BaseModel):
    """Paginated document listing response."""

    model_config = ConfigDict(extra="forbid")

    items: list[DocumentSummary]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)


class DocumentVersionListResponse(BaseModel):
    """Ordered version history response for a document."""

    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1)
    items: list[DocumentVersionSchema]
    total: int = Field(ge=0)


class DocumentChunkItem(ChunkSchema):
    """Chunk representation enriched with its 0-based order index within the document."""

    chunk_index: int = Field(ge=0)


class DocumentChunkListResponse(BaseModel):
    """Paginated chunk listing response for a document."""

    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1)
    items: list[DocumentChunkItem]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=200)


class DocumentArchiveRequest(BaseModel):
    """Archive or restore state toggle for an existing document."""

    model_config = ConfigDict(extra="forbid")

    archived: bool = True
