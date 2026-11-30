"""Stage 0 tests for Pydantic v2 schemas, enums, contracts, and configuration."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import RetrievalWeights, Settings
from app.schemas import (
    ABSTENTION_PRECEDENCE,
    DOCUMENT_AUTHORITY_RANK,
    AbstentionReasonCode,
    AmendmentFlag,
    AmendmentOperation,
    AmendmentRecordSchema,
    ChunkSchema,
    ClaimSchema,
    ComparisonType,
    DocumentType,
    ExecutionMode,
    ExtractionMethod,
    GraphEdgeSchema,
    GraphEdgeType,
    GraphNodeSchema,
    GraphNodeType,
    HumanReviewDecision,
    HumanReviewDecisionRequest,
    RelationshipBasis,
    RetrievalScoreBreakdown,
    VerificationDecision,
)


def test_required_enums_and_precedence_completeness() -> None:
    assert len(VerificationDecision) == 6
    assert len(DocumentType) == 8
    assert len(ComparisonType) == 7
    assert len(AmendmentOperation) == 6
    assert len(AbstentionReasonCode) == 14
    assert set(ABSTENTION_PRECEDENCE) == set(AbstentionReasonCode)
    assert len(ABSTENTION_PRECEDENCE) == len(AbstentionReasonCode)
    assert (
        DOCUMENT_AUTHORITY_RANK[DocumentType.REGULATORY]
        > DOCUMENT_AUTHORITY_RANK[DocumentType.ORIGINAL_POLICY]
    )
    assert DOCUMENT_AUTHORITY_RANK[DocumentType.UNKNOWN] == 0


def test_execution_mode_display_labels() -> None:
    assert ExecutionMode.LIVE_LLM.display_label == "Live LLM"
    assert ExecutionMode.DETERMINISTIC.display_label == "Deterministic test mode"


def test_chunk_schema_rejects_invalid_offsets() -> None:
    with pytest.raises(ValidationError):
        ChunkSchema(
            chunk_id="c1",
            document_id="d1",
            version_id="v1",
            filename="policy.docx",
            page_number=1,
            clause_id="4.2",
            char_start=50,
            char_end=10,
            text="Remote work is 2 days.",
        )


def test_claim_schema_rejects_invalid_validity_window_and_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ClaimSchema(
            claim_id="cl1",
            document_id="d1",
            version_id="v1",
            chunk_id="c1",
            page_number=1,
            clause_id="5.1",
            subject="Employees",
            predicate="entitled_to",
            value=20,
            unit="days",
            entity="Employee",
            attribute="annual_leave",
            valid_from=date(2025, 6, 1),
            valid_to=date(2025, 1, 1),
            supporting_text="Employees are entitled to 20 days of annual leave.",
            extraction_method=ExtractionMethod.RULE_BASED,
            extraction_confidence=0.9,
        )

    with pytest.raises(ValidationError):
        ClaimSchema(
            claim_id="cl2",
            document_id="d1",
            version_id="v1",
            chunk_id="c1",
            page_number=1,
            subject="Employees",
            predicate="entitled_to",
            value=20,
            entity="Employee",
            attribute="annual_leave",
            supporting_text="Employees are entitled to 20 days.",
            extraction_method=ExtractionMethod.RULE_BASED,
            extraction_confidence=0.9,
            unexpected_extra="forbidden",
        )


def test_amendment_and_graph_schemas() -> None:
    amendment = AmendmentRecordSchema(
        amendment_id="am1",
        amendment_document_id="doc_am1",
        amendment_filename="Amendment_01.docx",
        target_document_id="doc_pol1",
        target_document_ref="HR Policy v1",
        target_clause="4.2",
        original_value=2,
        new_value=3,
        unit="days",
        operation=AmendmentOperation.MODIFY,
        effective_date=date(2025, 3, 1),
        source_reference="Clause 4.2 changes from 2 to 3 days.",
        page_number=1,
        extraction_method=ExtractionMethod.RULE_BASED,
        confidence=0.9,
        flags=[],
    )
    assert amendment.operation == AmendmentOperation.MODIFY
    assert AmendmentFlag.DATE_MISSING.value == "DATE_MISSING"

    node = GraphNodeSchema(
        node_id="doc_1",
        node_type=GraphNodeType.DOCUMENT,
        label="HR_Policy_v1.docx",
    )
    edge = GraphEdgeSchema(
        source_id="am_1",
        target_id="clause_4_2",
        relationship_type=GraphEdgeType.AMENDS,
        relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE,
        evidence_reference="Amendment_01.docx p.1",
        timestamp=datetime.now(UTC),
    )
    assert node.node_type == GraphNodeType.DOCUMENT
    assert edge.relationship_basis == RelationshipBasis.EXPLICIT_REFERENCE


def test_human_review_request_requires_non_blank_explanation() -> None:
    with pytest.raises(ValidationError):
        HumanReviewDecisionRequest(
            decision=HumanReviewDecision.APPROVE,
            explanation="   ",
        )
    req = HumanReviewDecisionRequest(
        decision=HumanReviewDecision.APPROVE,
        explanation="Verified against signed board policy.",
        reviewer_id="lead_auditor",
    )
    assert req.decision == HumanReviewDecision.APPROVE


def test_retrieval_weights_must_sum_to_one() -> None:
    valid = RetrievalWeights()
    weight_sum = valid.semantic + valid.keyword + valid.graph + valid.authority + valid.temporal
    assert abs(weight_sum - 1.0) < 1e-6

    with pytest.raises(ValidationError):
        RetrievalWeights(semantic=0.8, keyword=0.8)

    breakdown = RetrievalScoreBreakdown(
        semantic_score=0.9,
        keyword_score=0.5,
        graph_proximity=1.0,
        authority_score=0.7,
        temporal_validity=1.0,
        combined_ranking_signal=0.785,
    )
    assert "not a truth probability" in breakdown.note.lower()


def test_settings_execution_mode_and_url_normalization(tmp_path: Path) -> None:
    s = Settings(
        LLM_MODE="live",
        LLM_BASE_URL="http://localhost:11434/v1/",
        UPLOAD_DIR=tmp_path / "up",
    )
    assert s.execution_mode == ExecutionMode.LIVE_LLM
    assert s.LLM_BASE_URL == "http://localhost:11434/v1"
