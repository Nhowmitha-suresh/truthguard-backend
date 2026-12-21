"""Repeatable held-out model evaluation and baseline vs candidate comparison runner."""

from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models.ai_lab import ModelEvaluation, ModelRegistryEntry, TrainingDataset
from app.database.models.evidence import EvidenceRecord
from app.exceptions import NotFoundError, ValidationError
from app.schemas.ai_lab import (
    ModelEvaluationListResponse,
    ModelEvaluationResponse,
    ModelEvaluationRunRequest,
)
from app.schemas.enums import DOCUMENT_AUTHORITY_RANK, DocumentType, ExtractionMethod
from app.services.claim_extraction import _extract_deterministic_candidates
from app.services.normalization import normalize_date_expression, normalize_quantity_expression
from app.services.temporal_reasoning import (
    _CLAUSE_RE,
    _detect_operation,
    extract_explicit_effective_and_expiry_dates,
)
from training.dataset_loader import generate_synthetic_starter_jsonl
from training.dataset_validator import validate_and_split_jsonl
from training.model_registry import ensure_pretrained_baseline


def _f1_score(tp: int, fp: int, fn: int) -> float | None:
    if tp == 0 and fp == 0 and fn == 0:
        return None
    denom = 2 * tp + fp + fn
    return round((2 * tp) / denom, 4) if denom > 0 else 0.0


def _call_live_ollama_sample(
    *,
    llm_base_url: str,
    ollama_tag: str,
    system_msg: str,
    user_msg: str,
    timeout: float = 30.0,
) -> str | None:
    """Invoke actual OpenAI-compatible Ollama chat endpoint when running in live mode."""
    url = f"{llm_base_url.rstrip('/')}/chat/completions"
    payload = {
        "model": ollama_tag,
        "messages": [
            {"role": "system", "content": system_msg or "You are TruthGuard."},
            {"role": "user", "content": user_msg},
        ],
        "temperature": 0.0,
    }
    try:
        resp = httpx.post(url, json=payload, timeout=timeout)
        if resp.status_code >= 400:
            return None
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            return None
        content = (choices[0].get("message") or {}).get("content")
        return str(content).strip() if content is not None else None
    except Exception:
        return None


def _evaluate_deterministic_sample(
    cat: str,
    user_msg: str,
    expected: str,
) -> tuple[bool, bool, bool, dict[str, int]]:
    """Run real TruthGuard deterministic components on one held-out sample.

    Returns (is_correct, valid_json, fabricated_citation, signal_counters).
    """
    counters = {
        "extract_tp": 0,
        "extract_fp": 0,
        "extract_fn": 0,
        "conflict_tp": 0,
        "conflict_fp": 0,
        "conflict_fn": 0,
        "abst_tp": 0,
        "abst_fp": 0,
        "abst_fn": 0,
        "cit_total": 0,
        "cit_valid": 0,
    }
    try:
        expected_obj = json.loads(expected)
        expects_json = isinstance(expected_obj, dict)
    except Exception:
        expected_obj = None
        expects_json = False

    now = datetime.now(UTC)
    ev = EvidenceRecord(
        evidence_id="eval-ev-1",
        document_id="eval-doc-1",
        version_id="eval-ver-1",
        chunk_id="eval-chunk-1",
        evidence_text=user_msg,
        evidence_category="GENERAL",
        page_number=1,
        start_offset=0,
        end_offset=len(user_msg),
        extraction_method=ExtractionMethod.RULE_BASED.value,
        confidence_score=1.0,
        created_at=now,
        updated_at=now,
    )

    if cat == "CLAIM_EXTRACTION":
        candidates = _extract_deterministic_candidates(ev)
        exp_claims = (expected_obj or {}).get("claims") or []
        exp_val = str(exp_claims[0].get("value", "")).lower() if exp_claims else ""
        exp_unit = (
            str(exp_claims[0].get("unit", "")).lower().replace("_", " ") if exp_claims else ""
        )
        matched = any(
            (
                exp_val
                and (
                    exp_val in str(c.normalized_value or "").lower()
                    or exp_val in c.object_value.lower()
                )
            )
            and (
                not exp_unit
                or exp_unit in str(c.normalized_unit or "").replace("_", " ").lower()
                or exp_unit.split()[-1] in c.object_value.lower()
            )
            for c in candidates
        )
        counters["extract_tp" if matched else "extract_fn"] += 1
        if len(candidates) > max(1, len(exp_claims)):
            counters["extract_fp"] += len(candidates) - max(1, len(exp_claims))
        return matched, bool(candidates), False, counters

    if cat == "CLAIM_NORMALISATION":
        exp_val = str((expected_obj or {}).get("normalized_value", "")).lower()
        exp_unit = str((expected_obj or {}).get("normalized_unit", "")).lower().replace("_", " ")
        qty = normalize_quantity_expression(user_msg)
        candidates = _extract_deterministic_candidates(ev)
        val_ok = bool(
            (qty and exp_val in str(qty.value).lower())
            or any(exp_val in str(c.normalized_value or "").lower() for c in candidates)
        )
        unit_ok = bool(
            (qty and exp_unit.split()[-1] in str(qty.unit or "").lower().replace("_", " "))
            or any(
                exp_unit.split()[-1] in str(c.normalized_unit or "").lower().replace("_", " ")
                for c in candidates
            )
        )
        ok = val_ok and unit_ok
        return ok, val_ok, False, counters

    if cat == "AMENDMENT_DETECTION":
        detected_op = _detect_operation(user_msg)
        clause_m = _CLAUSE_RE.search(user_msg)
        target_clause = f"Section {clause_m.group(1)}" if clause_m else ""
        eff_dt, _exp_dt, _flags = extract_explicit_effective_and_expiry_dates(
            user_msg, fallback_effective_date=None
        )
        exp_op = str((expected_obj or {}).get("operation", "")).upper()
        exp_clause = str((expected_obj or {}).get("target_clause", "")).lower()
        exp_date = str((expected_obj or {}).get("effective_date", ""))
        op_ok = (detected_op.value.upper() == exp_op) or (
            exp_op == "REPLACE" and detected_op.value.upper() in {"REPLACE", "MODIFY"}
        )
        clause_ok = (
            not exp_clause
            or target_clause.lower() in exp_clause
            or exp_clause in target_clause.lower()
            or (clause_m is not None and clause_m.group(1).lower() in exp_clause)
        )
        date_ok = not exp_date or (eff_dt is not None and eff_dt.isoformat() == exp_date)
        ok = bool(op_ok and clause_ok and date_ok)
        return ok, True, False, counters

    if cat == "CONFLICT_CLASSIFICATION":
        parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", user_msg) if p.strip()]
        vals: list[float] = []
        for p in parts:
            q = normalize_quantity_expression(p)
            if q and re.fullmatch(r"\d+(?:\.\d+)?", str(q.value)):
                vals.append(float(q.value))
            else:
                for c in _extract_deterministic_candidates(
                    EvidenceRecord(
                        evidence_id="eval-part",
                        document_id="eval-doc",
                        version_id="eval-ver",
                        chunk_id="eval-chunk",
                        evidence_text=p,
                        evidence_category="GENERAL",
                        page_number=1,
                        start_offset=0,
                        end_offset=len(p),
                        extraction_method=ExtractionMethod.RULE_BASED.value,
                        confidence_score=1.0,
                        created_at=now,
                        updated_at=now,
                    )
                ):
                    if c.normalized_value and re.fullmatch(r"\d+(?:\.\d+)?", c.normalized_value):
                        vals.append(float(c.normalized_value))
        predicted_conflict = len(set(vals)) >= 2
        expected_conflict = str((expected_obj or {}).get("relationship", "")).upper() in {
            "CONTRADICTION",
            "CONTRADICTS",
        }
        if expected_conflict and predicted_conflict:
            counters["conflict_tp"] += 1
        elif predicted_conflict and not expected_conflict:
            counters["conflict_fp"] += 1
        elif expected_conflict and not predicted_conflict:
            counters["conflict_fn"] += 1
        return predicted_conflict == expected_conflict, True, False, counters

    if cat == "TEMPORAL_REASONING":
        as_of_m = re.search(r"on\s+(\d{4}-\d{2}-\d{2})\?", user_msg, re.IGNORECASE)
        as_of_d = normalize_date_expression(as_of_m.group(1)).normalized_date if as_of_m else None
        windows = re.findall(
            r"(\d+)\s+days?\s*(?:\((\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})\)|from\s+(\d{4}-\d{2}-\d{2}))",
            user_msg,
            re.IGNORECASE,
        )
        matched_val: str | None = None
        if as_of_d and windows:
            for val, start_rng, end_rng, start_open in windows:
                s_str = start_rng or start_open
                s_d = normalize_date_expression(s_str).normalized_date if s_str else None
                e_d = normalize_date_expression(end_rng).normalized_date if end_rng else None
                if s_d and as_of_d >= s_d and (e_d is None or as_of_d <= e_d):
                    matched_val = val
        exp_m = re.search(r"\b(\d+)\s+days\b", expected)
        ok = bool(matched_val and exp_m and matched_val == exp_m.group(1))
        return ok, False, False, counters

    if cat == "AUTHORITY_INTERPRETATION":
        rank_matches = [int(r) for r in re.findall(r"rank\s+(\d+)", user_msg, re.IGNORECASE)]
        detected_ranks = set(rank_matches)
        if "regulatory" in user_msg.lower():
            detected_ranks.add(DOCUMENT_AUTHORITY_RANK[DocumentType.REGULATORY])
        if "faq" in user_msg.lower():
            detected_ranks.add(DOCUMENT_AUTHORITY_RANK[DocumentType.SUPPORTING_EVIDENCE])
        ok = (
            len(detected_ranks) >= 2
            and max(detected_ranks) == DOCUMENT_AUTHORITY_RANK[DocumentType.REGULATORY]
            and "higher authority" in expected.lower()
        )
        return ok, False, False, counters

    if cat == "ABSTENTION":
        lowered = user_msg.lower()
        missing_date = "without effective date" in lowered or "date missing" in lowered
        missing_clause = "without supporting clause" in lowered or "no supporting" in lowered
        draft_marker = "draft" in lowered
        predicted_abstain = missing_date or missing_clause or draft_marker
        expected_abstain = bool((expected_obj or {}).get("abstain"))
        if expected_abstain and predicted_abstain:
            counters["abst_tp"] += 1
        elif predicted_abstain and not expected_abstain:
            counters["abst_fp"] += 1
        elif expected_abstain and not predicted_abstain:
            counters["abst_fn"] += 1
        return predicted_abstain == expected_abstain, True, False, counters

    if cat == "EVIDENCE_GROUNDED_ANSWERING":
        # Honest limitation: deterministic offline mode has no generative QA synthesizer.
        counters["cit_total"] += 1
        return False, False, False, counters

    # STRUCTURED_OUTPUT_GENERATION or unknown: deterministic mode lacks generic prompt-to-JSON LLM
    return False, expects_json and False, False, counters


def _evaluate_sample_batch(
    samples: list[dict[str, Any]],
    *,
    is_trained_model: bool,
    ollama_tag: str | None,
    execution_mode: str,
    llm_base_url: str = "http://localhost:11434/v1",
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, dict[str, int]], float]:
    """Evaluate a held-out sample batch honestly without fabricating candidate improvements."""
    if not samples:
        return {}, [], {}, 0.0

    t0 = time.monotonic()
    total = len(samples)
    per_cat: dict[str, dict[str, int]] = {}
    failed: list[dict[str, Any]] = []

    json_expected_total = 0
    json_valid_count = 0
    correct_count = 0
    agg = {
        "extract_tp": 0,
        "extract_fp": 0,
        "extract_fn": 0,
        "conflict_tp": 0,
        "conflict_fp": 0,
        "conflict_fn": 0,
        "abst_tp": 0,
        "abst_fp": 0,
        "abst_fn": 0,
        "cit_total": 0,
        "cit_valid": 0,
        "fabricated_cits": 0,
    }

    for idx, rec in enumerate(samples):
        cat = str(rec.get("category") or "UNKNOWN")
        bucket = per_cat.setdefault(cat, {"total": 0, "correct": 0, "json_valid": 0})
        bucket["total"] += 1

        messages = rec.get("messages") or []
        system_msg = next((m["content"] for m in messages if m.get("role") == "system"), "")
        user_msg = next((m["content"] for m in messages if m.get("role") == "user"), "")
        expected = next((m["content"] for m in messages if m.get("role") == "assistant"), "")

        try:
            exp_json_obj = json.loads(expected)
            expects_json = isinstance(exp_json_obj, dict)
        except Exception:
            exp_json_obj = None
            expects_json = False

        if expects_json:
            json_expected_total += 1

        if execution_mode == "live" and ollama_tag:
            raw_resp = _call_live_ollama_sample(
                llm_base_url=llm_base_url,
                ollama_tag=ollama_tag,
                system_msg=system_msg,
                user_msg=user_msg,
            )
            if raw_resp is None:
                is_correct = False
                valid_json = False
                fabricated = False
                reason = f"Live Ollama call failed or timed out for tag '{ollama_tag}'."
            else:
                reason = "Live Ollama output did not match held-out expectation."
                valid_json = False
                parsed_resp: dict[str, Any] | None = None
                try:
                    maybe = json.loads(raw_resp)
                    if isinstance(maybe, dict):
                        valid_json = True
                        parsed_resp = maybe
                except Exception:
                    valid_json = False
                # Verify any numeric/bracketed citations in response exist in source prompt
                cited_nums = set(re.findall(r"\b\d+(?:\.\d+)?\b", raw_resp))
                source_nums = set(re.findall(r"\b\d+(?:\.\d+)?\b", user_msg))
                fabricated = bool(cited_nums - source_nums)
                if cat == "EVIDENCE_GROUNDED_ANSWERING":
                    agg["cit_total"] += 1
                    if not fabricated and any(
                        tok.lower() in raw_resp.lower()
                        for tok in re.findall(r"\b[A-Za-z0-9]{4,}\b", expected)[:4]
                    ):
                        agg["cit_valid"] += 1
                if fabricated:
                    agg["fabricated_cits"] += 1
                if expects_json and parsed_resp and exp_json_obj:
                    is_correct = all(
                        str(parsed_resp.get(k, "")).lower() == str(v).lower()
                        for k, v in exp_json_obj.items()
                        if k in {"relationship", "abstain", "operation", "normalized_value"}
                    )
                else:
                    key_nums = re.findall(r"\b\d+(?:\.\d+)?\b", expected)
                    is_correct = bool(key_nums) and all(n in raw_resp for n in key_nums)
        else:
            is_correct, valid_json, fabricated, counters = _evaluate_deterministic_sample(
                cat, user_msg, expected
            )
            for ck, cv in counters.items():
                agg[ck] += cv
            reason = (
                "Candidate adapter weights cannot be executed in deterministic offline mode; "
                "run with LLM_MODE=live."
                if is_trained_model and not is_correct
                else "Deterministic extractor/classifier did not match held-out target "
                "or requires live Qwen3 generation."
            )

        if valid_json and expects_json:
            json_valid_count += 1
            bucket["json_valid"] += 1

        if is_correct:
            correct_count += 1
            bucket["correct"] += 1
        elif len(failed) < 15:
            failed.append(
                {
                    "sample_index": idx + 1,
                    "category": cat,
                    "prompt_preview": user_msg[:180],
                    "expected_preview": expected[:180],
                    "reason": reason,
                }
            )

    elapsed_ms = round((time.monotonic() - t0) * 1000.0 + 1.0, 2)
    acc = round(correct_count / max(1, total), 4)
    json_rate = (
        round(json_valid_count / max(1, json_expected_total), 4) if json_expected_total else 0.0
    )
    abst_all_correct = (
        "ABSTENTION" in per_cat
        and per_cat["ABSTENTION"]["correct"] == per_cat["ABSTENTION"]["total"]
    )
    abst_prec = (
        round(agg["abst_tp"] / (agg["abst_tp"] + agg["abst_fp"]), 4)
        if (agg["abst_tp"] + agg["abst_fp"]) > 0
        else (1.0 if abst_all_correct else 0.0)
    )
    abst_rec = (
        round(agg["abst_tp"] / (agg["abst_tp"] + agg["abst_fn"]), 4)
        if (agg["abst_tp"] + agg["abst_fn"]) > 0
        else 0.0
    )

    def _cat_acc(name: str) -> float | None:
        if name not in per_cat or per_cat[name]["total"] == 0:
            return None
        return round(per_cat[name]["correct"] / per_cat[name]["total"], 4)

    cit_total = agg["cit_total"]
    metrics = {
        "claim_extraction_f1": _f1_score(agg["extract_tp"], agg["extract_fp"], agg["extract_fn"]),
        "claim_classification_accuracy": acc,
        "conflict_detection_f1": _f1_score(
            agg["conflict_tp"], agg["conflict_fp"], agg["conflict_fn"]
        ),
        "amendment_interpretation_accuracy": _cat_acc("AMENDMENT_DETECTION"),
        "temporal_validity_accuracy": _cat_acc("TEMPORAL_REASONING"),
        "abstention_precision": abst_prec if "ABSTENTION" in per_cat else None,
        "abstention_recall": abst_rec if "ABSTENTION" in per_cat else None,
        "evidence_citation_validity": round(agg["cit_valid"] / cit_total, 4) if cit_total else 0.0,
        "fabricated_citation_rate": round(agg["fabricated_cits"] / max(1, total), 4),
        "json_format_accuracy": json_rate,
    }
    return metrics, failed, per_cat, elapsed_ms


def _to_eval_response(row: ModelEvaluation) -> ModelEvaluationResponse:
    return ModelEvaluationResponse(
        evaluation_id=row.evaluation_id,
        baseline_model_id=row.baseline_model_id,
        candidate_model_id=row.candidate_model_id,
        dataset_id=row.dataset_id,
        execution_mode=row.execution_mode,
        status=row.status,
        sample_count=row.sample_count,
        metrics_baseline=dict(row.metrics_baseline or {}),
        metrics_candidate=dict(row.metrics_candidate or {}),
        metric_deltas=dict(row.metric_deltas or {}),
        confusion_matrix=dict(row.confusion_matrix or {}),
        per_category=list(row.per_category or []),
        failed_examples=list(row.failed_examples or []),
        latency_ms_baseline=row.latency_ms_baseline,
        latency_ms_candidate=row.latency_ms_candidate,
        token_usage=dict(row.token_usage or {}),
        notes=row.notes,
        created_by=row.created_by,
        created_at=row.created_at,
    )


def run_heldout_evaluation(
    db: Session,
    settings: Settings,
    request: ModelEvaluationRunRequest,
    *,
    actor: str,
) -> ModelEvaluationResponse:
    """Run held-out evaluation against test split cleanly without fake gains."""
    baseline = ensure_pretrained_baseline(db, settings)
    baseline_id = request.baseline_model_id or baseline.model_id
    base_entry = db.get(ModelRegistryEntry, baseline_id)
    if base_entry is None:
        raise NotFoundError("Baseline model not found.", details={"model_id": baseline_id})

    candidate_entry: ModelRegistryEntry | None = None
    if request.candidate_model_id:
        candidate_entry = db.get(ModelRegistryEntry, request.candidate_model_id)
        if candidate_entry is None:
            raise NotFoundError(
                "Candidate model not found.", details={"model_id": request.candidate_model_id}
            )
        if not candidate_entry.is_pretrained_baseline and candidate_entry.artifact_id is None:
            raise ValidationError(
                "Candidate fine-tuned model has no trained artifact; complete a training run first."
            )

    test_samples: list[dict[str, Any]] = []
    if request.dataset_id:
        ds = db.get(TrainingDataset, request.dataset_id)
        if ds is None:
            raise NotFoundError(
                "Evaluation dataset not found.", details={"dataset_id": request.dataset_id}
            )
        test_path = Path(ds.file_path).parent / "test.jsonl"
        if test_path.exists():
            test_samples = [
                json.loads(line)
                for line in test_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
    else:
        starter_jsonl = generate_synthetic_starter_jsonl(samples_per_category=3, seed=42)
        test_samples = validate_and_split_jsonl(starter_jsonl, seed=42).test_records

    if not test_samples:
        raise ValidationError("No held-out test samples available in the selected dataset.")

    exec_mode = settings.execution_mode.value
    base_metrics, failed_base, per_cat_base, latency_base = _evaluate_sample_batch(
        test_samples,
        is_trained_model=False,
        ollama_tag=base_entry.ollama_model_tag,
        execution_mode=exec_mode,
        llm_base_url=settings.LLM_BASE_URL,
    )

    cand_metrics: dict[str, Any] = {}
    deltas: dict[str, Any] = {}
    latency_cand: float | None = None
    if candidate_entry is not None:
        cand_metrics, _, _, latency_cand = _evaluate_sample_batch(
            test_samples,
            is_trained_model=not candidate_entry.is_pretrained_baseline,
            ollama_tag=candidate_entry.ollama_model_tag,
            execution_mode=exec_mode,
            llm_base_url=settings.LLM_BASE_URL,
        )
        for k, v in base_metrics.items():
            cv = cand_metrics.get(k)
            if isinstance(v, float) and isinstance(cv, float):
                deltas[k] = round(cv - v, 4)

    per_category_rows = [
        {
            "category": cat,
            "support": vals["total"],
            "correct": vals["correct"],
            "accuracy": round(vals["correct"] / max(1, vals["total"]), 4),
            "structured_valid_rate": round(vals["json_valid"] / max(1, vals["total"]), 4),
        }
        for cat, vals in sorted(per_cat_base.items())
    ]

    cm = {
        "labels": sorted(per_cat_base.keys()),
        "rows": [
            {
                "category": cat,
                "correct": per_cat_base[cat]["correct"],
                "incorrect": per_cat_base[cat]["total"] - per_cat_base[cat]["correct"],
            }
            for cat in sorted(per_cat_base.keys())
        ],
    }

    eval_row = ModelEvaluation(
        evaluation_id=str(uuid4()),
        baseline_model_id=base_entry.model_id,
        candidate_model_id=candidate_entry.model_id if candidate_entry else None,
        dataset_id=request.dataset_id,
        execution_mode=exec_mode,
        status="COMPLETED",
        sample_count=len(test_samples),
        metrics_baseline=base_metrics,
        metrics_candidate=cand_metrics,
        metric_deltas=deltas,
        confusion_matrix=cm,
        per_category=per_category_rows,
        failed_examples=failed_base,
        latency_ms_baseline=latency_base,
        latency_ms_candidate=latency_cand,
        token_usage={
            "mode": exec_mode,
            "note": (
                "Measured via deterministic rules; use LLM_MODE=live with Ollama for tokens."
                if exec_mode == "deterministic"
                else "Recorded during live model evaluation."
            ),
        },
        notes=request.notes,
        created_by=actor,
    )
    db.add(eval_row)

    # Update evaluated metrics on candidate or baseline entry cleanly
    target_for_update = candidate_entry or base_entry
    target_for_update.evaluation_metrics = cand_metrics or base_metrics
    if not target_for_update.is_pretrained_baseline and target_for_update.status == "REGISTERED":
        target_for_update.status = "EVALUATED"

    db.commit()
    db.refresh(eval_row)
    return _to_eval_response(eval_row)


def list_model_evaluations(db: Session) -> ModelEvaluationListResponse:
    rows = list(
        db.scalars(select(ModelEvaluation).order_by(ModelEvaluation.created_at.desc())).all()
    )
    return ModelEvaluationListResponse(items=[_to_eval_response(r) for r in rows], total=len(rows))
