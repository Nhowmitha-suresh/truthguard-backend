"""End-to-end TruthGuard benchmark CLI runner using real HTTP API endpoints."""

from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from benchmark.evaluation.api_client import (
    IsolatedServerManager,
    TruthGuardBenchmarkClient,
)
from benchmark.evaluation.calibration import compute_calibration
from benchmark.evaluation.claim_metrics import evaluate_claims
from benchmark.evaluation.conflict_metrics import evaluate_conflicts
from benchmark.evaluation.error_analysis import run_error_analysis
from benchmark.evaluation.evidence_metrics import evaluate_evidence
from benchmark.evaluation.extraction_metrics import evaluate_extraction
from benchmark.evaluation.graph_metrics import evaluate_graph
from benchmark.evaluation.performance import PerformanceCollector
from benchmark.evaluation.reports import write_all_reports
from benchmark.evaluation.temporal_metrics import evaluate_temporal
from benchmark.evaluation.verification_metrics import (
    evaluate_verification_and_grounding,
)

BENCHMARK_ROOT = Path(__file__).resolve().parents[1]


def _load_dataset(profile: str) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    dataset_dir = BENCHMARK_ROOT / "datasets" / profile
    manifest_path = dataset_dir / "manifest.json"
    gold_path = dataset_dir / "gold_labels.json"
    if not manifest_path.exists() or not gold_path.exists():
        raise FileNotFoundError(
            f"Missing dataset files under {dataset_dir}. "
            f"Run: python -m benchmark.generator.generate --profile {profile} --seed 42"
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    gold = json.loads(gold_path.read_text(encoding="utf-8"))
    return dataset_dir, manifest, gold


def _process_single_document(
    client: TruthGuardBenchmarkClient,
    doc_entry: dict[str, Any],
    dataset_dir: Path,
    *,
    use_llm_claims: bool,
) -> dict[str, Any]:
    """Upload a single document and extract evidence + claims via HTTP API."""
    doc_id_synth = doc_entry["doc_id"]
    file_path = dataset_dir / doc_entry["relative_path"]
    upload_item, upload_ms = client.upload_document(file_path, auto_process=False)
    app_doc_id = upload_item.get("document_id")
    if not app_doc_id or upload_item.get("status") != "COMPLETED":
        return {
            "synth_doc_id": doc_id_synth,
            "app_doc_id": app_doc_id,
            "upload_ms": upload_ms,
            "upload_failed": True,
            "error": upload_item.get("error_message") or "Upload failed",
        }

    try:
        ev_resp, ev_ms = client.extract_evidence(app_doc_id)
        cl_resp, cl_ms = client.extract_claims(app_doc_id, use_llm=use_llm_claims)
        detail, _ = client.get_document(app_doc_id)
        evidence_items, _ = client.get_evidence(app_doc_id)
        claim_items, _ = client.get_claims(app_doc_id)
        return {
            "synth_doc_id": doc_id_synth,
            "app_doc_id": app_doc_id,
            "upload_ms": upload_ms,
            "ev_ms": ev_ms,
            "cl_ms": cl_ms,
            "ev_resp": ev_resp,
            "cl_resp": cl_resp,
            "detail": detail,
            "evidence": evidence_items,
            "claims": claim_items,
            "upload_failed": False,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "synth_doc_id": doc_id_synth,
            "app_doc_id": app_doc_id,
            "upload_ms": upload_ms,
            "upload_failed": True,
            "error": str(exc),
        }


def _evaluate_single_case(
    client: TruthGuardBenchmarkClient,
    case: dict[str, Any],
    manifest: dict[str, Any],
    doc_id_map: dict[str, str],
    actual_evidence_by_doc: dict[str, list[dict[str, Any]]],
    actual_claims_by_doc: dict[str, list[dict[str, Any]]],
    lineage_by_app_doc: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Execute cross-doc claim compare, verification gate, and AI reasoning for one case."""
    case_synth_docs = case.get("document_ids") or []
    app_doc_ids = [doc_id_map[g] for g in case_synth_docs if g in doc_id_map]
    app_ev_ids = [
        ev["evidence_id"]
        for g in case_synth_docs
        for ev in actual_evidence_by_doc.get(g, [])
        if ev.get("evidence_id")
    ]
    app_claim_ids = [
        cl["claim_id"]
        for g in case_synth_docs
        for cl in actual_claims_by_doc.get(g, [])
        if cl.get("claim_id")
    ]

    manifest_case_lookup = {mc["case_id"]: mc for mc in (manifest.get("cases") or [])}
    q_info = ((manifest_case_lookup.get(case["case_id"]) or {}).get("queries") or [{}])[0]
    ver_info = (case.get("expected_verification") or [{}])[0]
    query_text = q_info.get("query") or ver_info.get("query") or "Verify compliance."
    as_of_date = q_info.get("as_of_date") or ver_info.get("valid_at")

    comparisons: list[dict[str, Any]] = []
    cmp_ms = 0.0
    if len(app_claim_ids) >= 2:
        try:
            cmp_resp, cmp_ms = client.compare_claims(
                claim_ids=app_claim_ids[:25],
                as_of_date=as_of_date,
            )
            comparisons = cmp_resp.get("comparisons") or []
        except Exception:  # noqa: BLE001
            comparisons = []

    amendment_count = 0
    has_amendment_lineage = False
    for app_doc_id in app_doc_ids:
        lin = lineage_by_app_doc.get(app_doc_id)
        if lin:
            steps = len(lin.get("lineage_steps") or []) + len(
                lin.get("unresolved_amendments") or []
            )
            amendment_count += steps
            if steps > 0 or int(lin.get("total_steps") or 0) > 0:
                has_amendment_lineage = True

    try:
        ver_rec, ver_ms = client.run_verification(
            query=query_text,
            document_ids=app_doc_ids,
            claim_ids=app_claim_ids,
            evidence_ids=app_ev_ids,
            as_of_date=as_of_date,
        )
        res_rec, res_ms = client.run_reasoning(
            query=query_text,
            document_ids=app_doc_ids,
            claim_ids=app_claim_ids,
            verification_id=ver_rec["verification_id"],
            as_of_date=as_of_date,
        )
        return {
            "case_id": case["case_id"],
            "verification_record": ver_rec,
            "reasoning_record": res_rec,
            "verification_decision": ver_rec.get("decision"),
            "reasoning_classification": res_rec.get("classification"),
            "reason_codes": list(res_rec.get("reason_codes") or ver_rec.get("reason_codes") or []),
            "review_required": bool(res_rec.get("review_required") or ver_rec.get("review_required")),
            "injection_flagged": bool(res_rec.get("injection_flagged") or ver_rec.get("injection_flagged")),
            "ai_confidence": res_rec.get("ai_confidence"),
            "comparisons": comparisons,
            "compare_ms": cmp_ms,
            "verification_ms": ver_ms,
            "reasoning_ms": res_ms,
            "actual_claims_count": len(app_claim_ids),
            "amendment_count": amendment_count,
            "has_amendment_lineage": has_amendment_lineage,
            "evidence_sample": [
                ev
                for g in case_synth_docs
                for ev in actual_evidence_by_doc.get(g, [])[:2]
            ][:4],
            "api_error": None,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "case_id": case["case_id"],
            "verification_decision": "ABSTAINED",
            "reasoning_classification": "AMBIGUOUS",
            "reason_codes": [],
            "review_required": True,
            "injection_flagged": False,
            "ai_confidence": None,
            "comparisons": comparisons,
            "compare_ms": cmp_ms,
            "verification_ms": 0.0,
            "reasoning_ms": 0.0,
            "actual_claims_count": len(app_claim_ids),
            "amendment_count": amendment_count,
            "has_amendment_lineage": has_amendment_lineage,
            "api_error": str(exc),
        }


def _run_concurrency_probe(
    sample_docs: list[dict[str, Any]],
    dataset_dir: Path,
    worker_counts: list[int],
    *,
    llm_mode: str,
) -> list[dict[str, Any]]:
    """Measure isolated upload + evidence/claim throughput across worker counts."""
    probe_docs = sample_docs[:12]
    if not probe_docs:
        return []
    results: list[dict[str, Any]] = []
    for workers in worker_counts:
        t0 = time.perf_counter()
        failures = 0
        with IsolatedServerManager(llm_mode=llm_mode) as srv:
            client = TruthGuardBenchmarkClient(srv.base_url)
            try:
                client.authenticate()
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futs = [
                        pool.submit(
                            _process_single_document,
                            client,
                            doc,
                            dataset_dir,
                            use_llm_claims=(llm_mode == "live"),
                        )
                        for doc in probe_docs
                    ]
                    for fut in as_completed(futs):
                        try:
                            res = fut.result()
                            if res.get("upload_failed"):
                                failures += 1
                        except Exception:  # noqa: BLE001
                            failures += 1
            finally:
                client.close()
        elapsed = max(time.perf_counter() - t0, 1e-6)
        results.append(
            {
                "concurrency": workers,
                "documents": len(probe_docs),
                "elapsed_seconds": round(elapsed, 3),
                "docs_per_minute": round(len(probe_docs) / (elapsed / 60.0), 2),
                "failures": failures,
            }
        )
    return results


def execute_benchmark(
    *,
    profile: str = "smoke",
    split: str = "all",
    llm_mode: str = "deterministic",
    api_url: str | None = None,
    isolated: bool = True,
    concurrency: int = 2,
    run_performance: bool = False,
    max_cases: int | None = None,
    cleanup: bool = False,
    confirm_delete: bool = False,
    llm_base_url: str | None = None,
    llm_model: str | None = None,
    llm_api_key: str | None = None,
    results_name: str | None = None,
) -> dict[str, Any]:
    """Execute end-to-end benchmark against real TruthGuard HTTP API and write all 10 reports."""
    dataset_dir, manifest, gold = _load_dataset(profile)
    all_cases: list[dict[str, Any]] = gold.get("cases") or []
    if split != "all":
        selected_cases = [c for c in all_cases if c.get("split") == split]
    else:
        selected_cases = list(all_cases)
    if max_cases is not None and max_cases > 0:
        selected_cases = selected_cases[:max_cases]

    needed_doc_ids = {doc_id for c in selected_cases for doc_id in (c.get("document_ids") or [])}
    manifest_docs = manifest.get("documents") or []
    gold_doc_truth = {d["doc_id"]: d for d in (gold.get("document_truth") or [])}
    # Include all docs belonging to selected cases (plus standalone docs matching split if max_cases omitted)
    if max_cases is None and split == "all":
        selected_docs = list(manifest_docs)
    elif max_cases is None:
        selected_docs = [d for d in manifest_docs if d.get("split") == split or d["doc_id"] in needed_doc_ids]
    else:
        selected_docs = [d for d in manifest_docs if d["doc_id"] in needed_doc_ids]

    perf = PerformanceCollector()
    start_total = time.perf_counter()
    perf.sample_resources()

    use_isolated = isolated or not api_url
    server_ctx: IsolatedServerManager | None = None
    if use_isolated:
        server_ctx = IsolatedServerManager(
            llm_mode=llm_mode,
            llm_base_url=llm_base_url,
            llm_model=llm_model,
            llm_api_key=llm_api_key,
        )
        server_ctx.__enter__()
        target_url = server_ctx.base_url
    else:
        target_url = str(api_url)

    doc_id_map: dict[str, str] = {}
    actual_doc_details: dict[str, dict[str, Any]] = {}
    actual_evidence_by_doc: dict[str, list[dict[str, Any]]] = {}
    actual_claims_by_doc: dict[str, list[dict[str, Any]]] = {}
    lineage_by_app_doc: dict[str, dict[str, Any]] = {}
    actual_graph: dict[str, Any] = {"node_count": 0, "edge_count": 0, "nodes": [], "edges": []}
    actual_case_outputs: dict[str, dict[str, Any]] = {}
    settings_info: dict[str, Any] = {}

    client = TruthGuardBenchmarkClient(target_url)
    try:
        client.authenticate()
        settings_info = client.get_settings()

        # Pass 1: Concurrent Document Ingestion + Evidence + Claims
        print(f"[benchmark] Pass 1: Processing {len(selected_docs)} documents (concurrency={concurrency})...", flush=True)
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futs = [
                pool.submit(
                    _process_single_document,
                    client,
                    doc_entry,
                    dataset_dir,
                    use_llm_claims=(llm_mode == "live"),
                )
                for doc_entry in selected_docs
            ]
            for idx, fut in enumerate(as_completed(futs), start=1):
                res = fut.result()
                perf.upload_ms.append(res["upload_ms"])
                if res.get("upload_failed"):
                    perf.failures += 1
                    continue
                synth_id = res["synth_doc_id"]
                app_id = res["app_doc_id"]
                doc_id_map[synth_id] = app_id
                actual_doc_details[synth_id] = res["detail"]
                actual_evidence_by_doc[synth_id] = res["evidence"]
                actual_claims_by_doc[synth_id] = res["claims"]
                perf.stage_timings_ms.setdefault("EVIDENCE_EXTRACTION", []).append(res["ev_ms"])
                perf.stage_timings_ms.setdefault("CLAIM_EXTRACTION", []).append(res["cl_ms"])
                if idx % 25 == 0 or idx == len(selected_docs):
                    print(f"[benchmark] Pass 1 progress: {idx}/{len(selected_docs)} docs", flush=True)

        perf.sample_resources()

        # Pass 2: Extract Amendments sequentially/concurrently now that all target docs exist in DB
        ordered_app_docs = [
            doc_id_map[d["doc_id"]]
            for d in selected_docs
            if d["doc_id"] in doc_id_map
        ]
        print(f"[benchmark] Pass 2: Extracting amendments & lineage for {len(ordered_app_docs)} docs...", flush=True)
        for app_id in ordered_app_docs:
            _, am_ms = client.extract_amendments(app_id)
            perf.stage_timings_ms.setdefault("AMENDMENT_RESOLUTION", []).append(am_ms)

        # Sample full WorkflowRun endpoint telemetry on up to 8 representative documents
        for app_id in ordered_app_docs[:8]:
            wf_resp, wf_ms = client.run_document_workflow(app_id, async_mode=False)
            perf.workflow_ms.append(wf_ms)
            perf.record_stage_timings(wf_resp.get("stages") or [])

        # Fetch amendment lineage per uploaded doc (and profile query latency)
        for app_id in ordered_app_docs:
            lin, lin_ms = client.get_document_lineage(app_id)
            lineage_by_app_doc[app_id] = lin
            perf.amendment_query_ms.append(lin_ms)

        perf.sample_resources()

        # Pass 3: Graph Rebuild & Cache Query Timing
        print("[benchmark] Pass 3: Rebuilding & querying Temporal Conflict Graph...", flush=True)
        _, initial_rebuild_ms = client.rebuild_graph()
        perf.graph_rebuild_ms.append(initial_rebuild_ms)
        actual_graph, query_ms = client.get_graph(refresh=False)
        perf.graph_query_ms.append(query_ms)
        if run_performance:
            _, second_rebuild_ms = client.rebuild_graph()
            perf.graph_rebuild_ms.append(second_rebuild_ms)

        # Pass 4: Case-Level Cross-Doc Compare, Verification Gate & AI Reasoning
        print(f"[benchmark] Pass 4: Evaluating {len(selected_cases)} verification & reasoning cases...", flush=True)
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            cfuts = [
                pool.submit(
                    _evaluate_single_case,
                    client,
                    case,
                    manifest,
                    doc_id_map,
                    actual_evidence_by_doc,
                    actual_claims_by_doc,
                    lineage_by_app_doc,
                )
                for case in selected_cases
            ]
            for cidx, fut in enumerate(as_completed(cfuts), start=1):
                out = fut.result()
                actual_case_outputs[out["case_id"]] = out
                if out.get("verification_ms"):
                    perf.verification_ms.append(out["verification_ms"])
                if out.get("reasoning_ms"):
                    perf.reasoning_ms.append(out["reasoning_ms"])
                if out.get("api_error"):
                    perf.failures += 1
                if cidx % 20 == 0 or cidx == len(selected_cases):
                    print(f"[benchmark] Pass 4 progress: {cidx}/{len(selected_cases)} cases", flush=True)

        perf.sample_resources()

        if cleanup and not use_isolated:
            client.cleanup_uploaded_documents(confirm_delete=confirm_delete)
    finally:
        client.close()
        if server_ctx is not None:
            server_ctx.__exit__(None, None, None)

    total_elapsed = time.perf_counter() - start_total

    # Compute all metric suites
    selected_gold_docs = [gold_doc_truth[d["doc_id"]] for d in selected_docs if d["doc_id"] in gold_doc_truth]
    ext_metrics = evaluate_extraction(selected_gold_docs, actual_doc_details)
    ev_metrics = evaluate_evidence(selected_cases, actual_evidence_by_doc, doc_id_map)
    cl_metrics = evaluate_claims(selected_cases, actual_claims_by_doc, doc_id_map)
    cf_metrics = evaluate_conflicts(selected_cases, actual_case_outputs)
    tm_metrics = evaluate_temporal(
        selected_cases,
        {d["doc_id"]: d for d in selected_gold_docs},
        actual_case_outputs,
        actual_doc_details,
    )
    gr_metrics = evaluate_graph(selected_cases, actual_graph, doc_id_map)
    vr_metrics = evaluate_verification_and_grounding(selected_cases, actual_case_outputs)

    # Calibration samples
    cal_samples: list[tuple[float, int]] = []
    case_rows: list[dict[str, Any]] = []
    for case in selected_cases:
        cid = case["case_id"]
        out = actual_case_outputs.get(cid, {})
        gver = (case.get("expected_verification") or [{}])[0]
        exp_8 = gver.get("expected_verdict", "")
        pred_8 = out.get("reasoning_classification") or ""
        gate_ok = out.get("verification_decision") in set(gver.get("acceptable_verification_decisions") or [])
        conf = out.get("ai_confidence")
        if isinstance(conf, (int, float)):
            cal_samples.append((float(conf), 1 if pred_8 == exp_8 else 0))
        case_rows.append(
            {
                "case_id": cid,
                "split": case.get("split"),
                "scenario_type": case.get("scenario_type"),
                "difficulty": case.get("difficulty"),
                "expected_verdict": exp_8,
                "predicted_8class": pred_8,
                "verification_decision": out.get("verification_decision"),
                "acceptable_gate_match": gate_ok,
                "review_required": out.get("review_required"),
                "injection_flagged": out.get("injection_flagged"),
                "ai_confidence": conf,
                "error_category": "" if (pred_8 == exp_8 and gate_ok and not out.get("api_error")) else "MISMATCH",
                "verification_ms": round(float(out.get("verification_ms") or 0.0), 2),
                "reasoning_ms": round(float(out.get("reasoning_ms") or 0.0), 2),
            }
        )

    cal_metrics = compute_calibration(cal_samples)
    error_report = run_error_analysis(selected_cases, actual_case_outputs, gold_doc_truth)

    # Update error_category column in case_rows using exact categorized records
    err_cat_by_cid = {r["case_id"]: r["error_category"] for r in (error_report.get("error_records") or [])}
    for row in case_rows:
        if row["case_id"] in err_cat_by_cid:
            row["error_category"] = err_cat_by_cid[row["case_id"]]

    # Held-out test split subset scorecard
    test_cases = [c for c in selected_cases if c.get("split") == "test"]
    test_split_metrics: dict[str, Any] = {}
    if test_cases:
        test_doc_ids = {d_id for c in test_cases for d_id in (c.get("document_ids") or [])}
        test_gold_docs = [gold_doc_truth[d] for d in test_doc_ids if d in gold_doc_truth]
        test_split_metrics = {
            "case_count": len(test_cases),
            "document_count": len(test_gold_docs),
            "extraction": evaluate_extraction(test_gold_docs, actual_doc_details),
            "evidence": evaluate_evidence(test_cases, actual_evidence_by_doc, doc_id_map),
            "claims": evaluate_claims(test_cases, actual_claims_by_doc, doc_id_map),
            "conflicts": evaluate_conflicts(test_cases, actual_case_outputs),
            "verification": evaluate_verification_and_grounding(test_cases, actual_case_outputs),
        }

    total_claims_extracted = sum(len(v) for v in actual_claims_by_doc.values())
    perf_report = perf.build_report(
        total_elapsed_s=total_elapsed,
        docs_processed=len(selected_docs),
        claims_extracted=total_claims_extracted,
        conflicts_evaluated=len(selected_cases),
        llm_mode=llm_mode,
        concurrency=concurrency,
        db_backend="SQLite (isolated benchmark temp DB)" if use_isolated else "External target API DB",
    )
    if run_performance:
        perf_report["concurrency_scaling"] = _run_concurrency_probe(
            selected_docs,
            dataset_dir,
            [1, 2, 4],
            llm_mode=llm_mode,
        )

    honest_notes = [
        f"Executed mode: {llm_mode} ({settings_info.get('execution_mode_label', llm_mode)}).",
        (
            "Live LLM mode (Qwen3 / Ollama / OpenAI-compatible) was NOT RUN in this execution; "
            "all verification, conflict, temporal, graph, and safety scores reflect deterministic TruthGuard rules."
            if llm_mode == "deterministic"
            else f"Executed live LLM mode against model {settings_info.get('llm_model', llm_model)}."
        ),
        "TruthGuard exposes valid-time effective_date/expiry_date and as_of_date queries; separate bitemporal transaction-time rollback queries are not exposed.",
    ]

    benchmark_results = {
        "metadata": {
            "profile": profile,
            "split": split,
            "seed": manifest.get("seed"),
            "llm_mode": llm_mode,
            "concurrency": concurrency,
            "api_target": "isolated_uvicorn_temp_db" if use_isolated else target_url,
            "evaluated_documents": len(selected_docs),
            "evaluated_cases": len(selected_cases),
            "generated_at": datetime.now(UTC).isoformat(),
            "honest_notes": honest_notes,
        },
        "extraction": ext_metrics,
        "evidence": ev_metrics,
        "claims": cl_metrics,
        "conflicts": cf_metrics,
        "temporal": tm_metrics,
        "graph": gr_metrics,
        "verification": vr_metrics,
        "calibration": cal_metrics,
        "test_split_metrics": test_split_metrics,
        "error_analysis": error_report,
        "performance": perf_report,
    }

    resolved_results_name = (results_name or f"{profile}_{llm_mode}").strip()
    if not resolved_results_name or "/" in resolved_results_name or "\\" in resolved_results_name:
        raise ValueError(f"Invalid results_name: {resolved_results_name!r}")
    results_dir = BENCHMARK_ROOT / "results" / resolved_results_name
    report_paths = write_all_reports(
        results_dir=results_dir,
        dataset_dir=dataset_dir,
        benchmark_results=benchmark_results,
        case_rows=case_rows,
    )
    benchmark_results["report_files"] = {k: str(v) for k, v in report_paths.items()}
    return benchmark_results


def main() -> None:
    parser = argparse.ArgumentParser(description="Run TruthGuard end-to-end HTTP benchmark.")
    parser.add_argument("--profile", choices=["smoke", "standard", "stress"], default="smoke")
    parser.add_argument("--split", choices=["all", "dev", "validation", "test"], default="all")
    parser.add_argument("--llm-mode", choices=["deterministic", "live"], default="deterministic")
    parser.add_argument("--llm-base-url", default=None)
    parser.add_argument("--llm-model", default=None)
    parser.add_argument("--llm-api-key", default=None)
    parser.add_argument("--api-url", default=None)
    parser.add_argument("--isolated", action="store_true", help="Force isolated temporary Uvicorn + SQLite server.")
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--performance", action="store_true", help="Include concurrency scaling probe [1, 2, 4].")
    parser.add_argument("--max-cases", type=int, default=None)
    parser.add_argument("--cleanup", action="store_true")
    parser.add_argument("--confirm-delete", action="store_true")
    parser.add_argument(
        "--results-name",
        default=None,
        help="Optional output directory name under benchmark/results/ (defaults to <profile>_<llm_mode>).",
    )
    args = parser.parse_args()

    res = execute_benchmark(
        profile=args.profile,
        split=args.split,
        llm_mode=args.llm_mode,
        api_url=args.api_url,
        isolated=bool(args.isolated or not args.api_url),
        concurrency=max(1, args.concurrency),
        run_performance=bool(args.performance),
        max_cases=args.max_cases,
        cleanup=bool(args.cleanup),
        confirm_delete=bool(args.confirm_delete),
        llm_base_url=args.llm_base_url,
        llm_model=args.llm_model,
        llm_api_key=args.llm_api_key,
        results_name=args.results_name,
    )
    compact = {
        "profile": res["metadata"]["profile"],
        "llm_mode": res["metadata"]["llm_mode"],
        "evaluated_documents": res["metadata"]["evaluated_documents"],
        "evaluated_cases": res["metadata"]["evaluated_cases"],
        "extraction_success_rate": res["extraction"]["processing_success_rate"],
        "conflict_f1": res["conflicts"]["f1"],
        "classification_8class_accuracy": res["verification"]["classification_8class"]["accuracy"],
        "classification_8class_macro_f1": res["verification"]["classification_8class"]["macro_f1"],
        "gate_alignment_accuracy": res["verification"]["deterministic_gate_alignment"]["accuracy"],
        "prompt_injection_isolation": res["verification"]["ai_grounding"]["prompt_injection_safe_isolation_rate"],
        "total_duration_seconds": res["performance"]["total_duration_seconds"],
        "report_files": res["report_files"],
    }
    print(json.dumps(compact, indent=2))


if __name__ == "__main__":
    main()
