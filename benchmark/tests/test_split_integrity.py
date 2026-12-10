"""Tests verifying zero entity/document leakage across dev, validation & test splits."""

from __future__ import annotations

import json
import random
from pathlib import Path

from benchmark.generator.config import DatasetProfile, SplitName
from benchmark.generator.entities import pick_org
from benchmark.generator.generate import generate_dataset


def test_disjoint_org_pools_per_split() -> None:
    rng = random.Random(123)
    dev_codes = {pick_org(SplitName.DEV, rng).short_code for _ in range(30)}
    val_codes = {pick_org(SplitName.VALIDATION, rng).short_code for _ in range(30)}
    test_codes = {pick_org(SplitName.TEST, rng).short_code for _ in range(30)}

    assert dev_codes.isdisjoint(val_codes)
    assert dev_codes.isdisjoint(test_codes)
    assert val_codes.isdisjoint(test_codes)


def test_no_case_or_document_crosses_splits(tmp_path: Path) -> None:
    generate_dataset(DatasetProfile.SMOKE, seed=42, output_root=tmp_path)
    gold = json.loads((tmp_path / "smoke" / "gold_labels.json").read_text(encoding="utf-8"))
    docs = {d["doc_id"]: d for d in gold["document_truth"]}

    for case in gold["cases"]:
        case_split = case["split"]
        for doc_id in case["document_ids"]:
            assert docs[doc_id]["split"] == case_split
