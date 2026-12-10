"""Tests verifying temporal interval overlap calculations and point-in-time validity."""

from __future__ import annotations

from datetime import date

from benchmark.generator.temporal import compute_interval_overlap, is_active_at


def test_interval_overlap_non_overlapping_and_overlapping() -> None:
    ov_disjoint, s1, e1 = compute_interval_overlap(
        date(2024, 1, 1), date(2024, 12, 31), date(2025, 1, 1), date(2025, 12, 31)
    )
    assert ov_disjoint is False
    assert s1 is None and e1 is None

    ov_overlap, s2, e2 = compute_interval_overlap(
        date(2024, 1, 1), date(2025, 6, 30), date(2025, 1, 1), None
    )
    assert ov_overlap is True
    assert s2 == date(2025, 1, 1)
    assert e2 == date(2025, 6, 30)


def test_is_active_at_boundaries() -> None:
    assert is_active_at(date(2025, 1, 1), date(2025, 12, 31), date(2025, 1, 1)) is True
    assert is_active_at(date(2025, 1, 1), date(2025, 12, 31), date(2025, 12, 31)) is True
    assert is_active_at(date(2025, 1, 1), date(2025, 12, 31), date(2026, 1, 1)) is False
    assert is_active_at(None, date(2025, 12, 31), date(2025, 6, 1)) is False
