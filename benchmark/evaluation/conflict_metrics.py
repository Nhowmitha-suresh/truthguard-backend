"""Cross-document conflict detection precision, recall, specificity, FPR, FNR, and category breakdown."""

from __future__ import annotations

from typing import Any

from benchmark.evaluation.metrics_core import binary_metrics

_CONFLICT_DECISIONS = frozenset({"CONTRADICTED", "HUMAN_REVIEW_REQUIRED", "PARTIALLY_SUPPORTED"})
_CONFLICT_COMPARISON_TYPES = frozenset({"DIRECT_CONTRADICTION", "PARTIAL_CONTRADICTION"})


def evaluate_conflicts(
    cases: list[dict[str, Any]],
    actual_case_outputs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Evaluate binary conflict detection overall and per conflict category."""
    tp = fp = tn = fn = 0
    by_category: dict[str, list[int]] = {}

    for case in cases:
        cid = case["case_id"]
        out = actual_case_outputs.get(cid, {})
        gold_conflicts = case.get("expected_conflicts") or []
        if not gold_conflicts:
            continue

        # Determine whether gold expects a conflict on this case
        expected_conflict = any(bool(cf.get("conflict_exists")) for cf in gold_conflicts)
        category = gold_conflicts[0].get("conflict_category", "OTHER")
        bucket = by_category.setdefault(category, [0, 0, 0, 0])  # tp, fp, tn, fn

        ver_decision = str(out.get("verification_decision") or "")
        reason_codes = set(out.get("reason_codes") or [])
        cmp_types = {
            c.get("comparison_type")
            for c in (out.get("comparisons") or [])
            if isinstance(c, dict)
        }
        predicted_conflict = bool(
            ver_decision in _CONFLICT_DECISIONS
            or bool(cmp_types & _CONFLICT_COMPARISON_TYPES)
            or bool(reason_codes & {"CRITICAL_CONFLICT_UNRESOLVED", "MULTI_AUTHORITY_CONFLICT"})
        )

        if expected_conflict and predicted_conflict:
            tp += 1
            bucket[0] += 1
        elif not expected_conflict and predicted_conflict:
            fp += 1
            bucket[1] += 1
        elif not expected_conflict and not predicted_conflict:
            tn += 1
            bucket[2] += 1
        else:
            fn += 1
            bucket[3] += 1

    overall = binary_metrics(tp, fp, tn, fn)
    overall["by_category"] = {
        cat: binary_metrics(*counts) for cat, counts in sorted(by_category.items())
    }
    return overall
