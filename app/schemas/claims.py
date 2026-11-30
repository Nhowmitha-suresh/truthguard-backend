"""Pydantic v2 schemas for structured claim extraction, normalization, and comparison."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import ComparisonType, DocumentType, ExtractionMethod


class EvidencePassage(BaseModel):
    """Verbatim source passage tied to document, page, and chunk metadata."""

    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1)
    filename: str = Field(min_length=1)
    version_id: str = Field(min_length=1)
    chunk_id: str = Field(min_length=1)
    page_number: int = Field(ge=1)
    clause_id: str | None = None
    document_type: DocumentType
    effective_date: date | None = None
    passage_text: str = Field(min_length=1)


class ClaimSchema(BaseModel):
    """Structured factual claim extracted from a document chunk."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    version_id: str = Field(min_length=1)
    chunk_id: str = Field(min_length=1)
    page_number: int = Field(ge=1)
    clause_id: str | None = None
    subject: str = Field(min_length=1)
    predicate: str = Field(min_length=1)
    value: Any
    unit: str | None = None
    entity: str = Field(min_length=1)
    attribute: str = Field(min_length=1)
    valid_from: date | None = None
    valid_to: date | None = None
    supporting_text: str = Field(min_length=1)
    extraction_method: ExtractionMethod
    extraction_confidence: float = Field(ge=0.0, le=1.0)
    ambiguous_date_flagged: bool = False

    @model_validator(mode="after")
    def validate_validity_window(self) -> ClaimSchema:
        if self.valid_from and self.valid_to and self.valid_to < self.valid_from:
            raise ValueError("valid_to cannot precede valid_from")
        return self


class NormalizedClaim(BaseModel):
    """Normalized representation used by deterministic comparison and temporal engines."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    document_type: DocumentType
    authority_rank: int = Field(ge=0)
    page_number: int = Field(ge=1)
    clause_id: str | None = None
    normalized_entity: str = Field(min_length=1)
    normalized_attribute: str = Field(min_length=1)
    normalized_value: str | int | float | bool
    normalized_unit: str | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    supporting_text: str = Field(min_length=1)
    source_claim: ClaimSchema


class ClaimComparison(BaseModel):
    """Structured comparison result between two normalized claims."""

    model_config = ConfigDict(extra="forbid")

    comparison_id: str = Field(min_length=1)
    claim_a_id: str = Field(min_length=1)
    claim_b_id: str = Field(min_length=1)
    comparison_type: ComparisonType
    entity: str = Field(min_length=1)
    attribute: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    temporally_overlapping: bool
    authority_conflict: bool = False


class ExtractionErrorRecord(BaseModel):
    """Recorded extraction or verbatim validation failure (rejected before verification)."""

    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1)
    chunk_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    raw_supporting_text: str = ""
    method: ExtractionMethod
