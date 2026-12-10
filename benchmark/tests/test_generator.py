"""Tests for deterministic synthetic dataset generation and file rendering."""

from __future__ import annotations

import json
from pathlib import Path

from benchmark.generator.config import DatasetProfile
from benchmark.generator.generate import generate_dataset
from benchmark.validate import validate_dataset


def test_smoke_generation_is_deterministic(tmp_path: Path) -> None:
    out_a = tmp_path / "run_a"
    out_b = tmp_path / "run_b"

    summary_a = generate_dataset(DatasetProfile.SMOKE, seed=42, output_root=out_a)
    summary_b = generate_dataset(DatasetProfile.SMOKE, seed=42, output_root=out_b)

    assert summary_a["total_documents"] == 100
    assert summary_a["total_cases"] == summary_b["total_cases"]
    assert summary_a["format_distribution"] == summary_b["format_distribution"]
    assert summary_a["scenario_distribution"] == summary_b["scenario_distribution"]

    man_a = json.loads((out_a / "smoke" / "manifest.json").read_text(encoding="utf-8"))
    man_b = json.loads((out_b / "smoke" / "manifest.json").read_text(encoding="utf-8"))
    hashes_a = {d["doc_id"]: d["sha256"] for d in man_a["documents"]}
    hashes_b = {d["doc_id"]: d["sha256"] for d in man_b["documents"]}
    assert hashes_a == hashes_b


def test_generated_smoke_corpus_passes_validator(tmp_path: Path) -> None:
    generate_dataset(DatasetProfile.SMOKE, seed=77, output_root=tmp_path)
    report = validate_dataset(tmp_path / "smoke")
    assert report["valid"] is True
    assert report["error_count"] == 0
    assert report["validated_documents"] == 100
    assert {"pdf", "docx", "txt"}.issubset(
        {
            d["file_format"]
            for d in json.loads((tmp_path / "smoke" / "manifest.json").read_text(encoding="utf-8"))["documents"]
        }
    )
