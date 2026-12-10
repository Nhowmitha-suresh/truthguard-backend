"""Confidence calibration metrics (Brier score, Expected Calibration Error, reliability bins)."""

from __future__ import annotations

from typing import Any

from benchmark.evaluation.metrics_core import safe_div


def compute_calibration(
    samples: list[tuple[float, int]],
    *,
    num_bins: int = 5,
) -> dict[str, Any]:
    """Compute Brier score, ECE, and reliability diagram buckets for (confidence, correct_0_1) pairs."""
    if not samples:
        return {
            "sample_count": 0,
            "available": False,
            "note": "No comparable AI confidence scores produced.",
            "brier_score": None,
            "ece": None,
            "bins": [],
        }

    n = len(samples)
    brier = sum((conf - outcome) ** 2 for conf, outcome in samples) / n
    bins: list[dict[str, Any]] = []
    ece = 0.0

    for b in range(num_bins):
        lo = b / num_bins
        hi = (b + 1) / num_bins
        in_bin = [
            (c, y)
            for c, y in samples
            if (lo <= c < hi) or (b == num_bins - 1 and c == 1.0)
        ]
        if not in_bin:
            bins.append(
                {
                    "range": f"[{lo:.2f}, {hi:.2f}]",
                    "count": 0,
                    "avg_confidence": None,
                    "empirical_accuracy": None,
                }
            )
            continue
        avg_conf = sum(c for c, _ in in_bin) / len(in_bin)
        emp_acc = sum(y for _, y in in_bin) / len(in_bin)
        ece += (len(in_bin) / n) * abs(avg_conf - emp_acc)
        bins.append(
            {
                "range": f"[{lo:.2f}, {hi:.2f}]",
                "count": len(in_bin),
                "avg_confidence": round(avg_conf, 4),
                "empirical_accuracy": round(emp_acc, 4),
            }
        )

    return {
        "sample_count": n,
        "available": True,
        "brier_score": round(brier, 4),
        "ece": round(ece, 4),
        "avg_confidence": round(safe_div(sum(c for c, _ in samples), n), 4),
        "empirical_accuracy": round(safe_div(sum(y for _, y in samples), n), 4),
        "bins": bins,
    }
