"""Unit tests for Phase 1 benchmark evaluator integrity (claim_metrics & evidence_metrics)."""

from __future__ import annotations

from benchmark.evaluation.claim_metrics import evaluate_claims
from benchmark.evaluation.evidence_metrics import evaluate_evidence


def test_claim_evaluator_separates_verb_predicate_from_policy_attribute() -> None:
    cases = [
        {
            "case_id": "c1",
            "document_ids": ["DOC-1"],
            "expected_claims": [
                {
                    "document_id": "DOC-1",
                    "normalized_subject": "vendor invoices",
                    "normalized_predicate": "payment period",
                    "normalized_object": "30",
                    "normalized_unit": "days",
                    "exact_text": (
                        "It is agreed by Alpha Corp. and Beta Ltd. that vendor invoices "
                        "must adhere to the payment period of 30 days."
                    ),
                }
            ],
        }
    ]
    actual_claims = {
        "DOC-1": [
            {
                "document_id": "uuid-1",
                "subject": "It is agreed by Alpha Corp. and Beta Ltd. that vendor invoices payment period",
                "predicate": "must",
                "object_value": "30 days",
                "normalized_value": "30",
                "normalized_unit": "days",
                "claim_text": (
                    "It is agreed by Alpha Corp. and Beta Ltd. that vendor invoices "
                    "must adhere to the payment period of 30 days."
                ),
                "metadata": {"attribute": "payment period"},
            }
        ]
    }
    res = evaluate_claims(cases, actual_claims, {"DOC-1": "uuid-1"})
    assert res["tp"] == 1
    assert res["legacy_predicate_accuracy"] == 0.0
    assert res["attribute_accuracy"] == 1.0
    assert res["predicate_accuracy"] == 1.0
    assert res["canonical_subject_accuracy"] == 1.0


def test_evidence_evaluator_excludes_metadata_headers_from_substantive_fp() -> None:
    cases = [
        {
            "case_id": "c1",
            "document_ids": ["DOC-1"],
            "expected_evidence": [
                {
                    "document_id": "DOC-1",
                    "exact_quote": "Employees have a daily meal cap of 75 USD.",
                    "page_number": 1,
                }
            ],
        }
    ]
    actual_ev = {
        "DOC-1": [
            {
                "document_id": "uuid-1",
                "version_id": "ver-1",
                "chunk_id": "chk-1",
                "page_number": 1,
                "evidence_category": "EFFECTIVE_DATE",
                "evidence_text": "Effective Date: 2025-01-01",
            },
            {
                "document_id": "uuid-1",
                "version_id": "ver-1",
                "chunk_id": "chk-1",
                "page_number": 1,
                "evidence_category": "POLICY_STATEMENT",
                "evidence_text": "Document ID: POL-001",
            },
            {
                "document_id": "uuid-1",
                "version_id": "ver-1",
                "chunk_id": "chk-1",
                "page_number": 1,
                "evidence_category": "POLICY_STATEMENT",
                "evidence_text": "Employees have a daily meal cap of 75 USD.",
            },
            {
                "document_id": "uuid-1",
                "version_id": "ver-1",
                "chunk_id": "chk-1",
                "page_number": 1,
                "evidence_category": "POLICY_STATEMENT",
                "evidence_text": "Extra unannotated substantive sentence.",
            },
        ]
    }
    res = evaluate_evidence(cases, actual_ev, {"DOC-1": "uuid-1"})
    # Unannotated substantive sentence is still counted as FP (never auto-TP)
    assert res["substantive_exact_match"]["tp"] == 1
    assert res["substantive_exact_match"]["fp"] == 1
    assert res["legacy_exact_match"]["fp"] == 3
    assert res["metadata_excluded_count"] == 2


def test_conflict_evaluator_counts_partially_supported_as_partial_conflict() -> None:
    from benchmark.evaluation.conflict_metrics import evaluate_conflicts

    cases = [
        {
            "case_id": "p1",
            "expected_conflicts": [
                {"conflict_exists": True, "conflict_category": "PARTIAL"}
            ],
        },
        {
            "case_id": "n1",
            "expected_conflicts": [
                {"conflict_exists": False, "conflict_category": "NONE"}
            ],
        },
    ]
    outs = {
        "p1": {"verification_decision": "PARTIALLY_SUPPORTED", "reason_codes": [], "comparisons": []},
        "n1": {"verification_decision": "VERIFIED", "reason_codes": [], "comparisons": []},
    }
    res = evaluate_conflicts(cases, outs)
    assert res["by_category"]["PARTIAL"]["tp"] == 1
    assert res["by_category"]["PARTIAL"]["recall"] == 1.0
    assert res["by_category"]["NONE"]["tn"] == 1
