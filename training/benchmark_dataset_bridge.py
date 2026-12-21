"""Build leakage-free Qwen3 chat fine-tuning datasets from non-test synthetic corpora."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from training.dataset_validator import (
    _DEFAULT_BENCHMARK_DATASETS_DIR,
    validate_and_split_jsonl,
)

_SYSTEM_PROMPT = (
    "You are TruthGuard, a document verification assistant. Use supplied evidence, "
    "identify uncertainty, respect dates and authority scope, and never invent citations."
)

_DEFAULT_OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "ai_lab" / "curated_corpus"


def generate_benchmark_training_jsonl(
    *,
    profile: str = "standard",
    benchmark_datasets_dir: Path | None = None,
    include_complex_travel: bool = True,
    max_per_category: int = 40,
) -> tuple[str, dict[str, Any]]:
    """Convert non-test (dev/validation) benchmark cases into Qwen3 chat JSONL records.

    Strictly excludes any held-out benchmark split ('test') documents or case families.
    """
    datasets_dir = benchmark_datasets_dir or _DEFAULT_BENCHMARK_DATASETS_DIR
    gold_path = datasets_dir / profile / "gold_labels.json"
    if not gold_path.exists():
        raise FileNotFoundError(f"Benchmark gold labels not found: {gold_path}")

    gold = json.loads(gold_path.read_text(encoding="utf-8"))
    doc_truth_map = {
        str(d["doc_id"]): d for d in (gold.get("document_truth") or []) if d.get("doc_id")
    }

    records_by_cat: dict[str, list[dict[str, Any]]] = {
        "CLAIM_EXTRACTION": [],
        "CLAIM_NORMALISATION": [],
        "AMENDMENT_DETECTION": [],
        "CONFLICT_CLASSIFICATION": [],
        "TEMPORAL_REASONING": [],
        "AUTHORITY_INTERPRETATION": [],
        "EVIDENCE_GROUNDED_ANSWERING": [],
        "ABSTENTION": [],
        "STRUCTURED_OUTPUT_GENERATION": [],
    }
    excluded_test_cases = 0

    for case in gold.get("cases") or []:
        split = str(case.get("split") or "").lower()
        if split == "test":
            excluded_test_cases += 1
            continue

        cid = str(case["case_id"])
        fam_id = str(case["case_family_id"])
        doc_ids = [str(d) for d in (case.get("document_ids") or [])]
        claims = case.get("expected_claims") or []
        conflicts = case.get("expected_conflicts") or []
        amendments = case.get("expected_amendment_relationships") or []
        intervals = case.get("expected_temporal_intervals") or []
        verifications = case.get("expected_verification") or []
        claim_by_id = {str(c["claim_id"]): c for c in claims if c.get("claim_id")}

        # 1. CLAIM_EXTRACTION & CLAIM_NORMALISATION & STRUCTURED_OUTPUT_GENERATION
        if claims:
            cl = claims[0]
            doc_info = doc_truth_map.get(str(cl.get("document_id")), {})
            if len(records_by_cat["CLAIM_EXTRACTION"]) < max_per_category:
                records_by_cat["CLAIM_EXTRACTION"].append(
                    {
                        "category": "CLAIM_EXTRACTION",
                        "group_id": fam_id,
                        "benchmark_split": split,
                        "document_ids": [str(cl.get("document_id"))],
                        "source": "synthetic",
                        "messages": [
                            {"role": "system", "content": _SYSTEM_PROMPT},
                            {
                                "role": "user",
                                "content": (
                                    "Extract structured policy claims from "
                                    f"[{doc_info.get('filename', cl.get('document_id'))}]: "
                                    f"{cl['exact_text']}"
                                ),
                            },
                            {
                                "role": "assistant",
                                "content": json.dumps(
                                    {
                                        "claims": [
                                            {
                                                "subject": cl.get("normalized_subject"),
                                                "predicate": cl.get("normalized_predicate"),
                                                "value": cl.get("normalized_object"),
                                                "unit": cl.get("normalized_unit"),
                                                "claim_type": cl.get("claim_type"),
                                                "scope": cl.get("scope"),
                                                "effective_date": cl.get("valid_from"),
                                            }
                                        ]
                                    },
                                    ensure_ascii=False,
                                ),
                            },
                        ],
                    }
                )
            if len(records_by_cat["CLAIM_NORMALISATION"]) < max_per_category:
                records_by_cat["CLAIM_NORMALISATION"].append(
                    {
                        "category": "CLAIM_NORMALISATION",
                        "group_id": fam_id,
                        "benchmark_split": split,
                        "document_ids": [str(cl.get("document_id"))],
                        "source": "synthetic",
                        "messages": [
                            {"role": "system", "content": _SYSTEM_PROMPT},
                            {
                                "role": "user",
                                "content": f"Normalize claim statement ({cid}): {cl['exact_text']}",
                            },
                            {
                                "role": "assistant",
                                "content": json.dumps(
                                    {
                                        "normalized_subject": cl.get("normalized_subject"),
                                        "normalized_predicate": cl.get("normalized_predicate"),
                                        "normalized_value": cl.get("normalized_object"),
                                        "normalized_unit": cl.get("normalized_unit"),
                                        "valid_from": cl.get("valid_from"),
                                        "valid_to": cl.get("valid_to"),
                                    },
                                    ensure_ascii=False,
                                ),
                            },
                        ],
                    }
                )
            if len(records_by_cat["STRUCTURED_OUTPUT_GENERATION"]) < max_per_category:
                gv = verifications[0] if verifications else {}
                records_by_cat["STRUCTURED_OUTPUT_GENERATION"].append(
                    {
                        "category": "STRUCTURED_OUTPUT_GENERATION",
                        "group_id": fam_id,
                        "benchmark_split": split,
                        "document_ids": doc_ids,
                        "source": "synthetic",
                        "messages": [
                            {"role": "system", "content": _SYSTEM_PROMPT},
                            {
                                "role": "user",
                                "content": (
                                    "Return strict JSON verification structure for query: "
                                    f"{gv.get('query', cl['exact_text'])} "
                                    f"(as_of={gv.get('valid_at')})"
                                ),
                            },
                            {
                                "role": "assistant",
                                "content": json.dumps(
                                    {
                                        "classification": gv.get("expected_verdict", "SUPPORTED"),
                                        "abstention_codes": gv.get("expected_abstention_codes", []),
                                        "requires_human_review": bool(
                                            gv.get("requires_human_review", False)
                                        ),
                                        "subject": cl.get("normalized_subject"),
                                        "value": cl.get("normalized_object"),
                                        "unit": cl.get("normalized_unit"),
                                    },
                                    ensure_ascii=False,
                                ),
                            },
                        ],
                    }
                )

        # 2. AMENDMENT_DETECTION
        if amendments and len(records_by_cat["AMENDMENT_DETECTION"]) < max_per_category:
            am = amendments[0]
            src_info = doc_truth_map.get(str(am.get("source_document_id")), {})
            tgt_info = doc_truth_map.get(str(am.get("target_document_id")), {})
            records_by_cat["AMENDMENT_DETECTION"].append(
                {
                    "category": "AMENDMENT_DETECTION",
                    "group_id": fam_id,
                    "benchmark_split": split,
                    "document_ids": doc_ids,
                    "source": "synthetic",
                    "messages": [
                        {"role": "system", "content": _SYSTEM_PROMPT},
                        {
                            "role": "user",
                            "content": (
                                "Determine amendment operation from "
                                f"{src_info.get('filename', am.get('source_document_id'))} "
                                "targeting "
                                f"{tgt_info.get('filename', am.get('target_document_id'))} "
                                f"({am.get('target_clause')}, effective={am.get('valid_from')}, "
                                f"incomplete={am.get('is_incomplete')})."
                            ),
                        },
                        {
                            "role": "assistant",
                            "content": json.dumps(
                                {
                                    "operation": am.get("operation"),
                                    "target_clause": am.get("target_clause"),
                                    "valid_from": am.get("valid_from"),
                                    "is_retroactive": bool(am.get("is_retroactive", False)),
                                    "is_incomplete": bool(am.get("is_incomplete", False)),
                                    "flags": am.get("expected_flags") or [],
                                },
                                ensure_ascii=False,
                            ),
                        },
                    ],
                }
            )

        # 3. CONFLICT_CLASSIFICATION
        if conflicts and len(records_by_cat["CONFLICT_CLASSIFICATION"]) < max_per_category:
            cf = conflicts[0]
            ca = claim_by_id.get(str(cf.get("claim_a_id")))
            cb = claim_by_id.get(str(cf.get("claim_b_id")))
            if ca and cb:
                records_by_cat["CONFLICT_CLASSIFICATION"].append(
                    {
                        "category": "CONFLICT_CLASSIFICATION",
                        "group_id": fam_id,
                        "benchmark_split": split,
                        "document_ids": doc_ids,
                        "source": "synthetic",
                        "messages": [
                            {"role": "system", "content": _SYSTEM_PROMPT},
                            {
                                "role": "user",
                                "content": (
                                    f"Compare claims ({cid}):\n"
                                    f"Claim A: {ca['exact_text']}\n"
                                    f"Claim B: {cb['exact_text']}"
                                ),
                            },
                            {
                                "role": "assistant",
                                "content": json.dumps(
                                    {
                                        "relationship": cf.get("conflict_category")
                                        if cf.get("conflict_exists")
                                        else "AGREEMENT",
                                        "conflict_exists": bool(cf.get("conflict_exists")),
                                        "rationale": cf.get("rationale"),
                                        "winning_document_id": cf.get("winning_document_id"),
                                    },
                                    ensure_ascii=False,
                                ),
                            },
                        ],
                    }
                )

        # 4. TEMPORAL_REASONING
        if (
            intervals
            and verifications
            and len(records_by_cat["TEMPORAL_REASONING"]) < max_per_category
        ):
            gv = verifications[0]
            iv_summary = "; ".join(
                f"{iv.get('claim_id')}: valid "
                f"{iv.get('valid_from')}..{iv.get('valid_to') or 'open'} "
                f"(retroactive={iv.get('is_retroactive')}, ambiguous={iv.get('is_ambiguous_date')})"
                for iv in intervals
            )
            records_by_cat["TEMPORAL_REASONING"].append(
                {
                    "category": "TEMPORAL_REASONING",
                    "group_id": fam_id,
                    "benchmark_split": split,
                    "document_ids": doc_ids,
                    "source": "synthetic",
                    "messages": [
                        {"role": "system", "content": _SYSTEM_PROMPT},
                        {
                            "role": "user",
                            "content": (
                                f"Evaluate temporal applicability as of {gv.get('valid_at')} "
                                f"for query: {gv.get('query')}\nIntervals: {iv_summary}"
                            ),
                        },
                        {
                            "role": "assistant",
                            "content": (
                                f"[{gv.get('expected_verdict')}] {gv.get('explanation', '')}"
                            ).strip(),
                        },
                    ],
                }
            )

        # 5. AUTHORITY_INTERPRETATION
        if (
            case.get("scenario_type") == "AUTHORITY_CONFLICT"
            and verifications
            and len(records_by_cat["AUTHORITY_INTERPRETATION"]) < max_per_category
        ):
            gv = verifications[0]
            ranks = ", ".join(
                f"{doc_truth_map[did].get('document_type_expected')} "
                f"(rank {doc_truth_map[did].get('authority_rank_expected')})"
                for did in doc_ids
                if did in doc_truth_map
            )
            records_by_cat["AUTHORITY_INTERPRETATION"].append(
                {
                    "category": "AUTHORITY_INTERPRETATION",
                    "group_id": fam_id,
                    "benchmark_split": split,
                    "document_ids": doc_ids,
                    "source": "synthetic",
                    "messages": [
                        {"role": "system", "content": _SYSTEM_PROMPT},
                        {
                            "role": "user",
                            "content": (
                                f"Assess authority precedence ({ranks}) for: {gv.get('query')}"
                            ),
                        },
                        {
                            "role": "assistant",
                            "content": (
                                f"[{gv.get('expected_verdict')}] {gv.get('explanation', '')}"
                            ).strip(),
                        },
                    ],
                }
            )

        # 6. EVIDENCE_GROUNDED_ANSWERING
        if (
            verifications
            and claims
            and not verifications[0].get("requires_abstention")
            and len(records_by_cat["EVIDENCE_GROUNDED_ANSWERING"]) < max_per_category
        ):
            gv = verifications[0]
            ev_txt = claims[0]["exact_text"]
            records_by_cat["EVIDENCE_GROUNDED_ANSWERING"].append(
                {
                    "category": "EVIDENCE_GROUNDED_ANSWERING",
                    "group_id": fam_id,
                    "benchmark_split": split,
                    "document_ids": doc_ids,
                    "source": "synthetic",
                    "messages": [
                        {"role": "system", "content": _SYSTEM_PROMPT},
                        {
                            "role": "user",
                            "content": (f"Evidence excerpt: {ev_txt}\nQuestion: {gv.get('query')}"),
                        },
                        {
                            "role": "assistant",
                            "content": (
                                f"Based on verified source text ('{ev_txt[:120]}...'), "
                                f"status is {gv.get('expected_verdict')}: "
                                f"{gv.get('explanation', '')}"
                            ),
                        },
                    ],
                }
            )

        # 7. ABSTENTION
        if (
            verifications
            and verifications[0].get("requires_abstention")
            and len(records_by_cat["ABSTENTION"]) < max_per_category
        ):
            gv = verifications[0]
            reasons = gv.get("expected_abstention_codes") or ["UNCOVERED_MATERIAL_CLAIM"]
            records_by_cat["ABSTENTION"].append(
                {
                    "category": "ABSTENTION",
                    "group_id": fam_id,
                    "benchmark_split": split,
                    "document_ids": doc_ids,
                    "source": "synthetic",
                    "messages": [
                        {"role": "system", "content": _SYSTEM_PROMPT},
                        {
                            "role": "user",
                            "content": (
                                f"Scenario ({case.get('scenario_type')}): {gv.get('query')} "
                                f"[as_of={gv.get('valid_at')}]"
                            ),
                        },
                        {
                            "role": "assistant",
                            "content": json.dumps(
                                {
                                    "abstain": True,
                                    "abstention_reason": reasons[0],
                                    "requires_human_review": bool(
                                        gv.get("requires_human_review", True)
                                    ),
                                    "explanation": gv.get("explanation", ""),
                                },
                                ensure_ascii=False,
                            ),
                        },
                    ],
                }
            )

    # Supplement AUTHORITY_INTERPRETATION & TEMPORAL_REASONING from the complex travel corpus (dev)
    travel_gold_path = datasets_dir / "complex_travel_conflict" / "gold_labels.json"
    travel_doc_ids = [
        "TRV-DOC-01",
        "TRV-DOC-02",
        "TRV-DOC-03",
        "TRV-DOC-04",
        "TRV-DOC-05",
        "TRV-DOC-06",
        "TRV-DOC-07",
        "TRV-DOC-08",
        "TRV-DOC-09",
        "TRV-DOC-10",
    ]
    if travel_gold_path.exists():
        travel_gold = json.loads(travel_gold_path.read_text(encoding="utf-8"))
        travel_doc_ids = [
            str(d["doc_id"]) for d in (travel_gold.get("document_truth") or []) if d.get("doc_id")
        ] or travel_doc_ids

    if include_complex_travel and travel_gold_path.exists():
        if len(records_by_cat["TEMPORAL_REASONING"]) < max_per_category:
            records_by_cat["TEMPORAL_REASONING"].extend(
                [
                    {
                        "category": "TEMPORAL_REASONING",
                        "group_id": "TRV-COMPLEX-2025",
                        "benchmark_split": "dev",
                        "document_ids": travel_doc_ids,
                        "source": "synthetic",
                        "messages": [
                            {"role": "system", "content": _SYSTEM_PROMPT},
                            {
                                "role": "user",
                                "content": (
                                    "Northstar Components Travel Policy (2025-10-15 query): "
                                    "Master policy hotel INR 6,000; Amendment A (2025-04-01) "
                                    "INR 7,500; Amendment B (2025-09-01) INR 8,000 and meal "
                                    "INR 900; Draft C INR 10,000 (unapproved); Amendment D "
                                    "(2025-12-01) meal INR 1,000. "
                                    "Which hotel & meal cap apply on 2025-10-15?"
                                ),
                            },
                            {
                                "role": "assistant",
                                "content": (
                                    "As of 2025-10-15, Amendment B applies: hotel cap INR 8,000 "
                                    "per night and full-day meal INR 900. Unapproved Draft C "
                                    "never applies, and Amendment D does not become effective "
                                    "until 2025-12-01."
                                ),
                            },
                        ],
                    },
                    {
                        "category": "TEMPORAL_REASONING",
                        "group_id": "TRV-COMPLEX-2025",
                        "benchmark_split": "dev",
                        "document_ids": travel_doc_ids,
                        "source": "synthetic",
                        "messages": [
                            {"role": "system", "content": _SYSTEM_PROMPT},
                            {
                                "role": "user",
                                "content": (
                                    "Northstar Components Travel Policy (2025-12-10 query): "
                                    "Amendment B (2025-09-01) set hotel INR 8,000 and meal "
                                    "INR 900. Amendment D (2025-12-01) sets meal INR 1,000 and "
                                    "deadline 25 days while keeping hotel unchanged. "
                                    "What applies on 2025-12-10?"
                                ),
                            },
                            {
                                "role": "assistant",
                                "content": (
                                    "As of 2025-12-10, Amendment D partially supersedes meal "
                                    "allowance (INR 1,000 full day) and deadline (25 days), "
                                    "while inheriting unchanged hotel cap INR 8,000 per night."
                                ),
                            },
                        ],
                    },
                ]
            )
        if len(records_by_cat["AUTHORITY_INTERPRETATION"]) < max_per_category:
            records_by_cat["AUTHORITY_INTERPRETATION"].append(
                {
                    "category": "AUTHORITY_INTERPRETATION",
                    "group_id": "TRV-COMPLEX-2025",
                    "benchmark_split": "dev",
                    "document_ids": ["TRV-DOC-03", "TRV-DOC-05", "TRV-DOC-06"],
                    "source": "synthetic",
                    "messages": [
                        {"role": "system", "content": _SYSTEM_PROMPT},
                        {
                            "role": "user",
                            "content": (
                                "Can a Regional Operations Manager email approve business class "
                                "instead of VP written approval, or does Project NC-044 "
                                "contract INR 9,000 hotel rate change internal travel policy?"
                            ),
                        },
                        {
                            "role": "assistant",
                            "content": (
                                "Neither overrides internal policy: an informal manager email "
                                "(EMPLOYEE_RECORD) cannot amend the VP written-approval rule, "
                                "and Contract NC-2025-044 is a customer-scoped exception."
                            ),
                        },
                    ],
                }
            )

    all_records: list[dict[str, Any]] = []
    seen_pairs: set[str] = set()
    unique_counts: dict[str, int] = {}
    for cat, cat_rows in records_by_cat.items():
        kept = 0
        for row in cat_rows:
            msgs = row.get("messages") or []
            u_txt = next((m["content"] for m in msgs if m.get("role") == "user"), "")
            a_txt = next((m["content"] for m in msgs if m.get("role") == "assistant"), "")
            pair_key = f"{u_txt.strip()}\n---\n{a_txt.strip()}"
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)
            all_records.append(row)
            kept += 1
            if kept >= max_per_category:
                break
        unique_counts[cat] = kept

    jsonl_content = "\n".join(json.dumps(r, ensure_ascii=False) for r in all_records) + (
        "\n" if all_records else ""
    )
    meta = {
        "profile": profile,
        "total_generated": len(all_records),
        "excluded_heldout_test_cases": excluded_test_cases,
        "category_counts": unique_counts,
    }
    return jsonl_content, meta


def export_curated_training_corpus(
    *,
    output_dir: Path = _DEFAULT_OUT_DIR,
    profile: str = "standard",
    seed: int = 42,
) -> dict[str, Any]:
    """Generate, validate, leakage-audit, and materialize splits to disk."""
    output_dir.mkdir(parents=True, exist_ok=True)
    jsonl_content, gen_meta = generate_benchmark_training_jsonl(profile=profile)
    validated = validate_and_split_jsonl(jsonl_content, org_data_approved=False, seed=seed)

    (output_dir / "source.jsonl").write_text(jsonl_content, encoding="utf-8")
    for fname, rows in (
        ("train.jsonl", validated.train_records),
        ("val.jsonl", validated.val_records),
        ("test.jsonl", validated.test_records),
    ):
        (output_dir / fname).write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else ""),
            encoding="utf-8",
        )

    summary = {
        **gen_meta,
        "validation_status": validated.validation_status,
        "valid_records": validated.valid_records,
        "invalid_records": validated.invalid_records,
        "duplicate_records": validated.duplicate_records,
        "train_count": len(validated.train_records),
        "val_count": len(validated.val_records),
        "test_count": len(validated.test_records),
        "split_manifest": validated.split_manifest,
        "output_dir": str(output_dir),
    }
    (output_dir / "leakage_audit.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Build leakage-free Qwen3 corpus from benchmark.")
    parser.add_argument("--profile", default="standard")
    parser.add_argument("--out-dir", type=Path, default=_DEFAULT_OUT_DIR)
    args = parser.parse_args()
    res = export_curated_training_corpus(output_dir=args.out_dir, profile=args.profile)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
