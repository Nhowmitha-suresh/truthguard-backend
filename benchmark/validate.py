"""Consistency, file-integrity, split-leakage, and temporal validity validator for generated datasets."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any

import pymupdf
from docx import Document as DocxDocument

from benchmark.generator.config import DEFAULT_DATASETS_DIR, DatasetProfile


def validate_dataset(profile_dir: Path) -> dict[str, Any]:
    """Validate manifest, physical files, unreadable files, label consistency, and split isolation."""
    errors: list[str] = []
    manifest_path = profile_dir / "manifest.json"
    gold_path = profile_dir / "gold_labels.json"

    if not manifest_path.exists():
        raise FileNotFoundError(f"Missing manifest: {manifest_path}")
    if not gold_path.exists():
        raise FileNotFoundError(f"Missing gold labels: {gold_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    gold = json.loads(gold_path.read_text(encoding="utf-8"))

    doc_splits: dict[str, str] = {}
    family_splits: dict[str, set[str]] = {}
    org_prefixes_by_split: dict[str, set[str]] = {}

    for doc in manifest["documents"]:
        doc_id = doc["doc_id"]
        split = doc["split"]
        doc_splits[doc_id] = split
        family_splits.setdefault(doc["case_family_id"], set()).add(split)
        org_prefixes_by_split.setdefault(split, set()).add(doc["filename"].split("_")[0])

        # Check filename never leaks scenario/gold verdict labels
        lower_name = doc["filename"].lower()
        for forbidden in ("contradict", "verified", "abstention", "gold_label"):
            if forbidden in lower_name:
                errors.append(f"Filename spoiler {doc['filename']} contains {forbidden}")

        file_path = profile_dir / doc["relative_path"]
        if not file_path.exists():
            errors.append(f"Missing physical file: {file_path}")
            continue
        raw = file_path.read_bytes()
        if not raw:
            errors.append(f"Empty file: {file_path}")
            continue
        sha = hashlib.sha256(raw).hexdigest()
        if sha != doc["sha256"]:
            errors.append(f"SHA-256 mismatch for {doc_id}")

        fmt = doc["file_format"]
        try:
            if fmt == "pdf":
                if not raw.startswith(b"%PDF-"):
                    errors.append(f"Invalid PDF header in {doc_id}")
                with pymupdf.open(stream=raw, filetype="pdf") as pdf:
                    extracted = "\n".join(p.get_text("text") for p in pdf).strip()
                    if not extracted:
                        errors.append(f"Empty extracted text in PDF {doc_id}")
            elif fmt == "docx":
                docx_obj = DocxDocument(BytesIO(raw))
                extracted = "\n".join(p.text for p in docx_obj.paragraphs).strip()
                if not extracted:
                    errors.append(f"Empty extracted text in DOCX {doc_id}")
            elif fmt == "txt":
                extracted = raw.decode("utf-8").strip()
                if not extracted:
                    errors.append(f"Empty TXT {doc_id}")
        except Exception as exc:
            errors.append(f"Failed parsing {doc_id} ({fmt}): {exc}")

    # Leakage checks: case families and entity short codes must never cross split boundaries
    for fam, splits in family_splits.items():
        if len(splits) > 1:
            errors.append(f"Lineage leakage: case_family {fam} spans multiple splits {splits}")

    split_names = list(org_prefixes_by_split.keys())
    for i in range(len(split_names)):
        for j in range(i + 1, len(split_names)):
            overlap = org_prefixes_by_split[split_names[i]] & org_prefixes_by_split[split_names[j]]
            if overlap:
                errors.append(
                    f"Entity leakage between {split_names[i]} and {split_names[j]}: {overlap}"
                )

    # Case & ground-truth reference consistency checks
    for case in gold["cases"]:
        cid = case["case_id"]
        doc_set = set(case["document_ids"])
        for d_id in doc_set:
            if d_id not in doc_splits:
                errors.append(f"Case {cid} references unknown doc_id {d_id}")
            elif doc_splits[d_id] != case["split"]:
                errors.append(f"Case {cid} doc {d_id} split mismatch")

        ev_ids = {ev["evidence_id"] for ev in case["expected_evidence"]}
        for ev in case["expected_evidence"]:
            if ev["document_id"] not in doc_set:
                errors.append(f"Case {cid} evidence {ev['evidence_id']} doc not in case")
            if ev["end_offset"] <= ev["start_offset"]:
                errors.append(f"Case {cid} evidence {ev['evidence_id']} invalid offsets")

        for cl in case["expected_claims"]:
            if cl["document_id"] not in doc_set:
                errors.append(f"Case {cid} claim {cl['claim_id']} doc not in case")
            for eid in cl["evidence_ids"]:
                if eid not in ev_ids:
                    errors.append(f"Case {cid} claim {cl['claim_id']} missing evidence {eid}")

        for iv in case["expected_temporal_intervals"]:
            vf = iv.get("valid_from")
            vt = iv.get("valid_to")
            if vf and vt and date.fromisoformat(vt) < date.fromisoformat(vf):
                errors.append(f"Case {cid} temporal interval {iv['interval_id']} inverted dates")

        node_ids = {n["node_id"] for n in case["expected_graph_nodes"]}
        for edge in case["expected_graph_edges"]:
            if edge["expected_status"] != "FORBIDDEN":
                if edge["source_node_id"] not in node_ids or edge["target_node_id"] not in node_ids:
                    errors.append(
                        f"Case {cid} graph edge {edge['edge_id']} references missing node"
                    )

    return {
        "valid": len(errors) == 0,
        "error_count": len(errors),
        "errors": errors[:50],
        "validated_documents": len(manifest["documents"]),
        "validated_cases": len(gold["cases"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate generated TruthGuard synthetic dataset.")
    parser.add_argument(
        "--profile",
        default=DatasetProfile.SMOKE.value,
        choices=[p.value for p in DatasetProfile],
    )
    parser.add_argument("--datasets-dir", type=Path, default=DEFAULT_DATASETS_DIR)
    args = parser.parse_args()

    report = validate_dataset(args.datasets_dir / args.profile)
    print(json.dumps(report, indent=2))
    if not report["valid"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
