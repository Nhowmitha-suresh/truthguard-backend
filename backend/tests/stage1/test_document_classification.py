"""Tests for deterministic document classification."""

import pytest

from app.schemas.enums import DocumentType, ExtractionMethod
from app.services.document_classification import (
    classify_document,
    get_authority_rank,
)


@pytest.mark.parametrize(
    ("text", "expected_type"),
    [
        (
            "Amendment No. 2 to the existing agreement.",
            DocumentType.AMENDMENT,
        ),
        (
            "This regulation 42 establishes mandatory requirements.",
            DocumentType.REGULATORY,
        ),
        (
            "This agreement is made between the parties.",
            DocumentType.CONTRACT,
        ),
        (
            "Employee ID: 12345. Employment history follows.",
            DocumentType.EMPLOYEE_RECORD,
        ),
        (
            "Compliance audit findings and corrective action plan.",
            DocumentType.COMPLIANCE_REPORT,
        ),
        (
            "Company policy statement and policy owner details.",
            DocumentType.ORIGINAL_POLICY,
        ),
        (
            "Supporting evidence and proof of payment.",
            DocumentType.SUPPORTING_EVIDENCE,
        ),
    ],
)
def test_classifies_supported_document_types(text, expected_type):
    result = classify_document(text)

    assert result.predicted_type == expected_type
    assert result.confidence > 0.0
    assert result.evidence_span
    assert result.method == ExtractionMethod.RULE_BASED


def test_unknown_document_returns_unknown():
    result = classify_document("The weather is pleasant today. We went for a walk.")

    assert result.predicted_type == DocumentType.UNKNOWN
    assert result.confidence == 0.0
    assert result.evidence_span == ""


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_empty_document_returns_unknown(text):
    result = classify_document(text)

    assert result.predicted_type == DocumentType.UNKNOWN
    assert result.confidence == 0.0


def test_equal_evidence_for_two_types_returns_unknown():
    result = classify_document("This agreement is made. Employee ID: 12345.")

    assert result.predicted_type == DocumentType.UNKNOWN
    assert result.confidence == 0.0


def test_classification_confidence_stays_within_valid_range():
    result = classify_document(
        "Compliance report. Compliance assessment. Compliance review. Compliance audit."
    )

    assert 0.0 <= result.confidence <= 1.0


@pytest.mark.parametrize(
    ("document_type", "expected_rank"),
    [
        (DocumentType.REGULATORY, 70),
        (DocumentType.AMENDMENT, 60),
        (DocumentType.ORIGINAL_POLICY, 50),
        (DocumentType.CONTRACT, 40),
        (DocumentType.COMPLIANCE_REPORT, 30),
        (DocumentType.EMPLOYEE_RECORD, 20),
        (DocumentType.SUPPORTING_EVIDENCE, 10),
        (DocumentType.UNKNOWN, 0),
    ],
)
def test_authority_rank_uses_canonical_mapping(
    document_type,
    expected_rank,
):
    assert get_authority_rank(document_type) == expected_rank
