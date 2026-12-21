"""Claim extraction and normalization accuracy metrics."""

from __future__ import annotations

import re
from typing import Any

from benchmark.evaluation.metrics_core import (
    normalize_text,
    prf_counts,
    safe_div,
    token_jaccard,
)

_LEGAL_PREAMBLE_RE = re.compile(
    r"^(?:Standard\s+Terms\s*\([^)]{1,120}\)\s*:\s*|"
    r"It\s+is\s+(?:hereby\s+)?agreed\s+(?:by|between)\s+.{3,220}?\s+that\s+)+",
    re.IGNORECASE,
)


def _strip_preamble(text: str) -> str:
    return _LEGAL_PREAMBLE_RE.sub("", " ".join((text or "").split())).strip()


def _claim_similarity_match(gcl: dict[str, Any], pcl: dict[str, Any]) -> bool:
    """Strict structural match requiring object/value compatibility or high textual alignment."""
    g_obj = normalize_text(str(gcl.get("normalized_object", "")))
    p_obj = normalize_text(str(pcl.get("normalized_value") or pcl.get("object_value") or ""))
    p_text = normalize_text(str(pcl.get("claim_text", "")))

    val_ok = bool(g_obj and (g_obj == p_obj or g_obj in p_text))
    subj_ok = (
        token_jaccard(gcl.get("normalized_subject", ""), pcl.get("subject", "")) >= 0.3
        or token_jaccard(gcl["exact_text"], pcl.get("claim_text", "")) >= 0.35
    )
    return val_ok and subj_ok


def evaluate_claims(
    cases: list[dict[str, Any]],
    actual_claims_by_doc: dict[str, list[dict[str, Any]]],
    doc_id_map: dict[str, str],
) -> dict[str, Any]:
    """Evaluate claim precision/recall/F1 plus legacy and canonical normalized field accuracies."""
    tp = fp = fn = 0
    legacy_subj_hits = canonical_subj_hits = 0
    legacy_pred_hits = attr_hits = 0
    obj_hits = unit_hits = unit_total = 0
    temporal_hits = temporal_total = 0

    for case in cases:
        gold_claims = case.get("expected_claims") or []
        case_doc_ids = case.get("document_ids") or []
        pred_claims: list[dict[str, Any]] = []
        for gdoc_id in case_doc_ids:
            pred_claims.extend(actual_claims_by_doc.get(gdoc_id, []))

        app_to_gold_doc = {doc_id_map[g]: g for g in case_doc_ids if g in doc_id_map}
        used: set[int] = set()

        for gcl in gold_claims:
            g_doc = gcl["document_id"]
            matched_idx = None
            for idx, pcl in enumerate(pred_claims):
                if idx in used:
                    continue
                if app_to_gold_doc.get(str(pcl.get("document_id"))) != g_doc:
                    continue
                if _claim_similarity_match(gcl, pcl):
                    matched_idx = idx
                    break

            if matched_idx is None:
                fn += 1
                continue

            used.add(matched_idx)
            tp += 1
            pcl = pred_claims[matched_idx]
            meta = pcl.get("metadata") or pcl.get("claim_metadata") or {}

            # Legacy subject comparison (raw extracted subject)
            g_subj = normalize_text(gcl.get("normalized_subject", ""))
            p_subj = normalize_text(str(pcl.get("subject", "")))
            if g_subj in p_subj or p_subj in g_subj or token_jaccard(g_subj, p_subj) >= 0.4:
                legacy_subj_hits += 1

            # Canonical subject comparison (preamble-stripped actor phrase or normalized_text)
            p_subj_clean = normalize_text(_strip_preamble(str(pcl.get("subject", ""))))
            p_text_clean = normalize_text(_strip_preamble(str(pcl.get("claim_text", ""))))
            if (
                g_subj
                and (
                    g_subj in p_subj_clean
                    or p_subj_clean in g_subj
                    or token_jaccard(g_subj, p_subj_clean) >= 0.4
                    or g_subj in p_text_clean
                )
            ):
                canonical_subj_hits += 1

            # Legacy predicate comparison (verb vs gold policy attribute)
            g_pred = normalize_text(gcl.get("normalized_predicate", ""))
            p_pred = normalize_text(str(pcl.get("predicate", "")))
            if g_pred and p_pred and (
                g_pred in p_pred or p_pred in g_pred or any(w in p_pred for w in g_pred.split())
            ):
                legacy_pred_hits += 1

            # Canonical attribute/topic comparison (policy attribute in metadata/subject/clause)
            p_attr = normalize_text(
                str(meta.get("attribute") or meta.get("topic") or "")
            )
            if g_pred and (
                (p_attr and (g_pred == p_attr or g_pred in p_attr or p_attr in g_pred))
                or g_pred in p_subj_clean
                or g_pred in p_text_clean
            ):
                attr_hits += 1

            g_obj = normalize_text(str(gcl.get("normalized_object", "")))
            p_obj = normalize_text(str(pcl.get("normalized_value") or pcl.get("object_value") or ""))
            if g_obj == p_obj or g_obj in p_obj:
                obj_hits += 1

            if gcl.get("normalized_unit"):
                unit_total += 1
                g_u = normalize_text(gcl["normalized_unit"])
                p_u = normalize_text(str(pcl.get("normalized_unit") or ""))
                if g_u == p_u or g_u.rstrip("s") == p_u.rstrip("s"):
                    unit_hits += 1

            if gcl.get("valid_from"):
                temporal_total += 1
                p_eff = str(
                    pcl.get("normalized_date")
                    or meta.get("valid_from")
                    or meta.get("effective_from")
                    or ""
                )
                if p_eff == gcl["valid_from"]:
                    temporal_hits += 1

        fp += max(0, len(pred_claims) - len(used))

    summary = prf_counts(tp, fp, fn)
    summary.update(
        {
            "legacy_subject_accuracy": round(safe_div(legacy_subj_hits, tp), 4),
            "canonical_subject_accuracy": round(safe_div(canonical_subj_hits, tp), 4),
            "subject_accuracy": round(safe_div(canonical_subj_hits, tp), 4),
            "legacy_predicate_accuracy": round(safe_div(legacy_pred_hits, tp), 4),
            "attribute_accuracy": round(safe_div(attr_hits, tp), 4),
            "predicate_accuracy": round(safe_div(attr_hits, tp), 4),
            "object_value_accuracy": round(safe_div(obj_hits, tp), 4),
            "unit_accuracy": round(safe_div(unit_hits, unit_total), 4),
            "temporal_field_accuracy": round(safe_div(temporal_hits, temporal_total), 4),
        }
    )
    return summary
