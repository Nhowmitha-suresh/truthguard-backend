"""Unit tests for deterministic normalization of dates, money, percentages, and quantities."""

from __future__ import annotations

from datetime import date

import pytest

from app.services.normalization import (
    normalize_date_expression,
    normalize_money_expression,
    normalize_name,
    normalize_percentage_expression,
    normalize_quantity_expression,
)


@pytest.mark.parametrize(
    ("raw", "expected_date"),
    [
        ("Effective date: 2025-03-01", date(2025, 3, 1)),
        ("Valid from 1 June 2025", date(2025, 6, 1)),
        ("Takes effect on March 15, 2025", date(2025, 3, 15)),
        ("Date: 2024/12/31", date(2024, 12, 31)),
    ],
)
def test_unambiguous_dates_normalize_to_iso(raw: str, expected_date: date) -> None:
    res = normalize_date_expression(raw)
    assert res is not None
    assert res.ambiguous is False
    assert res.normalized_date == expected_date
    assert res.iso_string == expected_date.isoformat()


@pytest.mark.parametrize(
    "raw",
    [
        "Effective 01/02/2025",
        "Due on 03-04-2025",
        "Starts June 1",
        "Planned for March 2025",
        "Invalid date 2025-02-30",
    ],
)
def test_ambiguous_or_partial_dates_are_flagged_not_guessed(raw: str) -> None:
    res = normalize_date_expression(raw)
    assert res is not None
    assert res.ambiguous is True
    assert res.normalized_date is None
    assert res.iso_string is None


@pytest.mark.parametrize(
    ("raw", "expected_amount", "expected_currency"),
    [
        ("Limit is $1,250.50 per trip.", "1250.5", "USD"),
        ("Payment fee is USD 500.", "500", "USD"),
        ("Budget cap of EUR 1,000.", "1000", "EUR"),
        ("Allowance of £250.", "250", "GBP"),
        ("Bonus of 300 dollars.", "300", "USD"),
    ],
)
def test_money_normalization_preserves_currency_without_conversion(
    raw: str, expected_amount: str, expected_currency: str
) -> None:
    res = normalize_money_expression(raw)
    assert res is not None
    assert res.amount == expected_amount
    assert res.currency == expected_currency


@pytest.mark.parametrize(
    ("raw", "expected_val"),
    [
        ("Penalty of 15%", "15"),
        ("Discount is 12.5 percent", "12.5"),
        ("Thirty per cent allocation", "30"),
    ],
)
def test_percentage_normalization(raw: str, expected_val: str) -> None:
    res = normalize_percentage_expression(raw)
    assert res is not None
    assert res.value == expected_val
    assert res.unit == "percent"


@pytest.mark.parametrize(
    ("raw", "expected_val", "expected_unit"),
    [
        ("within 30 days", "30", "days"),
        ("within thirty days", "30", "days"),
        ("twenty-five calendar days", "25", "calendar_days"),
        ("15 business days", "15", "business_days"),
        ("3 months notice", "3", "months"),
        ("2 years", "2", "years"),
        ("8 hours", "8", "hours"),
    ],
)
def test_quantity_and_duration_normalization(
    raw: str, expected_val: str, expected_unit: str
) -> None:
    res = normalize_quantity_expression(raw)
    assert res is not None
    assert res.value == expected_val
    assert res.unit == expected_unit


def test_conservative_name_normalization() -> None:
    assert normalize_name("  Human   Resources , ") == "human resources"
    assert normalize_name("Acme  Corp.") == "acme corp."
