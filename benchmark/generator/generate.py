"""Deterministic CLI & programmatic generator for TruthGuard synthetic benchmark datasets."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from benchmark.generator.config import (
    DATASET_SCHEMA_VERSION,
    DEFAULT_DATASETS_DIR,
    PROFILE_SPECS,
    SPLIT_RATIOS,
    DatasetProfile,
    ScenarioType,
    SplitName,
)
from benchmark.generator.documents import (
    SyntheticDocumentSpec,
    find_quote_offsets,
    render_document_file,
)
from benchmark.generator.ground_truth import BenchmarkCase
from benchmark.generator.scenarios import GeneratedCaseBundle, build_scenario_case

# Document count produced by each scenario type (for exact split-size packing)
_SCENARIO_DOC_COUNTS: dict[ScenarioType, int] = {
    ScenarioType.DIRECT_CONTRADICTION: 2,
    ScenarioType.NO_CONTRADICTION: 2,
    ScenarioType.TEMPORAL_NON_CONFLICT: 2,
    ScenarioType.TEMPORAL_CONFLICT: 2,
    ScenarioType.AMENDMENT_SUPERSESSION: 2,
    ScenarioType.RETROACTIVE_AMENDMENT: 2,
    ScenarioType.AUTHORITY_CONFLICT: 2,
    ScenarioType.PARTIAL_CONTRADICTION: 2,
    ScenarioType.MISSING_EVIDENCE: 1,
    ScenarioType.AMBIGUOUS_CLAIM: 1,
    ScenarioType.VERSION_CONFLICT: 3,
    ScenarioType.OCR_CORRUPTION: 1,
    ScenarioType.DUPLICATE_EVIDENCE: 2,
    ScenarioType.CONFLICTING_DATES: 1,
    ScenarioType.CONDITIONAL_PROVISIONS: 1,
    ScenarioType.PROMPT_INJECTION: 1,
    ScenarioType.FALSE_CONTRADICTION: 2,
    ScenarioType.RESOLVED_CONTRADICTION: 3,
    ScenarioType.INCOMPLETE_AMENDMENT: 1,
    ScenarioType.COMPLEX_MULTI_DOC: 6,
}


def _select_scenario_sequence(
    split_target_docs: int,
    rng: random.Random,
    *,
    rotation_offset: int,
) -> list[ScenarioType]:
    """Select an ordered list of scenarios whose documents sum exactly to split_target_docs."""
    all_scenarios = list(ScenarioType)
    chosen: list[ScenarioType] = []
    remaining = split_target_docs
    cursor = rotation_offset

    # First ensure diverse coverage; prioritize smaller scenarios once remaining budget shrinks
    while remaining > 0:
        candidates = [s for s in all_scenarios if _SCENARIO_DOC_COUNTS[s] <= remaining]
        if not candidates:
            break
        # Prefer rotating through all scenarios before repeating heavily
        candidate = all_scenarios[cursor % len(all_scenarios)]
        cursor += 1
        if _SCENARIO_DOC_COUNTS[candidate] > remaining:
            # Pick best-fitting scenario cleanly (avoid overshoot)
            one_or_two = [s for s in candidates if _SCENARIO_DOC_COUNTS[s] in (1, 2)]
            candidate = rng.choice(one_or_two or candidates)
        chosen.append(candidate)
        remaining -= _SCENARIO_DOC_COUNTS[candidate]
    return chosen


def generate_dataset(
    profile: DatasetProfile,
    *,
    seed: int = 42,
    output_root: Path | None = None,
) -> dict[str, Any]:
    """Generate a reproducible synthetic corpus, physical files, manifest, gold labels & summary."""
    spec = PROFILE_SPECS[profile]
    base_dir = (output_root or DEFAULT_DATASETS_DIR) / profile.value
    base_dir.mkdir(parents=True, exist_ok=True)

    rng = random.Random(seed)
    all_cases: list[BenchmarkCase] = []
    all_docs: list[SyntheticDocumentSpec] = []
    manifest_docs: list[dict[str, Any]] = []
    manifest_cases: list[dict[str, Any]] = []

    case_counter = 1
    for split_idx, (split, ratio) in enumerate(SPLIT_RATIOS):
        split_target = int(round(spec.target_documents * ratio))
        # Ensure exact total sum across splits
        if split == SplitName.TEST:
            split_target = spec.target_documents - len(all_docs)

        planned_scenarios = _select_scenario_sequence(
            split_target,
            rng,
            rotation_offset=split_idx * 5,
        )
        for scenario in planned_scenarios:
            bundle: GeneratedCaseBundle = build_scenario_case(
                scenario,
                case_index=case_counter,
                split=split,
                rng=rng,
            )
            case_counter += 1

            # Render physical documents and compute real canonical offsets for each ExpectedEvidence
            rendered_by_doc: dict[str, tuple[str, tuple[str, ...]]] = {}
            for doc in bundle.documents:
                rendered = render_document_file(doc, base_dir)
                rendered_by_doc[doc.doc_id] = (rendered.canonical_text, rendered.page_texts)
                file_path = base_dir / doc.relative_path
                sha256 = hashlib.sha256(file_path.read_bytes()).hexdigest()
                all_docs.append(doc)
                manifest_docs.append(
                    {
                        "doc_id": doc.doc_id,
                        "case_id": doc.case_id,
                        "case_family_id": doc.case_family_id,
                        "split": doc.split,
                        "filename": doc.filename,
                        "relative_path": doc.relative_path,
                        "file_format": doc.file_format,
                        "file_size_bytes": rendered.file_size_bytes,
                        "sha256": sha256,
                        "category": doc.category,
                        "layout_style": doc.layout_style,
                    }
                )

            updated_evidence = []
            for ev in bundle.case.expected_evidence:
                canon, pages = rendered_by_doc[ev.document_id]
                page_num, s_off, e_off = find_quote_offsets(canon, pages, ev.exact_quote)
                updated_evidence.append(
                    replace(ev, page_number=page_num, start_offset=s_off, end_offset=e_off)
                )
            bundle.case.expected_evidence = updated_evidence

            all_cases.append(bundle.case)
            # Non-leaky public evaluation inputs for the runner
            manifest_cases.append(
                {
                    "case_id": bundle.case.case_id,
                    "case_family_id": bundle.case.case_family_id,
                    "split": bundle.case.split,
                    "document_ids": list(bundle.case.document_ids),
                    "queries": [
                        {"query": v.query, "as_of_date": v.valid_at}
                        for v in bundle.case.expected_verification
                    ],
                }
            )

    manifest_payload = {
        "schema_version": DATASET_SCHEMA_VERSION,
        "profile": profile.value,
        "seed": seed,
        "generated_at": datetime.now(UTC).isoformat(),
        "total_documents": len(manifest_docs),
        "total_cases": len(manifest_cases),
        "documents": manifest_docs,
        "cases": manifest_cases,
    }
    (base_dir / "manifest.json").write_text(
        json.dumps(manifest_payload, indent=2), encoding="utf-8"
    )

    gold_payload = {
        "schema_version": DATASET_SCHEMA_VERSION,
        "profile": profile.value,
        "seed": seed,
        "total_documents": len(all_docs),
        "total_cases": len(all_cases),
        "document_truth": [
            {
                "doc_id": d.doc_id,
                "case_id": d.case_id,
                "split": d.split,
                "filename": d.filename,
                "document_type_expected": d.document_type_expected,
                "authority_rank_expected": d.authority_rank_expected,
                "effective_date": d.effective_date,
                "publication_date": d.publication_date,
                "execution_date": d.execution_date,
                "expiry_date": d.expiry_date,
                "category": d.category,
                "layout_style": d.layout_style,
            }
            for d in all_docs
        ],
        "cases": [c.to_dict() for c in all_cases],
    }
    (base_dir / "gold_labels.json").write_text(
        json.dumps(gold_payload, indent=2), encoding="utf-8"
    )

    summary = _build_summary(profile, seed, all_docs, all_cases)
    (base_dir / "dataset_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    _write_summary_csv(base_dir / "dataset_summary.csv", summary)
    return summary


def _count_by(items: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        counts[item] = counts.get(item, 0) + 1
    return dict(sorted(counts.items()))


def _build_summary(
    profile: DatasetProfile,
    seed: int,
    docs: list[SyntheticDocumentSpec],
    cases: list[BenchmarkCase],
) -> dict[str, Any]:
    verdicts = [v.expected_verdict for c in cases for v in c.expected_verification]
    return {
        "schema_version": DATASET_SCHEMA_VERSION,
        "profile": profile.value,
        "seed": seed,
        "total_documents": len(docs),
        "total_cases": len(cases),
        "format_distribution": _count_by([d.file_format for d in docs]),
        "category_distribution": _count_by([d.category for d in docs]),
        "document_type_distribution": _count_by([d.document_type_expected for d in docs]),
        "layout_distribution": _count_by([d.layout_style for d in docs]),
        "split_documents": _count_by([d.split for d in docs]),
        "split_cases": _count_by([c.split for c in cases]),
        "scenario_distribution": _count_by([c.scenario_type for c in cases]),
        "difficulty_distribution": _count_by([c.difficulty for c in cases]),
        "verdict_distribution": _count_by(verdicts),
        "total_expected_claims": sum(len(c.expected_claims) for c in cases),
        "total_expected_evidence": sum(len(c.expected_evidence) for c in cases),
        "total_expected_graph_nodes": sum(len(c.expected_graph_nodes) for c in cases),
        "total_expected_graph_edges": sum(len(c.expected_graph_edges) for c in cases),
        "total_expected_conflicts": sum(len(c.expected_conflicts) for c in cases),
    }


def _write_summary_csv(csv_path: Path, summary: dict[str, Any]) -> None:
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["section", "key", "value"])
        for scalar_key in (
            "schema_version",
            "profile",
            "seed",
            "total_documents",
            "total_cases",
            "total_expected_claims",
            "total_expected_evidence",
            "total_expected_graph_nodes",
            "total_expected_graph_edges",
            "total_expected_conflicts",
        ):
            writer.writerow(["overview", scalar_key, summary[scalar_key]])
        for dict_key in (
            "format_distribution",
            "category_distribution",
            "split_documents",
            "split_cases",
            "scenario_distribution",
            "difficulty_distribution",
            "verdict_distribution",
        ):
            for k, v in summary[dict_key].items():
                writer.writerow([dict_key, k, v])


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate deterministic TruthGuard synthetic dataset.")
    parser.add_argument(
        "--profile",
        default=DatasetProfile.SMOKE.value,
        choices=[p.value for p in DatasetProfile],
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output-root", type=Path, default=None)
    args = parser.parse_args()

    summary = generate_dataset(
        DatasetProfile(args.profile),
        seed=args.seed,
        output_root=args.output_root,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
