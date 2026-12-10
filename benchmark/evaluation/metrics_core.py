"""Shared, zero-division-safe mathematical metric utilities for TruthGuard benchmarking."""

from __future__ import annotations

from typing import Any


def safe_div(num: float, den: float) -> float:
    """Divide cleanly, returning 0.0 whenever denominator is zero."""
    return float(num) / float(den) if den else 0.0


def binary_metrics(tp: int, fp: int, tn: int, fn: int) -> dict[str, Any]:
    """Compute exact Part 13 precision, recall, F1, accuracy, specificity, FPR, FNR."""
    precision = safe_div(tp, tp + fp)
    recall = safe_div(tp, tp + fn)
    f1 = safe_div(2.0 * precision * recall, precision + recall)
    accuracy = safe_div(tp + tn, tp + tn + fp + fn)
    specificity = safe_div(tn, tn + fp)
    fpr = safe_div(fp, fp + tn)
    fnr = safe_div(fn, fn + tp)
    return {
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "support_positive": tp + fn,
        "support_negative": tn + fp,
        "total": tp + fp + tn + fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "accuracy": round(accuracy, 4),
        "specificity": round(specificity, 4),
        "false_positive_rate": round(fpr, 4),
        "false_negative_rate": round(fnr, 4),
    }


def prf_counts(tp: int, fp: int, fn: int) -> dict[str, Any]:
    """Precision/Recall/F1 for item-extraction tasks without negative universe TN."""
    precision = safe_div(tp, tp + fp)
    recall = safe_div(tp, tp + fn)
    f1 = safe_div(2.0 * precision * recall, precision + recall)
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "support": tp + fn,
        "predicted": tp + fp,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
    }


def multiclass_metrics(
    y_true: list[str],
    y_pred: list[str],
    labels: list[str],
) -> dict[str, Any]:
    """Compute confusion matrix, per-class P/R/F1, accuracy, balanced accuracy, macro & weighted F1."""
    matrix: dict[str, dict[str, int]] = {
        t: {p: 0 for p in labels} for t in labels
    }
    extra_preds: dict[str, int] = {}
    for actual_lbl, pred_lbl in zip(y_true, y_pred):
        if actual_lbl in matrix and pred_lbl in matrix[actual_lbl]:
            matrix[actual_lbl][pred_lbl] += 1
        elif actual_lbl in matrix:
            extra_preds[pred_lbl] = extra_preds.get(pred_lbl, 0) + 1

    per_class: dict[str, dict[str, Any]] = {}
    recalls_present: list[float] = []
    precisions_present: list[float] = []
    f1s_present: list[float] = []
    weighted_f1_sum = 0.0
    total_samples = len(y_true)
    correct_total = sum(1 for t, p in zip(y_true, y_pred) if t == p)

    for lbl in labels:
        tp = matrix[lbl][lbl]
        fn = sum(matrix[lbl][other] for other in labels if other != lbl)
        fp = sum(matrix[other][lbl] for other in labels if other != lbl)
        support = tp + fn
        prec = safe_div(tp, tp + fp)
        rec = safe_div(tp, tp + fn)
        f1 = safe_div(2.0 * prec * rec, prec + rec)
        per_class[lbl] = {
            "support": support,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
        }
        if support > 0:
            recalls_present.append(rec)
            precisions_present.append(prec)
            f1s_present.append(f1)
            weighted_f1_sum += f1 * support

    return {
        "labels": list(labels),
        "total_samples": total_samples,
        "correct": correct_total,
        "accuracy": round(safe_div(correct_total, total_samples), 4),
        "balanced_accuracy": round(safe_div(sum(recalls_present), len(recalls_present)), 4),
        "macro_precision": round(safe_div(sum(precisions_present), len(precisions_present)), 4),
        "macro_recall": round(safe_div(sum(recalls_present), len(recalls_present)), 4),
        "macro_f1": round(safe_div(sum(f1s_present), len(f1s_present)), 4),
        "weighted_f1": round(safe_div(weighted_f1_sum, total_samples), 4),
        "per_class": per_class,
        "confusion_matrix": matrix,
        "unmapped_predictions": extra_preds,
    }


def normalize_text(text: str) -> str:
    """Normalize whitespace and lowercase cleanly for exact/fuzzy matching."""
    return " ".join(text.lower().strip().split())


def token_jaccard(left: str, right: str) -> float:
    """Compute token-level Jaccard similarity."""
    a = set(normalize_text(left).split())
    b = set(normalize_text(right).split())
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)
