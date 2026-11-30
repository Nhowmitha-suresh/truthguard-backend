"""Pydantic v2 schemas for amendment intelligence and deterministic temporal resolution."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.enums import AmendmentFlag, AmendmentOperation, ExtractionMethod


class AmendmentRecordSchema(BaseModel):
    """Structured amendment extracted from an amendment document."""

    model_config = ConfigDict(extra="forbid")

    amendment_id: str = Field(min_length=1)
    amendment_document_id: str = Field(min_length=1)
    amendment_filename: str = Field(min_length=1)
    target_document_id: str | None = None
    target_document_ref: str = Field(default="")
    target_clause: str | None = None
    entity: str | None = None
    attribute: str | None = None
    original_value: Any = None
    new_value: Any = None
    unit: str | None = None
    operation: AmendmentOperation
    scope: str = Field(default="clause")
    effective_date: date | None = None
    expiry_date: date | None = None
    source_reference: str = Field(min_length=1)
    page_number: int = Field(ge=1)
    extraction_method: ExtractionMethod
    confidence: float = Field(ge=0.0, le=1.0)
    flags: list[AmendmentFlag] = Field(default_factory=list)


class LineageStep(BaseModel):
    """Single historical step in a clause/attribute effective-state trace."""

    model_config = ConfigDict(extra="forbid")

    step_order: int = Field(ge=0)
    source_document_id: str = Field(min_length=1)
    source_filename: str = Field(min_length=1)
    clause_id: str | None = None
    operation: str = Field(min_length=1)
    effective_date: date | None = None
    value: Any = None
    unit: str | None = None
    applied: bool
    note: str = ""


class EffectiveClauseState(BaseModel):
    """Computed effective state for a clause/attribute on a specific date."""

    model_config = ConfigDict(extra="forbid")

    target_document_id: str = Field(min_length=1)
    clause_id: str = Field(min_length=1)
    entity: str
    attribute: str
    as_of_date: date
    effective_value: Any = None
    unit: str | None = None
    is_resolved: bool
    flags: list[AmendmentFlag] = Field(default_factory=list)
    lineage: list[LineageStep] = Field(default_factory=list)


class TemporalResolutionRequest(BaseModel):
    """Query parameters for temporal policy resolution."""

    model_config = ConfigDict(extra="forbid")

    entity: str = Field(min_length=1)
    attribute: str = Field(min_length=1)
    as_of_date: date
    target_document_id: str | None = None


class TemporalResolutionResult(BaseModel):
    """Result returned by the deterministic temporal resolution engine."""

    model_config = ConfigDict(extra="forbid")

    entity: str
    attribute: str
    as_of_date: date
    resolved: bool
    effective_value: Any = None
    unit: str | None = None
    unaffected_clauses: list[str] = Field(default_factory=list)
    applied_amendments: list[AmendmentRecordSchema] = Field(default_factory=list)
    flagged_amendments: list[AmendmentRecordSchema] = Field(default_factory=list)
    lineage: list[LineageStep] = Field(default_factory=list)
    flags: list[AmendmentFlag] = Field(default_factory=list)
    rationale: str = ""
