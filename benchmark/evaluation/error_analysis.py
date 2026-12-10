"""Automated error analysis categorizing failures into 15 root-cause buckets."""

from __future__ import annotations

from typing import Any

ERROR_CATEGORIES: tuple[str, ...] = (
    "EXTRACTION_FAILURE",
    "MISSING_EVIDENCE",
    "INCORRECT_CLAIM_NORMALIZATION",
    "SEMANTIC_COMPARISON_FAILURE",
    "FALSE_CONTRADICTION",
    "MISSED_CONTRADICTION",
    "INCORRECT_TEMPORAL_INTERPRETATION",
    "INCORRECT_AMENDMENT_LINEAGE",
    "INCORRECT_AUTHORITY_RESOLUTION",
    "GRAPH_RELATIONSHIP_ERROR",
    "UNSUPPORTED_AI_EXPLANATION",
    "INCORRECT_ABSTENTION",
    "WORKFLOW_FAILURE",
    "API_FAILURE",
    "DATABASE_INTEGRITY_FAILURE",
)


def _classify_case_error(
    case: dict[str, Any],
    out: dict[str, Any],
    expected_verdict: str,
    actual_verdict: str,
) -> tuple[str, str, str]:
    """Return (error_category, failure_stage, root_cause_hypothesis)."""
    if out.get("api_error"):
        return "API_FAILURE", "API_CALL", str(out["api_error"])
    if out.get("workflow_failed"):
        return "WORKFLOW_FAILURE", "WORKFLOW_ENGINE", str(out.get("workflow_error") or "Workflow failure")
    if out.get("upload_failed_count", 0) > 0:
        return "EXTRACTION_FAILURE", "DOCUMENT_INGESTION", "One or more documents failed ingestion/extraction."

    scen = case.get("scenario_type", "")
    reason_codes = set(out.get("reason_codes") or [])
    if "NO_EVIDENCE" in reason_codes and expected_verdict != "INSUFFICIENT_EVIDENCE":
        return "MISSING_EVIDENCE", "EVIDENCE_CLAIM_EXTRACTION", "TruthGuard found zero supporting evidence for a present claim."

    if scen in ("NO_CONTRADICTION", "FALSE_CONTRADICTION", "TEMPORAL_NON_CONFLICT", "DUPLICATE_EVIDENCE") and actual_verdict == "CONTRADICTED":
        return "FALSE_CONTRADICTION", "CLAIM_COMPARISON", "Distinct predicates/units/intervals flagged falsely as contradictory."

    if scen in ("DIRECT_CONTRADICTION", "TEMPORAL_CONFLICT", "COMPLEX_MULTI_DOC") and actual_verdict == "SUPPORTED":
        return "MISSED_CONTRADICTION", "CLAIM_COMPARISON", "True conflict was not detected across documents."

    if scen in ("CONFLICTING_DATES", "TEMPORAL_NON_CONFLICT", "TEMPORAL_CONFLICT"):
        return "INCORRECT_TEMPORAL_INTERPRETATION", "TEMPORAL_REASONING", "Point-in-time as_of_date or date-order semantics diverged from gold expectation."

    if scen in ("AMENDMENT_SUPERSESSION", "RETROACTIVE_AMENDMENT", "RESOLVED_CONTRADICTION", "INCOMPLETE_AMENDMENT", "VERSION_CONFLICT"):
        return "INCORRECT_AMENDMENT_LINEAGE", "AMENDMENT_RESOLUTION", "Amendment parsing, clause matching, or supersession mapping differed from gold lineage."

    if scen == "AUTHORITY_CONFLICT":
        return "INCORRECT_AUTHORITY_RESOLUTION", "AUTHORITY_GATE", "Hierarchy ranking or authority linkage check differed."

    if expected_verdict in ("SUPPORTED", "CONTRADICTED", "PARTIALLY_SUPPORTED") and actual_verdict in ("ABSTAINED", "INSUFFICIENT_EVIDENCE", "AMBIGUOUS", "REVIEW_REQUIRED"):
        return "INCORRECT_ABSTENTION", "ABSTENTION_GATE", "Abstention gate triggered conservatively on a resolvable scenario."

    if out.get("actual_claims_count", 0) < len(case.get("expected_claims") or []):
        return "INCORRECT_CLAIM_NORMALIZATION", "CLAIM_EXTRACTION", "Fewer normalized claims extracted than expected in gold annotation."

    return "SEMANTIC_COMPARISON_FAILURE", "VERIFICATION_REASONING", f"Predicted {actual_verdict} instead of expected {expected_verdict}."


def run_error_analysis(
    cases: list[dict[str, Any]],
    actual_case_outputs: dict[str, dict[str, Any]],
    gold_doc_lookup: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Inspect every incorrect case, classify errors, rank root causes, and suggest priorities."""
    records: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    scenario_errors: dict[str, int] = {}

    for case in cases:
        cid = case["case_id"]
        out = actual_case_outputs.get(cid, {})
        gold_vers = case.get("expected_verification") or []
        if not gold_vers:
            continue
        gv = gold_vers[0]
        exp_8 = gv["expected_verdict"]
        act_8 = out.get("reasoning_classification") or out.get("mapped_8class") or "UNKNOWN"
        act_gate = out.get("verification_decision") or "UNKNOWN"
        gate_ok = act_gate in set(gv.get("acceptable_verification_decisions") or [])

        if exp_8 == act_8 and gate_ok and not out.get("api_error"):
            continue

        cat, stage, cause = _classify_case_error(case, out, exp_8, act_8)
        counts[cat] = counts.get(cat, 0) + 1
        scen = case.get("scenario_type", "UNKNOWN")
        scenario_errors[scen] = scenario_errors.get(scen, 0) + 1

        records.append(
            {
                "case_id": cid,
                "scenario_type": scen,
                "difficulty": case.get("difficulty"),
                "document_ids": case.get("document_ids", []),
                "expected_8class": exp_8,
                "actual_8class": act_8,
                "acceptable_gate_decisions": gv.get("acceptable_verification_decisions", []),
                "actual_gate_decision": act_gate,
                "actual_reason_codes": out.get("reason_codes", []),
                "error_category": cat,
                "failure_stage": stage,
                "potential_root_cause": cause,
                "expected_evidence_quotes": [
                    e.get("exact_quote", "")[:180] for e in (case.get("expected_evidence") or [])[:2]
                ],
                "actual_evidence_quotes": [
                    str(e.get("evidence_text", ""))[:180] for e in (out.get("evidence_sample") or [])[:2]
                ],
                "expected_temporal_intervals": case.get("expected_temporal_intervals", []),
                "doc_types": [
                    gold_doc_lookup[d]["document_type_expected"]
                    for d in case.get("document_ids", [])
                    if d in gold_doc_lookup
                ],
            }
        )

    ranked_categories = [
        {"error_category": k, "count": v}
        for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    ranked_scenarios = [
        {"scenario_type": k, "error_count": v}
        for k, v in sorted(scenario_errors.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    top_priority = ranked_categories[0]["error_category"] if ranked_categories else "NONE"

    return {
        "total_error_cases": len(records),
        "ranked_failure_categories": ranked_categories,
        "most_difficult_scenarios": ranked_scenarios,
        "recommended_first_improvement": (
            f"Prioritize {top_priority} ({ranked_categories[0]['count']} cases)"
            if ranked_categories
            else "No errors detected in evaluated sample."
        ),
        "error_records": records,
    }
