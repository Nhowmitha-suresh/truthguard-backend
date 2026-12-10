"""Temporal interval modeling, overlap math, and bitemporal snapshot helpers for benchmark truth."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class TemporalIntervalSpec:
    interval_id: str
    document_id: str
    claim_id: str
    valid_from: date | None
    valid_to: date | None
    recorded_from: date
    recorded_to: date | None = None
    is_retroactive: bool = False
    is_ambiguous_date: bool = False
    date_semantics_note: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "interval_id": self.interval_id,
            "document_id": self.document_id,
            "claim_id": self.claim_id,
            "valid_from": self.valid_from.isoformat() if self.valid_from else None,
            "valid_to": self.valid_to.isoformat() if self.valid_to else None,
            "recorded_from": self.recorded_from.isoformat(),
            "recorded_to": self.recorded_to.isoformat() if self.recorded_to else None,
            "is_retroactive": self.is_retroactive,
            "is_ambiguous_date": self.is_ambiguous_date,
            "date_semantics_note": self.date_semantics_note,
        }


def compute_interval_overlap(
    start_a: date | None,
    end_a: date | None,
    start_b: date | None,
    end_b: date | None,
) -> tuple[bool, date | None, date | None]:
    """Return (overlaps, overlap_start, overlap_end) for inclusive date intervals.

    None start implies -infinity (unknown start treats conservatively); None end implies +infinity.
    """
    if start_a is None or start_b is None:
        return False, None, None

    eff_start = max(start_a, start_b)
    if end_a is None and end_b is None:
        return True, eff_start, None
    if end_a is None:
        eff_end = end_b
    elif end_b is None:
        eff_end = end_a
    else:
        eff_end = min(end_a, end_b)

    assert eff_end is not None
    if eff_start <= eff_end:
        return True, eff_start, eff_end
    return False, None, None


def is_active_at(valid_from: date | None, valid_to: date | None, as_of: date) -> bool:
    """Return True if valid_from <= as_of <= valid_to (open-ended end allowed)."""
    if valid_from is None:
        return False
    if as_of < valid_from:
        return False
    if valid_to is not None and as_of > valid_to:
        return False
    return True
