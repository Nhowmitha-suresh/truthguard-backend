"""Unit tests for accuracy, conflict, graph, verification, calibration & error-analysis metrics."""

from __future__ import annotations

from benchmark.evaluation.calibration import compute_calibration
from benchmark.evaluation.conflict_metrics import evaluate_conflicts
from benchmark.evaluation.error_analysis import run_error_analysis
from benchmark.evaluation.graph_metrics import evaluate_graph
from benchmark.evaluation.metrics_core import binary_metrics, multiclass_metrics
from benchmark.evaluation.verification_metrics import (
    evaluate_verification_and_grounding,
)


def test_binary_and_multiclass_metrics() -> None:
    bm = binary_metrics(tp=8, fp=2, tn=9, fn=1)
    assert bm["precision"] == 0.8
    assert round(bm["recall"], 4) == round(8 / 9, 4)
    assert round(bm["false_positive_rate"], 4) == round(2 / 11, 4)

    mc = multiclass_metrics(["SUPPORTED", "CONTRADICTED", "AMBIGUOUS"], ["SUPPORTED", "CONTRADICTED", "SUPPORTED"], ["SUPPORTED", "CONTRADICTED", "AMBIGUOUS"])
    assert mc["accuracy"] == 0.6667
    assert mc["confusion_matrix"]["AMBIGUOUS"]["SUPPORTED"] == 1


def test_conflict_verification_graph_calibration_and_error_analysis() -> None:
    cases = [
        {
            "case_id": "c1",
            "scenario_type": "DIRECT_CONTRADICTION",
            "split": "dev",
            "document_ids": ["d1", "d2"],
            "expected_claims": [],
            "expected_conflicts": [{"conflict_exists": True, "conflict_category": "NUMERIC"}],
            "expected_verification": [
                {
                    "expected_verdict": "CONTRADICTED",
                    "acceptable_verification_decisions": ["CONTRADICTED"],
                    "requires_abstention": False,
                    "requires_human_review": False,
                }
            ],
            "expected_graph_nodes": [{"node_id": "n1", "node_type": "DOCUMENT"}, {"node_id": "n2", "node_type": "DOCUMENT"}],
            "expected_graph_edges": [{"relationship_type": "CONTRADICTS", "expected_status": "REQUIRED"}],
        },
        {
            "case_id": "c2",
            "scenario_type": "FALSE_CONTRADICTION",
            "split": "test",
            "document_ids": ["d3", "d4"],
            "expected_claims": [],
            "expected_conflicts": [{"conflict_exists": False, "conflict_category": "UNIT_EQUIVALENT"}],
            "expected_verification": [
                {
                    "expected_verdict": "SUPPORTED",
                    "acceptable_verification_decisions": ["VERIFIED"],
                    "requires_abstention": False,
                    "requires_human_review": False,
                }
            ],
            "expected_graph_nodes": [{"node_id": "n3", "node_type": "DOCUMENT"}, {"node_id": "n4", "node_type": "DOCUMENT"}],
            "expected_graph_edges": [{"relationship_type": "CONTRADICTS", "expected_status": "FORBIDDEN"}],
        },
    ]
    doc_map = {"d1": "u1", "d2": "u2", "d3": "u3", "d4": "u4"}
    actual_outputs = {
        "c1": {
            "verification_decision": "CONTRADICTED",
            "reasoning_classification": "CONTRADICTED",
            "reason_codes": [],
            "review_required": False,
            "injection_flagged": False,
            "comparisons": [{"comparison_type": "DIRECT_CONTRADICTION"}],
            "reasoning_record": {"evidence_links": [{"evidence_id": "e1", "document_id": "u1"}], "explanation": {"reasoning_summary": "Mismatch"}},
        },
        "c2": {
            "verification_decision": "CONTRADICTED",
            "reasoning_classification": "CONTRADICTED",
            "reason_codes": [],
            "review_required": False,
            "injection_flagged": False,
            "comparisons": [],
            "reasoning_record": {"evidence_links": [], "explanation": {"reasoning_summary": "Bad"}},
        },
    }
    cf = evaluate_conflicts(cases, actual_outputs)
    assert cf["tp"] == 1 and cf["fp"] == 1

    vr = evaluate_verification_and_grounding(cases, actual_outputs)
    assert vr["classification_8class"]["accuracy"] == 0.5
    assert vr["ai_grounding"]["fabricated_citation_count"] == 0

    graph = {
        "nodes": [
            {"node_id": "doc:u1", "node_type": "DOCUMENT", "metadata": {}},
            {"node_id": "doc:u2", "node_type": "DOCUMENT", "metadata": {}},
            {"node_id": "doc:u3", "node_type": "DOCUMENT", "metadata": {}},
            {"node_id": "doc:u4", "node_type": "DOCUMENT", "metadata": {}},
        ],
        "edges": [
            {
                "source_id": "doc:u1",
                "target_id": "doc:u2",
                "relationship_type": "CONTRADICTS",
                "relationship_basis": "DIRECT_CONTRADICTION",
                "evidence_reference": "ev1",
            },
            {
                "source_id": "doc:u3",
                "target_id": "doc:u4",
                "relationship_type": "CONTRADICTS",
                "relationship_basis": "DIRECT_CONTRADICTION",
                "evidence_reference": "ev2",
            },
        ],
    }
    gr = evaluate_graph(cases, graph, doc_map)
    assert gr["forbidden_edge_checks"] == 1
    assert gr["forbidden_edge_false_positives"] == 1

    cal = compute_calibration([(0.9, 1), (0.8, 0)], num_bins=5)
    assert cal["available"] is True and cal["brier_score"] is not None

    err = run_error_analysis(cases, actual_outputs, {})
    assert err["total_error_cases"] == 1
    assert err["ranked_failure_categories"][0]["error_category"] == "FALSE_CONTRADICTION"
