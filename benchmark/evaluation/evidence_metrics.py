"""Evidence extraction accuracy metrics (exact quote match & relaxed overlap match)."""

from __future__ import annotations

import re
from typing import Any

from benchmark.evaluation.metrics_core import (
    normalize_text,
    prf_counts,
    safe_div,
    token_jaccard,
)

_METADATA_HEADER_RE = re.compile(
    r"^(?:(?:Document\s+(?:ID|Reference|Ref|Type)|Issued|Execution\s+Date|"
    r"Effective(?:\s+Date)?|Authority|Version|Status|Subject|From|To|Date)\s*:|"
    r"TRUTHGUARD\b|Synthetic\s+test\s+data\b)",
    re.IGNORECASE,
)


def _is_metadata_or_header_evidence(pev: dict[str, Any]) -> bool:
    """Identify non-substantive metadata/date/header spans so they are scored separately."""
    cat = str(pev.get("evidence_category") or pev.get("category") or "").upper()
    txt = " ".join(str(pev.get("evidence_text") or "").strip().split())
    if cat == "EFFECTIVE_DATE":
        return True
    if _METADATA_HEADER_RE.match(txt) and len(txt) < 120:
        return True
    return False


def evaluate_evidence(
    cases: list[dict[str, Any]],
    actual_evidence_by_doc: dict[str, list[dict[str, Any]]],
    doc_id_map: dict[str, str],
) -> dict[str, Any]:
    """Compare TruthGuard extracted evidence spans against gold ExpectedEvidence."""
    exact_tp = exact_fp = exact_fn = 0
    relaxed_tp = relaxed_fp = relaxed_fn = 0
    substantive_exact_fp = substantive_relaxed_fp = 0
    metadata_excluded = 0
    page_hits = 0
    clause_hits = 0
    clause_total = 0
    provenance_hits = 0
    total_matched_for_prov = 0

    for case in cases:
        gold_evs = case.get("expected_evidence") or []
        case_doc_ids = case.get("document_ids") or []

        pred_evs: list[dict[str, Any]] = []
        for gdoc_id in case_doc_ids:
            pred_evs.extend(actual_evidence_by_doc.get(gdoc_id, []))

        # Map backend UUID -> synthetic doc_id
        app_to_gold_doc = {doc_id_map[g]: g for g in case_doc_ids if g in doc_id_map}

        used_exact: set[int] = set()
        used_relaxed: set[int] = set()

        for gev in gold_evs:
            g_norm = normalize_text(gev["exact_quote"])
            g_doc = gev["document_id"]

            # Exact normalized substring/equality on matching document
            matched_ex_idx = None
            for idx, pev in enumerate(pred_evs):
                if idx in used_exact:
                    continue
                p_doc = app_to_gold_doc.get(str(pev.get("document_id")))
                p_norm = normalize_text(pev.get("evidence_text", ""))
                if p_doc == g_doc and (g_norm == p_norm or g_norm in p_norm or p_norm in g_norm):
                    matched_ex_idx = idx
                    break
            if matched_ex_idx is not None:
                used_exact.add(matched_ex_idx)
                exact_tp += 1
            else:
                exact_fn += 1

            # Relaxed token-overlap match (>= 0.45 Jaccard or substring) on same doc
            matched_rel_idx = None
            for idx, pev in enumerate(pred_evs):
                if idx in used_relaxed:
                    continue
                p_doc = app_to_gold_doc.get(str(pev.get("document_id")))
                p_txt = pev.get("evidence_text", "")
                if p_doc == g_doc and (
                    token_jaccard(gev["exact_quote"], p_txt) >= 0.45
                    or g_norm in normalize_text(p_txt)
                    or normalize_text(p_txt) in g_norm
                ):
                    matched_rel_idx = idx
                    break

            if matched_rel_idx is not None:
                used_relaxed.add(matched_rel_idx)
                relaxed_tp += 1
                pev = pred_evs[matched_rel_idx]
                total_matched_for_prov += 1
                if pev.get("chunk_id") and pev.get("version_id") and pev.get("document_id"):
                    provenance_hits += 1
                if int(pev.get("page_number") or 0) == int(gev.get("page_number") or 1):
                    page_hits += 1
                if gev.get("clause"):
                    clause_total += 1
                    meta = pev.get("metadata") or {}
                    p_clause = str(meta.get("clause_id") or "")
                    if (
                        gev["clause"].lower() in p_clause.lower()
                        or gev["clause"].lower() in pev.get("evidence_text", "").lower()
                    ):
                        clause_hits += 1
            else:
                relaxed_fn += 1

        exact_fp += max(0, len(pred_evs) - len(used_exact))
        relaxed_fp += max(0, len(pred_evs) - len(used_relaxed))

        for idx, pev in enumerate(pred_evs):
            is_meta = _is_metadata_or_header_evidence(pev)
            if is_meta:
                metadata_excluded += 1
                continue
            if idx not in used_exact:
                substantive_exact_fp += 1
            if idx not in used_relaxed:
                substantive_relaxed_fp += 1

    return {
        "exact_match": prf_counts(exact_tp, exact_fp, exact_fn),
        "relaxed_match": prf_counts(relaxed_tp, relaxed_fp, relaxed_fn),
        "legacy_exact_match": prf_counts(exact_tp, exact_fp, exact_fn),
        "legacy_relaxed_match": prf_counts(relaxed_tp, relaxed_fp, relaxed_fn),
        "substantive_exact_match": prf_counts(exact_tp, substantive_exact_fp, exact_fn),
        "substantive_relaxed_match": prf_counts(relaxed_tp, substantive_relaxed_fp, exact_fn),
        "metadata_excluded_count": metadata_excluded,
        "provenance_accuracy": round(safe_div(provenance_hits, total_matched_for_prov), 4),
        "page_identification_accuracy": round(safe_div(page_hits, total_matched_for_prov), 4),
        "clause_identification_accuracy": round(safe_div(clause_hits, clause_total), 4),
        "unsupported_evidence_citation_rate": round(safe_div(relaxed_fp, relaxed_tp + relaxed_fp), 4),
    }
