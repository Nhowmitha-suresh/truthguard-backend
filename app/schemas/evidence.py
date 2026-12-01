"""Pydantic v2 schemas for structured evidence extraction and persistence."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import EvidenceCategory, ExtractionMethod


class ExtractedEvidenceItem(BaseModel):
    """Structured evidence span extracted from a single document chunk prior to persistence."""

    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1)
    version_id: str = Field(min_length=1)
    chunk_id: str = Field(min_length=1)
    evidence_text: str = Field(min_length=1)
    evidence_category: EvidenceCategory
    page_number: int | None = Field(default=None, ge=1)
    start_offset: int | None = Field(default=None, ge=0)
    end_offset: int | None = Field(default=None, gt=0)
    extraction_method: ExtractionMethod
    confidence_score: float | None = Field(default=None, ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_offsets(self) -> ExtractedEvidenceItem:
        if (
            self.start_offset is not None
            and self.end_offset is not None
            and self.end_offset <= self.start_offset
        ):
            raise ValueError("end_offset must be greater than start_offset")
        return self


class EvidenceSchema(BaseModel):
    """Persisted evidence record returned by APIs and repositories."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    version_id: str = Field(min_length=1)
    chunk_id: str = Field(min_length=1)
    evidence_text: str = Field(min_length=1)
    evidence_category: EvidenceCategory
    page_number: int | None = Field(default=None, ge=1)
    start_offset: int | None = Field(default=None, ge=0)
    end_offset: int | None = Field(default=None, gt=0)
    extraction_method: ExtractionMethod
    confidence_score: float | None = Field(default=None, ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class EvidenceListResponse(BaseModel):
    """Paginated evidence listing response."""

    model_config = ConfigDict(extra="forbid")

    items: list[EvidenceSchema]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)


class DocumentEvidenceListResponse(BaseModel):
    """Paginated evidence listing scoped to a single document."""

    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1)
    items: list[EvidenceSchema]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)


class EvidenceExtractionResponse(BaseModel):
    """Summary returned when triggering evidence extraction for a document."""

    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1)
    extracted_count: int = Field(ge=0)
    saved_count: int = Field(ge=0)
    skipped_duplicates: int = Field(ge=0)
    items: list[EvidenceSchema]
