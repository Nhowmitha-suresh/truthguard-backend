"""JSONL Qwen3 chat dataset validator, leakage guard, and deterministic splitter."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.schemas.ai_lab import TRAINING_CATEGORIES

_DEFAULT_BENCHMARK_DATASETS_DIR = Path(__file__).resolve().parents[2] / "benchmark" / "datasets"


@lru_cache(maxsize=4)
def _load_heldout_test_signatures(benchmark_root_str: str) -> dict[str, Any]:
    """Collect held-out test split IDs, families, and org names from benchmark corpora."""
    root = Path(benchmark_root_str)
    test_doc_ids: set[str] = set()
    test_family_ids: set[str] = set()
    test_case_ids: set[str] = set()
    test_org_prefixes: set[str] = set()
    non_test_org_prefixes: set[str] = set()
    test_org_names: set[str] = set()
    non_test_org_names: set[str] = set()
    profiles_checked: list[str] = []

    if not root.exists():
        return {
            "profiles_checked": [],
            "test_doc_ids": set(),
            "test_family_ids": set(),
            "test_case_ids": set(),
            "exclusive_test_org_prefixes": set(),
            "exclusive_test_org_names": set(),
        }

    for profile_dir in sorted(root.iterdir()):
        if not profile_dir.is_dir():
            continue
        manifest_path = profile_dir / "manifest.json"
        if not manifest_path.exists():
            continue
        profiles_checked.append(profile_dir.name)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for doc in manifest.get("documents") or []:
            split = str(doc.get("split") or "").lower()
            prefix = str(doc.get("filename") or "").split("_")[0].lower()
            if split == "test":
                if doc.get("doc_id"):
                    test_doc_ids.add(str(doc["doc_id"]))
                if doc.get("case_family_id"):
                    test_family_ids.add(str(doc["case_family_id"]))
                if doc.get("case_id"):
                    test_case_ids.add(str(doc["case_id"]))
                if prefix:
                    test_org_prefixes.add(prefix)
            elif prefix:
                non_test_org_prefixes.add(prefix)

        gold_path = profile_dir / "gold_labels.json"
        if gold_path.exists():
            gold = json.loads(gold_path.read_text(encoding="utf-8"))
            for case in gold.get("cases") or []:
                split = str(case.get("split") or "").lower()
                if split == "test":
                    if case.get("case_id"):
                        test_case_ids.add(str(case["case_id"]))
                    if case.get("case_family_id"):
                        test_family_ids.add(str(case["case_family_id"]))
                    for did in case.get("document_ids") or []:
                        test_doc_ids.add(str(did))

    return {
        "profiles_checked": profiles_checked,
        "test_doc_ids": test_doc_ids,
        "test_family_ids": test_family_ids,
        "test_case_ids": test_case_ids,
        "exclusive_test_org_prefixes": test_org_prefixes - non_test_org_prefixes,
        "exclusive_test_org_names": test_org_names - non_test_org_names,
    }


def audit_record_against_test_split(
    obj: dict[str, Any],
    *,
    user_text: str = "",
    assistant_text: str = "",
    benchmark_datasets_dir: Path | None = None,
) -> list[str]:
    """Check whether a training example leaks held-out benchmark test identifiers."""
    root = benchmark_datasets_dir or _DEFAULT_BENCHMARK_DATASETS_DIR
    sigs = _load_heldout_test_signatures(str(root.resolve()))
    reasons: list[str] = []

    if str(obj.get("benchmark_split") or "").strip().lower() == "test":
        reasons.append("Benchmark held-out test records cannot be included in training datasets.")

    for key in ("doc_id", "document_id"):
        val = obj.get(key)
        if val and str(val) in sigs["test_doc_ids"]:
            reasons.append(f"Leaks held-out test document_id '{val}'.")
    doc_ids = obj.get("document_ids") or []
    if isinstance(doc_ids, list):
        for val in doc_ids:
            if str(val) in sigs["test_doc_ids"]:
                reasons.append(f"Leaks held-out test document_id '{val}'.")

    for key in ("group_id", "case_family_id", "scenario_id"):
        val = obj.get(key)
        if val and str(val) in sigs["test_family_ids"]:
            reasons.append(f"Leaks held-out test case_family_id '{val}'.")

    case_val = obj.get("case_id")
    if case_val and str(case_val) in sigs["test_case_ids"]:
        reasons.append(f"Leaks held-out test case_id '{case_val}'.")

    combined = f"{user_text}\n{assistant_text}"
    for did_match in re.findall(r"\bDOC-\d{5}-[A-Z0-9]+\b", combined):
        if did_match in sigs["test_doc_ids"]:
            reasons.append(f"Text references held-out test document '{did_match}'.")
            break
    for fam_match in re.findall(r"\b(?:FAM|TCG)-\d{5}\b", combined):
        if fam_match in sigs["test_family_ids"] or fam_match in sigs["test_case_ids"]:
            reasons.append(f"Text references held-out test family/case '{fam_match}'.")
            break

    return reasons


@dataclass
class ValidatedDatasetResult:
    """Structured outcome of validating and splitting a JSONL training dataset."""

    validation_status: str  # VALID | WARNING | INVALID
    file_sha256: str
    total_records: int
    valid_records: int
    invalid_records: int
    duplicate_records: int
    train_records: list[dict[str, Any]]
    val_records: list[dict[str, Any]]
    test_records: list[dict[str, Any]]
    category_counts: dict[str, int]
    split_manifest: dict[str, Any]
    validation_errors: list[dict[str, Any]]
    preview_samples: list[dict[str, Any]]


def _infer_or_validate_category(raw_category: Any, assistant_content: str) -> str | None:
    if isinstance(raw_category, str) and raw_category.strip().upper() in TRAINING_CATEGORIES:
        return raw_category.strip().upper()
    try:
        parsed = json.loads(assistant_content)
        if isinstance(parsed, dict):
            if "relationship" in parsed:
                return "CONFLICT_CLASSIFICATION"
            if "abstain" in parsed or "abstention_reason" in parsed:
                return "ABSTENTION"
            if "amendment" in parsed or "operation" in parsed:
                return "AMENDMENT_DETECTION"
    except Exception:
        pass
    return None


def validate_and_split_jsonl(
    content: str,
    *,
    org_data_approved: bool = False,
    seed: int = 42,
) -> ValidatedDatasetResult:
    """Validate Qwen3 chat JSONL records, detect duplicates/leakage, and split deterministically."""
    file_sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
    lines = [line for line in content.splitlines() if line.strip()]

    valid_items: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    previews: list[dict[str, Any]] = []
    seen_hashes: set[str] = set()
    category_counts: dict[str, int] = {cat: 0 for cat in TRAINING_CATEGORIES}
    duplicate_records = 0

    for line_idx, raw_line in enumerate(lines, start=1):
        try:
            obj = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            errors.append({"line": line_idx, "error": f"Malformed JSON: {exc.msg}"})
            continue

        if not isinstance(obj, dict):
            errors.append({"line": line_idx, "error": "Record must be a JSON object."})
            continue

        # Privacy & leakage safeguards
        source_kind = str(obj.get("source") or "synthetic").lower()
        if (
            source_kind in {"organization", "company", "confidential", "uploaded_doc"}
            and not org_data_approved
        ):
            errors.append(
                {
                    "line": line_idx,
                    "error": (
                        "Organisational/confidential record requires explicit approval "
                        "before training."
                    ),
                }
            )
            continue

        if str(obj.get("benchmark_split") or "").lower() == "test":
            errors.append(
                {
                    "line": line_idx,
                    "error": (
                        "Benchmark held-out test records cannot be included in training datasets."
                    ),
                }
            )
            continue

        messages = obj.get("messages")
        if not isinstance(messages, list) or len(messages) < 2:
            errors.append(
                {
                    "line": line_idx,
                    "error": (
                        "Record must contain a 'messages' list with user and assistant turns."
                    ),
                }
            )
            continue

        roles = [m.get("role") if isinstance(m, dict) else None for m in messages]
        if "user" not in roles or "assistant" not in roles:
            errors.append(
                {
                    "line": line_idx,
                    "error": "Messages must include both 'user' and 'assistant' roles.",
                }
            )
            continue

        bad_msg = False
        user_text = ""
        assistant_text = ""
        for m in messages:
            if not isinstance(m, dict) or m.get("role") not in {"system", "user", "assistant"}:
                bad_msg = True
                break
            c = m.get("content")
            if not isinstance(c, str) or not c.strip():
                bad_msg = True
                break
            if m["role"] == "user":
                user_text = c.strip()
            elif m["role"] == "assistant":
                assistant_text = c.strip()

        if bad_msg:
            errors.append(
                {
                    "line": line_idx,
                    "error": (
                        "Every message requires valid role (system/user/assistant) "
                        "and non-empty content."
                    ),
                }
            )
            continue

        leak_reasons = audit_record_against_test_split(
            obj, user_text=user_text, assistant_text=assistant_text
        )
        if leak_reasons:
            errors.append({"line": line_idx, "error": leak_reasons[0]})
            continue

        category = _infer_or_validate_category(obj.get("category"), assistant_text)
        if category is None:
            errors.append(
                {
                    "line": line_idx,
                    "error": "Missing or invalid 'category'. Allowed: "
                    + ", ".join(TRAINING_CATEGORIES),
                }
            )
            continue

        if category in {
            "CONFLICT_CLASSIFICATION",
            "CLAIM_EXTRACTION",
            "STRUCTURED_OUTPUT_GENERATION",
        }:
            try:
                parsed_out = json.loads(assistant_text)
                if not isinstance(parsed_out, (dict, list)):
                    raise ValueError("Assistant content must be a JSON object/array.")
            except Exception:
                errors.append(
                    {
                        "line": line_idx,
                        "error": (
                            f"Category {category} requires valid JSON in assistant response."
                        ),
                    }
                )
                continue

        dedup_hash = hashlib.sha256(f"{user_text}\n---\n{assistant_text}".encode()).hexdigest()
        if dedup_hash in seen_hashes:
            duplicate_records += 1
            errors.append(
                {"line": line_idx, "error": "Duplicate example (same user & assistant content)."}
            )
            continue
        seen_hashes.add(dedup_hash)

        group_key = str(
            obj.get("group_id")
            or obj.get("document_id")
            or obj.get("scenario_id")
            or hashlib.sha256(user_text[:80].lower().encode("utf-8")).hexdigest()[:12]
        )

        record_clean = {
            "category": category,
            "group_key": group_key,
            "messages": messages,
            "source": source_kind,
        }
        valid_items.append(record_clean)
        category_counts[category] = category_counts.get(category, 0) + 1

        if len(previews) < 12:
            previews.append(
                {
                    "line_number": line_idx,
                    "category": category,
                    "group_key": group_key,
                    "user_preview": user_text[:220],
                    "assistant_preview": assistant_text[:220],
                    "valid": True,
                    "errors": [],
                }
            )

    # Leakage-free grouped split (80% train / 10% val / 10% test grouped by group_key)
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in valid_items:
        groups.setdefault(item["group_key"], []).append(item)

    sorted_group_keys = sorted(
        groups.keys(),
        key=lambda gk: hashlib.sha256(f"{seed}:{gk}".encode()).hexdigest(),
    )

    train_records: list[dict[str, Any]] = []
    val_records: list[dict[str, Any]] = []
    test_records: list[dict[str, Any]] = []

    n_groups = len(sorted_group_keys)
    for idx, gk in enumerate(sorted_group_keys):
        grp_items = groups[gk]
        if n_groups >= 5:
            bucket = (idx * 10) // n_groups
            if bucket == 8:
                split_name = "validation"
                val_records.extend(grp_items)
            elif bucket >= 9:
                split_name = "test"
                test_records.extend(grp_items)
            else:
                split_name = "train"
                train_records.extend(grp_items)
        else:
            split_name = "train" if idx < max(1, n_groups - 1) else "test"
            if split_name == "train":
                train_records.extend(grp_items)
            else:
                test_records.extend(grp_items)

    for prev in previews:
        gk = prev.get("group_key")
        if any(r["group_key"] == gk for r in train_records):
            prev["split"] = "train"
        elif any(r["group_key"] == gk for r in val_records):
            prev["split"] = "validation"
        elif any(r["group_key"] == gk for r in test_records):
            prev["split"] = "test"

    total_records = len(lines)
    valid_count = len(valid_items)
    invalid_count = len(errors) - duplicate_records
    sigs = _load_heldout_test_signatures(str(_DEFAULT_BENCHMARK_DATASETS_DIR.resolve()))
    leakage_errors = [err for err in errors if "held-out test" in str(err.get("error", "")).lower()]

    if valid_count == 0:
        status = "INVALID"
    elif invalid_count > 0 or duplicate_records > 0:
        status = "WARNING"
    else:
        status = "VALID"

    split_manifest = {
        "strategy": "grouped_hash_split_leakage_free",
        "seed": seed,
        "distinct_groups": n_groups,
        "train_groups": len({r["group_key"] for r in train_records}),
        "val_groups": len({r["group_key"] for r in val_records}),
        "test_groups": len({r["group_key"] for r in test_records}),
        "leakage_audit": {
            "leakage_clean": len(leakage_errors) == 0,
            "leakage_violations_blocked": len(leakage_errors),
            "checked_profiles": sigs["profiles_checked"],
            "guarded_test_docs": len(sigs["test_doc_ids"]),
            "guarded_test_families": len(sigs["test_family_ids"]),
        },
    }

    return ValidatedDatasetResult(
        validation_status=status,
        file_sha256=file_sha256,
        total_records=total_records,
        valid_records=valid_count,
        invalid_records=max(0, invalid_count),
        duplicate_records=duplicate_records,
        train_records=train_records,
        val_records=val_records,
        test_records=test_records,
        category_counts={k: v for k, v in category_counts.items() if v > 0},
        split_manifest=split_manifest,
        validation_errors=errors[:100],
        preview_samples=previews,
    )
