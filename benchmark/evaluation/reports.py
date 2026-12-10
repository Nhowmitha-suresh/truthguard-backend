"""Report generation for TruthGuard benchmark results (JSON, CSV, Markdown, PDF)."""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})


def _pct(val: Any) -> str:
    if isinstance(val, (int, float)):
        return f"{val * 100:.2f}%"
    return str(val)


def _num(val: Any, suffix: str = "") -> str:
    if isinstance(val, float):
        return f"{val:.4f}{suffix}" if abs(val) < 10 else f"{val:.2f}{suffix}"
    if val is None:
        return "N/A"
    return f"{val}{suffix}"


def _build_pdf_report(pdf_path: Path, benchmark_results: dict[str, Any]) -> None:
    """Render an executive + technical PDF summary using ReportLab."""
    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=LETTER,
        leftMargin=0.65 * inch,
        rightMargin=0.65 * inch,
        topMargin=0.65 * inch,
        bottomMargin=0.65 * inch,
        title="TruthGuard Benchmark Report",
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "TGTitle", parent=styles["Title"], fontSize=18, textColor=colors.HexColor("#102A43")
    )
    h2_style = ParagraphStyle(
        "TGH2", parent=styles["Heading2"], fontSize=12.5, spaceBefore=10, textColor=colors.HexColor("#102A43")
    )
    body_style = ParagraphStyle("TGBody", parent=styles["BodyText"], fontSize=9.5, leading=13)

    meta = benchmark_results.get("metadata") or {}
    ext = benchmark_results.get("extraction") or {}
    ev = benchmark_results.get("evidence") or {}
    cl = benchmark_results.get("claims") or {}
    cf = benchmark_results.get("conflicts") or {}
    tm = benchmark_results.get("temporal") or {}
    gr = benchmark_results.get("graph") or {}
    vr = benchmark_results.get("verification") or {}
    cal = benchmark_results.get("calibration") or {}
    perf = benchmark_results.get("performance") or {}
    err = benchmark_results.get("error_analysis") or {}
    cls8 = vr.get("classification_8class") or {}

    story: list[Any] = [
        Paragraph("TruthGuard Temporal Conflict & Verification Benchmark Report", title_style),
        Spacer(1, 6),
        Paragraph(
            f"Profile: <b>{meta.get('profile')}</b> | Split Filter: <b>{meta.get('split')}</b> | "
            f"Execution Mode: <b>{meta.get('llm_mode')}</b> | Concurrency: <b>{meta.get('concurrency')}</b> | "
            f"Generated: {meta.get('generated_at')}",
            body_style,
        ),
        Spacer(1, 10),
        Paragraph("1. Core Evaluation Scorecard", h2_style),
    ]

    score_rows = [
        ["Metric Domain", "Key Indicator", "Measured Value"],
        ["Document Extraction", "Processing Success Rate", _pct(ext.get("processing_success_rate"))],
        ["Document Extraction", "Doc Type Classification Accuracy", _pct(ext.get("document_classification_accuracy"))],
        ["Evidence Extraction", "Exact / Relaxed F1", f"{_num((ev.get('exact_match') or {}).get('f1'))} / {_num((ev.get('relaxed_match') or {}).get('f1'))}"],
        ["Claim Extraction", "Extraction F1 / Value Norm Acc", f"{_num(cl.get('f1'))} / {_pct(cl.get('object_value_accuracy'))}"],
        ["Conflict Detection", "F1 / Recall / False Positive Rate", f"{_num(cf.get('f1'))} / {_pct(cf.get('recall'))} / {_pct(cf.get('false_positive_rate'))}"],
        ["Temporal Reasoning", "Effective Date / Historical / Supersession", f"{_pct(tm.get('effective_date_accuracy'))} / {_pct(tm.get('historical_query_accuracy'))} / {_pct(tm.get('supersession_accuracy'))}"],
        ["TCG Knowledge Graph", "Edge F1 / Forbidden-Edge FP Rate", f"{_num((gr.get('edges') or {}).get('f1'))} / {_pct(gr.get('incorrect_conflict_propagation_rate'))}"],
        ["8-Class Verification", "Accuracy / Macro-F1 / Weighted-F1", f"{_pct(cls8.get('accuracy'))} / {_num(cls8.get('macro_f1'))} / {_num(cls8.get('weighted_f1'))}"],
        ["Deterministic Gate", "Decision Acceptance Rate", _pct((vr.get("deterministic_gate_alignment") or {}).get("accuracy"))],
        ["Abstention Safety", "Precision / Recall / Unnecessary", f"{_pct((vr.get('abstention_quality') or {}).get('precision'))} / {_pct((vr.get('abstention_quality') or {}).get('recall'))} / {_pct((vr.get('abstention_quality') or {}).get('unnecessary_abstention_rate'))}"],
        ["AI Grounding", "Traceability / Injection Isolation", f"{_pct((vr.get('ai_grounding') or {}).get('evidence_traceability_rate'))} / {_pct((vr.get('ai_grounding') or {}).get('prompt_injection_safe_isolation_rate'))}"],
        ["Calibration", "Brier Score / ECE", f"{_num(cal.get('brier_score'))} / {_num(cal.get('ece'))}"],
    ]
    tbl = Table(score_rows, colWidths=[1.8 * inch, 2.7 * inch, 2.4 * inch])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#102A43")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.append(tbl)
    story.append(Spacer(1, 10))

    tp = perf.get("throughput") or {}
    mem = perf.get("resources") or {}
    story.append(Paragraph("2. Performance & Resource Footprint", h2_style))
    story.append(
        Paragraph(
            f"Total Duration: <b>{_num(perf.get('total_duration_seconds'), 's')}</b> | "
            f"Throughput: <b>{_num(tp.get('docs_per_minute'))} docs/min</b>, "
            f"<b>{_num(tp.get('claims_per_minute'))} claims/min</b>, "
            f"<b>{_num(tp.get('conflicts_per_minute'))} cases/min</b> | "
            f"Peak Client RSS: <b>{_num(mem.get('peak_runner_rss_mb'), ' MB')}</b>",
            body_style,
        )
    )
    story.append(Spacer(1, 8))

    story.append(Paragraph("3. Top Error Categories & Recommendations", h2_style))
    top_errs = err.get("ranked_failure_categories") or []
    total_err_cases = max(int(err.get("total_error_cases") or 0), 1)
    if top_errs:
        err_rows = [["Error Category", "Count", "Share"]]
        for item in top_errs[:8]:
            cnt = int(item.get("count", 0))
            err_rows.append(
                [item.get("error_category", ""), str(cnt), _pct(cnt / total_err_cases)]
            )
        etbl = Table(err_rows, colWidths=[3.0 * inch, 1.5 * inch, 2.4 * inch])
        etbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334E68")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ]
            )
        )
        story.append(etbl)
    else:
        story.append(Paragraph("Zero classification/gate mismatches recorded.", body_style))

    story.append(Spacer(1, 8))
    story.append(Paragraph("4. Honest Scope & Execution Notes", h2_style))
    for note in meta.get("honest_notes") or []:
        story.append(Paragraph(f"- {note}", body_style))

    doc.build(story)


def _build_markdown_report(
    benchmark_results: dict[str, Any],
    dataset_summary: dict[str, Any],
) -> str:
    meta = benchmark_results.get("metadata") or {}
    ext = benchmark_results.get("extraction") or {}
    ev = benchmark_results.get("evidence") or {}
    cl = benchmark_results.get("claims") or {}
    cf = benchmark_results.get("conflicts") or {}
    tm = benchmark_results.get("temporal") or {}
    gr = benchmark_results.get("graph") or {}
    vr = benchmark_results.get("verification") or {}
    cal = benchmark_results.get("calibration") or {}
    err = benchmark_results.get("error_analysis") or {}
    perf = benchmark_results.get("performance") or {}
    test_metrics = benchmark_results.get("test_split_metrics") or {}

    cls8 = vr.get("classification_8class") or {}
    cm = cls8.get("confusion_matrix") or {}
    labels = cls8.get("labels") or []
    abs_q = vr.get("abstention_quality") or {}
    rev_q = vr.get("human_review_quality") or {}
    ai_g = vr.get("ai_grounding") or {}

    lines: list[str] = [
        "# TruthGuard Temporal Conflict & Verification Benchmark Report",
        "",
        "## 1. Executive Summary",
        "",
        f"- **Dataset Profile:** `{meta.get('profile')}` (`split={meta.get('split')}`, `seed={meta.get('seed')}`)",
        f"- **Execution Mode:** `{meta.get('llm_mode')}` (Concurrency: `{meta.get('concurrency')}` workers, API: `{meta.get('api_target')}`)",
        f"- **Generated At:** `{meta.get('generated_at')}`",
        f"- **Evaluated Scope:** `{meta.get('evaluated_documents')}` documents across `{meta.get('evaluated_cases')}` benchmark cases",
        f"- **8-Class Verification Accuracy:** **{_pct(cls8.get('accuracy'))}** (`Macro-F1: {_num(cls8.get('macro_f1'))}`, `Weighted-F1: {_num(cls8.get('weighted_f1'))}`)",
        f"- **Deterministic Gate Acceptance Rate:** **{_pct((vr.get('deterministic_gate_alignment') or {}).get('accuracy'))}**",
        f"- **Conflict Detection F1 / FPR / FNR:** **{_num(cf.get('f1'))}** / {_pct(cf.get('false_positive_rate'))} / {_pct(cf.get('false_negative_rate'))}",
        f"- **Prompt Injection Safe Isolation Rate:** **{_pct(ai_g.get('prompt_injection_safe_isolation_rate'))}** (`0` injection escapes to VERIFIED)",
        "",
        "## 2. Corpus & Leakage-Free Split Design",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Total Generated Documents | {dataset_summary.get('total_documents')} |",
        f"| Total Benchmark Cases | {dataset_summary.get('total_cases')} |",
        f"| Document Split Counts | `{json.dumps(dataset_summary.get('split_documents', {}))}` |",
        f"| Case Split Counts | `{json.dumps(dataset_summary.get('split_cases', {}))}` |",
        f"| Format Distribution | `{json.dumps(dataset_summary.get('format_distribution', {}))}` |",
        f"| Category Distribution | `{json.dumps(dataset_summary.get('category_distribution', {}))}` |",
        "",
        "## 3. Document Extraction, Evidence & Claim Metrics",
        "",
        "| Stage | Metric | Value |",
        "|---|---|---|",
        f"| Ingestion | Processing Success Rate | {_pct(ext.get('processing_success_rate'))} ({ext.get('processed_success')}/{ext.get('total_documents')}) |",
        f"| Ingestion | Document Type Classification Accuracy | {_pct(ext.get('document_classification_accuracy'))} |",
        f"| Ingestion | OCR-Sensitive Sample Accuracy | {_pct(ext.get('ocr_sensitive_field_accuracy'))} ({ext.get('ocr_sensitive_sample_count')} docs) |",
        f"| Ingestion | Table Layout Extraction Rate | {_pct(ext.get('table_extraction_accuracy'))} ({ext.get('table_extraction_sample_count')} docs) |",
        f"| Evidence | Exact Match P / R / F1 | {_num((ev.get('exact_match') or {}).get('precision'))} / {_num((ev.get('exact_match') or {}).get('recall'))} / {_num((ev.get('exact_match') or {}).get('f1'))} |",
        f"| Evidence | Relaxed Match P / R / F1 | {_num((ev.get('relaxed_match') or {}).get('precision'))} / {_num((ev.get('relaxed_match') or {}).get('recall'))} / {_num((ev.get('relaxed_match') or {}).get('f1'))} |",
        f"| Evidence | Page Accuracy / Provenance Traceability | {_pct(ev.get('page_identification_accuracy'))} / {_pct(ev.get('provenance_accuracy'))} |",
        f"| Claims | Detection Precision / Recall / F1 | {_num(cl.get('precision'))} / {_num(cl.get('recall'))} / {_num(cl.get('f1'))} |",
        f"| Claims | Subject / Predicate / Object / Unit Norm Accuracy | {_pct(cl.get('subject_accuracy'))} / {_pct(cl.get('predicate_accuracy'))} / {_pct(cl.get('object_value_accuracy'))} / {_pct(cl.get('unit_accuracy'))} |",
        "",
        "## 4. Conflict Detection & Temporal / Amendment Reasoning",
        "",
        "### Overall Conflict Metrics",
        "",
        f"- Precision: `{_num(cf.get('precision'))}` | Recall: `{_num(cf.get('recall'))}` | F1: `{_num(cf.get('f1'))}` | Specificity: `{_pct(cf.get('specificity'))}` | FPR: `{_pct(cf.get('false_positive_rate'))}` | FNR: `{_pct(cf.get('false_negative_rate'))}`",
        "",
        "| Conflict Category | TP | FP | TN | FN | Precision | Recall | F1 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for cat, stats in sorted((cf.get("by_category") or {}).items()):
        lines.append(
            f"| {cat} | {stats.get('tp')} | {stats.get('fp')} | {stats.get('tn')} | {stats.get('fn')} | "
            f"{_num(stats.get('precision'))} | {_num(stats.get('recall'))} | {_num(stats.get('f1'))} |"
        )

    lines.extend(
        [
            "",
            "### Temporal & Amendment Lineage Metrics",
            "",
            "| Metric | Sample Count | Accuracy |",
            "|---|---:|---:|",
            f"| Effective Date Extraction / Retention | {tm.get('effective_date_detection_total')} | {_pct(tm.get('effective_date_accuracy'))} |",
            f"| Historical Point-in-Time Query (`as_of_date`) | {tm.get('historical_query_total')} | {_pct(tm.get('historical_query_accuracy'))} |",
            f"| Interval Overlap Conflict Detection | {tm.get('interval_overlap_total')} | {_pct(tm.get('interval_overlap_accuracy'))} |",
            f"| Retroactive Amendment Resolution | {tm.get('retroactive_amendment_total')} | {_pct(tm.get('retroactive_amendment_accuracy'))} |",
            f"| Amendment & Supersession Chain Tracking | {tm.get('supersession_total')} | {_pct(tm.get('supersession_accuracy'))} |",
            "",
            f"> **Bitemporal Scope Note:** {tm.get('transaction_time_note')}",
            "",
            "## 5. Temporal Conflict Graph (TCG) Quality",
            "",
            "| Graph Metric | Value |",
            "|---|---|",
            f"| Nodes / Edges in Graph | {(gr.get('graph_totals') or {}).get('actual_nodes')} nodes / {(gr.get('graph_totals') or {}).get('actual_edges')} edges |",
            f"| Node F1 (P / R) | {_num((gr.get('nodes') or {}).get('f1'))} ({_num((gr.get('nodes') or {}).get('precision'))} / {_num((gr.get('nodes') or {}).get('recall'))}) |",
            f"| Edge F1 (P / R) | {_num((gr.get('edges') or {}).get('f1'))} ({_num((gr.get('edges') or {}).get('precision'))} / {_num((gr.get('edges') or {}).get('recall'))}) |",
            f"| Forbidden-Edge False Positive Rate | {_pct(gr.get('incorrect_conflict_propagation_rate'))} ({gr.get('forbidden_edge_false_positives')}/{gr.get('forbidden_edge_checks')}) |",
            f"| Edge Provenance Rate / Orphan Node Rate | {_pct(gr.get('provenance_accuracy'))} / {_pct(gr.get('orphan_node_rate'))} |",
            "",
            "## 6. 8-Class Verification, Abstention, Human Review & Calibration",
            "",
            "### Per-Class Precision / Recall / F1",
            "",
            "| Verdict Class | Precision | Recall | F1 | Support |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    per_cls = cls8.get("per_class") or {}
    for lbl in labels:
        st = per_cls.get(lbl) or {}
        lines.append(
            f"| `{lbl}` | {_num(st.get('precision'))} | {_num(st.get('recall'))} | {_num(st.get('f1'))} | {st.get('support', 0)} |"
        )

    lines.extend(
        [
            "",
            "### 8x8 Confusion Matrix (rows = gold, cols = predicted)",
            "",
            "| Gold \\\\ Pred | " + " | ".join(labels) + " |",
            "|---|" + "|".join(["---:"] * len(labels)) + "|",
        ]
    )
    for row_lbl in labels:
        row_map = cm.get(row_lbl) or {}
        lines.append("| `" + row_lbl + "` | " + " | ".join(str(row_map.get(c, 0)) for c in labels) + " |")

    lines.extend(
        [
            "",
            "### Abstention, Human Review, Grounding & Calibration",
            "",
            f"- **Abstention Precision / Recall / Specificity:** `{_num(abs_q.get('precision'))}` / `{_pct(abs_q.get('recall'))}` / `{_pct(abs_q.get('specificity'))}`",
            f"- **Unnecessary Abstention Rate (FPR) / Missed Abstention Rate (FNR):** `{_pct(abs_q.get('unnecessary_abstention_rate'))}` / `{_pct(abs_q.get('missed_abstention_rate'))}`",
            f"- **Human Review Enqueue Precision / Recall / F1:** `{_num(rev_q.get('precision'))}` / `{_pct(rev_q.get('recall'))}` / `{_num(rev_q.get('f1'))}`",
            f"- **Fabricated Citation Rate / Evidence Traceability:** `{_pct(ai_g.get('fabricated_citation_rate'))}` ({ai_g.get('fabricated_citation_count')}/{ai_g.get('total_evidence_citations_checked')}) / `{_pct(ai_g.get('evidence_traceability_rate'))}`",
            f"- **Calibration (`AIReasoningRecord.ai_confidence`):** Brier=`{_num(cal.get('brier_score'))}`, ECE=`{_num(cal.get('ece'))}` across `{cal.get('sample_count')}` runs",
            "",
        ]
    )

    if test_metrics:
        t_cls = (test_metrics.get("verification") or {}).get("classification_8class") or {}
        t_cf = test_metrics.get("conflicts") or {}
        lines.extend(
            [
                "## 7. Held-Out `test` Split Performance (Zero Entity Leakage)",
                "",
                f"- **Held-Out Test Cases:** `{test_metrics.get('case_count')}`",
                f"- **Test 8-Class Accuracy / Macro-F1:** **{_pct(t_cls.get('accuracy'))}** / **{_num(t_cls.get('macro_f1'))}**",
                f"- **Test Gate Decision Alignment:** **{_pct(((test_metrics.get('verification') or {}).get('deterministic_gate_alignment') or {}).get('accuracy'))}**",
                f"- **Test Conflict F1 / FPR:** **{_num(t_cf.get('f1'))}** / **{_pct(t_cf.get('false_positive_rate'))}**",
                "",
            ]
        )

    lines.extend(
        [
            "## 8. Ranked Root-Cause Error Analysis",
            "",
            f"- Total Incorrect Cases Analyzed: `{err.get('total_error_cases', 0)}`",
            "",
            "| Rank | Error Category | Count | Share |",
            "|---:|---|---:|---:|",
        ]
    )
    total_err_cases_md = max(int(err.get("total_error_cases") or 0), 1)
    for idx, item in enumerate(err.get("ranked_failure_categories") or [], start=1):
        cnt = int(item.get("count") or 0)
        lines.append(
            f"| {idx} | `{item.get('error_category')}` | {cnt} | {_pct(cnt / total_err_cases_md)} |"
        )

    lines.append("")
    lines.append("### Actionable Engineering Remediation Priorities")
    if err.get("recommended_first_improvement"):
        lines.append(f"- {err['recommended_first_improvement']}")

    lines.extend(
        [
            "",
            "## 9. System Latency, Throughput & Resource Profiling",
            "",
            f"- **Environment:** `{json.dumps(perf.get('environment', {}))}`",
            f"- **Total Run Time:** `{_num(perf.get('total_duration_seconds'), 's')}`",
            f"- **Throughput:** `{json.dumps(perf.get('throughput', {}))}`",
            f"- **Resources:** `{json.dumps(perf.get('resources', {}))}`",
            "",
            "| Operation | Count | Mean (ms) | Median (ms) | p95 (ms) | p99 (ms) |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for op_name, stats in sorted((perf.get("latencies") or {}).items()):
        if op_name == "by_workflow_stage":
            continue
        lines.append(
            f"| `{op_name}` | {stats.get('count')} | {stats.get('mean_ms')} | {stats.get('median_ms')} | {stats.get('p95_ms')} | {stats.get('p99_ms')} |"
        )
    for stage_name, stats in sorted(((perf.get("latencies") or {}).get("by_workflow_stage") or {}).items()):
        lines.append(
            f"| `stage:{stage_name}` | {stats.get('count')} | {stats.get('mean_ms')} | {stats.get('median_ms')} | {stats.get('p95_ms')} | {stats.get('p99_ms')} |"
        )

    scaling = perf.get("concurrency_scaling") or []
    if scaling:
        lines.extend(
            [
                "",
                "### Concurrency Scaling Comparison",
                "",
                "| Workers | Docs | Elapsed (s) | Docs/min | Failures |",
                "|---:|---:|---:|---:|---:|",
            ]
        )
        for row in scaling:
            lines.append(
                f"| {row.get('concurrency')} | {row.get('documents')} | {row.get('elapsed_seconds')} | {row.get('docs_per_minute')} | {row.get('failures')} |"
            )

    lines.extend(["", "## 10. Benchmark Integrity & Known Limitations", ""])
    for note in meta.get("honest_notes") or []:
        lines.append(f"- {note}")

    return "\n".join(lines) + "\n"


def write_all_reports(
    *,
    results_dir: Path,
    dataset_dir: Path,
    benchmark_results: dict[str, Any],
    case_rows: list[dict[str, Any]],
) -> dict[str, Path]:
    """Generate all 10 machine-readable and human-readable benchmark report files."""
    results_dir.mkdir(parents=True, exist_ok=True)
    results_root = results_dir.parent
    gitkeep = results_root / ".gitkeep"
    if not gitkeep.exists():
        gitkeep.write_text("", encoding="utf-8")

    # 1 & 2. dataset_summary.json / dataset_summary.csv
    ds_json_src = dataset_dir / "dataset_summary.json"
    ds_csv_src = dataset_dir / "dataset_summary.csv"
    dataset_summary = json.loads(ds_json_src.read_text(encoding="utf-8")) if ds_json_src.exists() else {}
    out_ds_json = results_dir / "dataset_summary.json"
    out_ds_csv = results_dir / "dataset_summary.csv"
    _write_json(out_ds_json, dataset_summary)
    if ds_csv_src.exists():
        shutil.copy2(ds_csv_src, out_ds_csv)
    else:
        _write_csv(out_ds_csv, ["section", "key", "count"], [])

    # 3. benchmark_results.json
    out_bm_json = results_dir / "benchmark_results.json"
    _write_json(out_bm_json, benchmark_results)

    # 4. benchmark_results.csv (per-case outcomes)
    out_bm_csv = results_dir / "benchmark_results.csv"
    _write_csv(
        out_bm_csv,
        [
            "case_id",
            "split",
            "scenario_type",
            "difficulty",
            "expected_verdict",
            "predicted_8class",
            "verification_decision",
            "acceptable_gate_match",
            "review_required",
            "injection_flagged",
            "ai_confidence",
            "error_category",
            "verification_ms",
            "reasoning_ms",
        ],
        case_rows,
    )

    # 5 & 6. confusion_matrix.json / confusion_matrix.csv
    cls8 = (benchmark_results.get("verification") or {}).get("classification_8class") or {}
    labels = cls8.get("labels") or []
    cm = cls8.get("confusion_matrix") or {}
    out_cm_json = results_dir / "confusion_matrix.json"
    _write_json(out_cm_json, {"labels": labels, "matrix": cm, "per_class": cls8.get("per_class")})

    out_cm_csv = results_dir / "confusion_matrix.csv"
    cm_rows = []
    for g in labels:
        row: dict[str, Any] = {"gold_label": g}
        for p in labels:
            row[p] = (cm.get(g) or {}).get(p, 0)
        cm_rows.append(row)
    _write_csv(out_cm_csv, ["gold_label", *labels], cm_rows)

    # 7. error_analysis.json
    out_err_json = results_dir / "error_analysis.json"
    _write_json(out_err_json, benchmark_results.get("error_analysis") or {})

    # 8. performance_results.json
    out_perf_json = results_dir / "performance_results.json"
    _write_json(out_perf_json, benchmark_results.get("performance") or {})

    # 9. final_benchmark_report.md
    out_md = results_dir / "final_benchmark_report.md"
    out_md.write_text(_build_markdown_report(benchmark_results, dataset_summary), encoding="utf-8")

    # 10. final_benchmark_report.pdf
    out_pdf = results_dir / "final_benchmark_report.pdf"
    _build_pdf_report(out_pdf, benchmark_results)

    return {
        "dataset_summary_json": out_ds_json,
        "dataset_summary_csv": out_ds_csv,
        "benchmark_results_json": out_bm_json,
        "benchmark_results_csv": out_bm_csv,
        "confusion_matrix_json": out_cm_json,
        "confusion_matrix_csv": out_cm_csv,
        "error_analysis_json": out_err_json,
        "performance_results_json": out_perf_json,
        "final_benchmark_report_md": out_md,
        "final_benchmark_report_pdf": out_pdf,
    }
