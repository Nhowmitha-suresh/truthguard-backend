"""Pydantic v2 schemas for structured claim extraction, normalization, and comparison."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import (
    ClaimType,
    ComparisonType,
    DocumentType,
    EntityType,
    ExtractionMethod,
)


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


class EntityResponse(BaseModel):
    """Identified entity linked to one or more extracted claims."""

    model_config = ConfigDict(extra="forbid")

    entity_id: UUID
    entity_type: EntityType
    original_name: str = Field(min_length=1)
    normalized_name: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class ExtractedClaimCreate(BaseModel):
    """Validated input schema for creating/persisting an extracted claim."""

    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    document_version_id: UUID
    evidence_id: UUID
    subject: str = Field(min_length=1, max_length=255)
    predicate: str = Field(min_length=1, max_length=120)
    object_value: str = Field(min_length=1)
    claim_text: str = Field(min_length=1)
    claim_type: ClaimType
    normalized_value: str | None = Field(default=None, max_length=255)
    normalized_unit: str | None = Field(default=None, max_length=100)
    normalized_date: date | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    extraction_method: ExtractionMethod
    metadata: dict[str, Any] = Field(default_factory=dict)


class ClaimExecutionMetrics(BaseModel):
    """Actual per-claim execution and LLM invocation latency metrics."""

    model_config = ConfigDict(extra="forbid")

    model_name: str
    provider: str | None = None
    llm_latency_ms: int | None = Field(default=None, ge=0)
    claim_processing_time_ms: int | None = Field(default=None, ge=0)
    status: Literal["SUCCESS", "FAILED", "TIMEOUT"]
    retry_count: int = Field(default=0, ge=0)


class ClaimPerformanceSummary(BaseModel):
    """Aggregate claim latency and processing statistics computed from actual timings."""

    model_config = ConfigDict(extra="forbid")

    total_claims: int = Field(ge=0)
    claims_with_llm_timing: int = Field(default=0, ge=0)
    avg_llm_latency_ms: float | None = Field(default=None, ge=0.0)
    min_llm_latency_ms: int | None = Field(default=None, ge=0)
    max_llm_latency_ms: int | None = Field(default=None, ge=0)
    wall_clock_duration_ms: int | None = Field(default=None, ge=0)


class ExtractedClaimResponse(BaseModel):
    """Persisted extracted claim returned by repositories and APIs."""

    model_config = ConfigDict(extra="forbid")

    claim_id: UUID
    document_id: UUID
    document_version_id: UUID
    evidence_id: UUID
    subject: str
    predicate: str
    object_value: str
    claim_text: str
    claim_type: ClaimType
    normalized_value: str | None = None
    normalized_unit: str | None = None
    normalized_date: date | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    extraction_method: ExtractionMethod
    metadata: dict[str, Any] = Field(default_factory=dict)
    execution_metrics: ClaimExecutionMetrics | None = None
    entities: list[EntityResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ClaimListResponse(BaseModel):
    """Paginated list of extracted claims."""

    model_config = ConfigDict(extra="forbid")

    items: list[ExtractedClaimResponse]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    performance_summary: ClaimPerformanceSummary | None = None


class ClaimExtractionRequest(BaseModel):
    """Optional configuration for triggering claim extraction on a document."""

    model_config = ConfigDict(extra="forbid")

    use_llm: bool = Field(
        default=True,
        description=(
            "Allow LLM-assisted extraction when LLM_MODE=live (ignored in deterministic mode)."
        ),
    )


class ClaimExtractionResponse(BaseModel):
    """Summary returned after extracting claims from a document's evidence records."""

    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    evidence_processed: int = Field(ge=0)
    ignored_injection_evidence: int = Field(ge=0)
    extracted_count: int = Field(ge=0)
    saved_count: int = Field(ge=0)
    skipped_duplicates: int = Field(ge=0)
    items: list[ExtractedClaimResponse]
    performance_summary: ClaimPerformanceSummary | None = None


class ComparisonEligibilityChecks(BaseModel):
    """Deterministic pre-comparison compatibility and provenance checks."""

    model_config = ConfigDict(extra="forbid")

    provenance_valid: bool
    injection_free: bool
    subjects_compatible: bool
    predicates_compatible: bool
    units_compatible: bool
    validity_overlapping: bool
    eligible_for_contradiction: bool
    reasons: list[str] = Field(default_factory=list)


class CrossDocumentClaimComparison(BaseModel):
    """Traceable deterministic comparison result between two persisted or candidate claims."""

    model_config = ConfigDict(extra="forbid")

    comparison_id: str = Field(min_length=1)
    claim_a_id: str = Field(min_length=1)
    claim_b_id: str = Field(min_length=1)
    evidence_a_id: str | None = None
    evidence_b_id: str | None = None
    document_a_id: str = Field(min_length=1)
    document_b_id: str = Field(min_length=1)
    version_a_id: str = Field(min_length=1)
    version_b_id: str = Field(min_length=1)
    comparison_type: ComparisonType
    is_duplicate_claim: bool = False
    normalized_subject: str = Field(min_length=1)
    normalized_predicate: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    eligibility: ComparisonEligibilityChecks
    as_of_date: date | None = None

    def to_legacy_claim_comparison(self) -> ClaimComparison:
        """Convert to the Phase 0 ClaimComparison contract."""
        return ClaimComparison(
            comparison_id=self.comparison_id,
            claim_a_id=self.claim_a_id,
            claim_b_id=self.claim_b_id,
            comparison_type=self.comparison_type,
            entity=self.normalized_subject,
            attribute=self.normalized_predicate,
            rationale=self.rationale,
            temporally_overlapping=self.eligibility.validity_overlapping,
            authority_conflict=(
                self.comparison_type
                in {
                    ComparisonType.DIRECT_CONTRADICTION,
                    ComparisonType.PARTIAL_CONTRADICTION,
                }
            ),
        )


class ClaimCompareRequest(BaseModel):
    """Request payload for comparing claims across documents."""

    model_config = ConfigDict(extra="forbid")

    claim_ids: list[UUID] = Field(min_length=2, max_length=50)
    as_of_date: date | None = None


class ClaimCompareResponse(BaseModel):
    """Deterministic pairwise cross-document claim comparison summary."""

    model_config = ConfigDict(extra="forbid")

    as_of_date: date | None = None
    total_pairs: int = Field(ge=0)
    comparisons: list[CrossDocumentClaimComparison] = Field(default_factory=list)
