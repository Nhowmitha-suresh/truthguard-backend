"""Latency distribution, throughput, CPU/RAM profiling, and graph rebuild vs incremental timing."""

from __future__ import annotations

import math
import os
import platform
from dataclasses import dataclass, field
from typing import Any

import psutil


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    idx = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo)


def summarize_latencies(values_ms: list[float]) -> dict[str, Any]:
    """Return mean, median, p95, p99, min, max for a series of millisecond timings."""
    if not values_ms:
        return {"count": 0, "mean_ms": 0.0, "median_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0}
    ordered = sorted(values_ms)
    mean = sum(ordered) / len(ordered)
    return {
        "count": len(ordered),
        "mean_ms": round(mean, 2),
        "median_ms": round(_percentile(ordered, 50.0), 2),
        "p95_ms": round(_percentile(ordered, 95.0), 2),
        "p99_ms": round(_percentile(ordered, 99.0), 2),
        "min_ms": round(ordered[0], 2),
        "max_ms": round(ordered[-1], 2),
    }


@dataclass
class PerformanceCollector:
    """Collects per-stage timing samples, workflow stats, and system CPU/memory footprint."""

    upload_ms: list[float] = field(default_factory=list)
    workflow_ms: list[float] = field(default_factory=list)
    verification_ms: list[float] = field(default_factory=list)
    reasoning_ms: list[float] = field(default_factory=list)
    graph_rebuild_ms: list[float] = field(default_factory=list)
    graph_query_ms: list[float] = field(default_factory=list)
    amendment_query_ms: list[float] = field(default_factory=list)
    stage_timings_ms: dict[str, list[float]] = field(default_factory=dict)
    rss_samples_mb: list[float] = field(default_factory=list)
    cpu_pct_samples: list[float] = field(default_factory=list)
    failures: int = 0

    def sample_resources(self) -> None:
        proc = psutil.Process(os.getpid())
        self.rss_samples_mb.append(proc.memory_info().rss / (1024.0 * 1024.0))
        self.cpu_pct_samples.append(psutil.cpu_percent(interval=None))

    def record_stage_timings(self, stages: list[dict[str, Any]]) -> None:
        for st in stages:
            name = st.get("stage_name")
            dur = st.get("duration_ms")
            if name and isinstance(dur, (int, float)):
                self.stage_timings_ms.setdefault(name, []).append(float(dur))

    def build_report(
        self,
        *,
        total_elapsed_s: float,
        docs_processed: int,
        claims_extracted: int,
        conflicts_evaluated: int,
        llm_mode: str,
        concurrency: int,
        db_backend: str,
    ) -> dict[str, Any]:
        minutes = max(total_elapsed_s / 60.0, 1e-6)
        return {
            "environment": {
                "os": f"{platform.system()} {platform.release()}",
                "python": platform.python_version(),
                "cpu_count": os.cpu_count(),
                "database": db_backend,
                "llm_mode": llm_mode,
                "concurrency_workers": concurrency,
            },
            "total_duration_seconds": round(total_elapsed_s, 3),
            "throughput": {
                "documents_processed": docs_processed,
                "claims_extracted": claims_extracted,
                "conflicts_evaluated": conflicts_evaluated,
                "docs_per_minute": round(docs_processed / minutes, 2),
                "claims_per_minute": round(claims_extracted / minutes, 2),
                "conflicts_per_minute": round(conflicts_evaluated / minutes, 2),
                "failure_count": self.failures,
            },
            "latencies": {
                "document_upload": summarize_latencies(self.upload_ms),
                "end_to_end_workflow": summarize_latencies(self.workflow_ms),
                "verification_gate": summarize_latencies(self.verification_ms),
                "ai_reasoning": summarize_latencies(self.reasoning_ms),
                "graph_full_rebuild": summarize_latencies(self.graph_rebuild_ms),
                "graph_query": summarize_latencies(self.graph_query_ms),
                "temporal_query": summarize_latencies(self.amendment_query_ms),
                "by_workflow_stage": {
                    k: summarize_latencies(v) for k, v in sorted(self.stage_timings_ms.items())
                },
            },
            "resources": {
                "peak_runner_rss_mb": round(max(self.rss_samples_mb, default=0.0), 2),
                "avg_runner_rss_mb": round(
                    sum(self.rss_samples_mb) / len(self.rss_samples_mb), 2
                )
                if self.rss_samples_mb
                else 0.0,
                "avg_system_cpu_pct": round(
                    sum(self.cpu_pct_samples) / len(self.cpu_pct_samples), 2
                )
                if self.cpu_pct_samples
                else 0.0,
            },
        }
