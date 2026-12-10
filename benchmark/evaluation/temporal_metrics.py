"""Temporal reasoning, effective-date extraction, retroactive & supersession metrics."""

from __future__ import annotations

from typing import Any

from benchmark.evaluation.metrics_core import safe_div


def evaluate_temporal(
    cases: list[dict[str, Any]],
    gold_doc_truth: dict[str, dict[str, Any]],
    actual_case_outputs: dict[str, dict[str, Any]],
    actual_doc_details: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Evaluate effective dates, historical queries, interval overlaps, retroactive & supersession."""
    eff_total = eff_hits = 0
    hist_total = hist_hits = 0
    retro_total = retro_hits = 0
    sup_total = sup_hits = 0
    overlap_total = overlap_hits = 0

    for doc_id, gdoc in gold_doc_truth.items():
        if gdoc.get("effective_date"):
            eff_total += 1
            det = actual_doc_details.get(doc_id) or {}
            # Check doc.effective_date or explicit effective date in extracted amendments/claims
            actual_eff = det.get("effective_date")
            if actual_eff == gdoc["effective_date"]:
                eff_hits += 1
            else:
                chunks_txt = " ".join(c.get("text", "") for c in (det.get("chunks") or []))
                if gdoc["effective_date"] in chunks_txt:
                    eff_hits += 1

    for case in cases:
        cid = case["case_id"]
        out = actual_case_outputs.get(cid, {})
        ver_list = case.get("expected_verification") or []
        scen = case.get("scenario_type")

        if scen in (
            "TEMPORAL_NON_CONFLICT",
            "TEMPORAL_CONFLICT",
            "CONFLICTING_DATES",
            "AMENDMENT_SUPERSESSION",
            "RETROACTIVE_AMENDMENT",
            "RESOLVED_CONTRADICTION",
        ):
            hist_total += 1
            ver_dec = out.get("verification_decision")
            acceptable = set(ver_list[0].get("acceptable_verification_decisions") or []) if ver_list else set()
            if ver_dec in acceptable:
                hist_hits += 1

        if scen == "TEMPORAL_CONFLICT":
            overlap_total += 1
            if out.get("verification_decision") in {
                "CONTRADICTED",
                "ABSTAINED",
                "UNRESOLVED",
                "HUMAN_REVIEW_REQUIRED",
            }:
                overlap_hits += 1

        if scen == "RETROACTIVE_AMENDMENT":
            retro_total += 1
            if out.get("amendment_count", 0) >= 1 and out.get("verification_decision") in (
                set(ver_list[0].get("acceptable_verification_decisions") or []) if ver_list else set()
            ):
                retro_hits += 1

        for am in case.get("expected_amendment_relationships") or []:
            sup_total += 1
            if out.get("amendment_count", 0) >= 1:
                if am.get("is_incomplete"):
                    if "AMENDMENT_SCOPE_AMBIGUOUS" in (
                        out.get("reason_codes") or []
                    ) or out.get("verification_decision") in {
                        "HUMAN_REVIEW_REQUIRED",
                        "ABSTAINED",
                        "UNRESOLVED",
                    }:
                        sup_hits += 1
                elif out.get("has_amendment_lineage"):
                    sup_hits += 1

    return {
        "effective_date_detection_total": eff_total,
        "effective_date_accuracy": round(safe_div(eff_hits, eff_total), 4),
        "historical_query_total": hist_total,
        "historical_query_accuracy": round(safe_div(hist_hits, hist_total), 4),
        "interval_overlap_total": overlap_total,
        "interval_overlap_accuracy": round(safe_div(overlap_hits, overlap_total), 4),
        "retroactive_amendment_total": retro_total,
        "retroactive_amendment_accuracy": round(safe_div(retro_hits, retro_total), 4),
        "transaction_time_note": (
            "TruthGuard persists valid-time effective_date/expiry_date and system created_at, "
            "and exposes as_of_date queries; explicit bitemporal transaction-time rollback queries "
            "are not exposed as a separate API parameter."
        ),
        "supersession_total": sup_total,
        "supersession_accuracy": round(safe_div(sup_hits, sup_total), 4),
    }
