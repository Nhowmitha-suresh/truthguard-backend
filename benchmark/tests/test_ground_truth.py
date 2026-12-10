"""Tests for independent gold-label annotations, offsets, and label schema consistency."""

from __future__ import annotations

import json
from pathlib import Path

from benchmark.generator.config import BenchmarkVerdict, DatasetProfile
from benchmark.generator.generate import generate_dataset


def test_gold_labels_cover_all_8_verdicts_and_offsets_align(tmp_path: Path) -> None:
    generate_dataset(DatasetProfile.SMOKE, seed=42, output_root=tmp_path)
    smoke_dir = tmp_path / "smoke"
    manifest = json.loads((smoke_dir / "manifest.json").read_text(encoding="utf-8"))
    gold = json.loads((smoke_dir / "gold_labels.json").read_text(encoding="utf-8"))

    # Manifest must never leak scenario_type or ground truth verdicts
    for mdoc in manifest["documents"]:
        assert "scenario_type" not in mdoc
        assert "expected_verdict" not in mdoc
    for mcase in manifest["cases"]:
        assert "expected_verdict" not in mcase
        assert "expected_claims" not in mcase

    # Gold labels must cover all 8 BenchmarkVerdict values and have valid char offsets on positive quotes
    seen_verdicts: set[str] = set()
    for case in gold["cases"]:
        for ver in case.get("expected_verification") or []:
            seen_verdicts.add(ver["expected_verdict"])
        for ev in case.get("expected_evidence") or []:
            assert ev["exact_quote"]
            assert ev["start_offset"] >= 0
            assert ev["end_offset"] >= ev["start_offset"]

    expected_all = {v.value for v in BenchmarkVerdict}
    assert seen_verdicts == expected_all
