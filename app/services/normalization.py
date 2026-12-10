"""Deterministic, conservative normalizers for dates, money, percentages, quantities, and names."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

_ONES: dict[str, int] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}

_TENS: dict[str, int] = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}

_MONTHS: dict[str, int] = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}

_CURRENCY_MAP: dict[str, str] = {
    "$": "USD",
    "usd": "USD",
    "dollar": "USD",
    "dollars": "USD",
    "€": "EUR",
    "eur": "EUR",
    "euro": "EUR",
    "euros": "EUR",
    "£": "GBP",
    "gbp": "GBP",
    "pound": "GBP",
    "pounds": "GBP",
    "₹": "INR",
    "inr": "INR",
    "rs": "INR",
    "rs.": "INR",
    "rupee": "INR",
    "rupees": "INR",
}

_DURATION_UNIT_MAP: dict[str, str] = {
    "day": "days",
    "days": "days",
    "calendar day": "calendar_days",
    "calendar days": "calendar_days",
    "business day": "business_days",
    "business days": "business_days",
    "working day": "business_days",
    "working days": "business_days",
    "workday": "business_days",
    "workdays": "business_days",
    "week": "weeks",
    "weeks": "weeks",
    "month": "months",
    "months": "months",
    "year": "years",
    "years": "years",
    "hour": "hours",
    "hours": "hours",
    "work hour": "hours",
    "work hours": "hours",
    "working hour": "hours",
    "working hours": "hours",
}

_ISO_DATE_RE = re.compile(r"\b(\d{4})[-/](\d{2})[-/](\d{2})\b")
_DMY_NAMED_RE = re.compile(
    r"\b(\d{1,2})\s+(January|Jan|February|Feb|March|Mar|April|Apr|May|June|Jun|"
    r"July|Jul|August|Aug|September|Sept|Sep|October|Oct|November|Nov|December|Dec)"
    r",?\s+(\d{4})\b",
    re.IGNORECASE,
)
_MDY_NAMED_RE = re.compile(
    r"\b(January|Jan|February|Feb|March|Mar|April|Apr|May|June|Jun|"
    r"July|Jul|August|Aug|September|Sept|Sep|October|Oct|November|Nov|December|Dec)"
    r"\s+(\d{1,2}),?\s+(\d{4})\b",
    re.IGNORECASE,
)
_NUMERIC_SLASH_DATE_RE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})\b")
_PARTIAL_DATE_RE = re.compile(
    r"\b(?:(January|February|March|April|May|June|July|August|September|October|"
    r"November|December)\s+(?:\d{1,2}|\d{4})|Q[1-4]\s+\d{4})\b",
    re.IGNORECASE,
)

_MONEY_PREFIX_RE = re.compile(
    r"(?:(\$|€|£|₹)\s*(\d[\d,]*(?:\.\d{1,2})?)|"
    r"\b(USD|EUR|GBP|INR|Rs\.?)\s+(\d[\d,]*(?:\.\d{1,2})?))",
    re.IGNORECASE,
)
_MONEY_SUFFIX_RE = re.compile(
    r"\b(\d[\d,]*(?:\.\d{1,2})?)\s+(USD|EUR|GBP|INR|dollars?|euros?|pounds?|rupees?)\b",
    re.IGNORECASE,
)

_PERCENT_RE = re.compile(
    r"\b(\d+(?:\.\d+)?|[a-z]+(?:-[a-z]+)?)\s*(?:%|percent|per\s+cent)\b",
    re.IGNORECASE,
)
_PERCENT_SYMBOL_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")

_QUANTITY_RE = re.compile(
    r"\b(\d+(?:\.\d+)?|[a-z]+(?:-[a-z]+)?)\s+"
    r"(calendar\s+days?|business\s+days?|working\s+days?|workdays?|working\s+hours?|work\s+hours?|days?|weeks?|months?|years?|hours?)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class NormalizedDateResult:
    original_text: str
    normalized_date: date | None
    iso_string: str | None
    ambiguous: bool


@dataclass(frozen=True)
class NormalizedMoneyResult:
    original_text: str
    amount: str
    currency: str


@dataclass(frozen=True)
class NormalizedPercentageResult:
    original_text: str
    value: str
    unit: str = "percent"


@dataclass(frozen=True)
class NormalizedQuantityResult:
    original_text: str
    value: str
    unit: str


def parse_number_token(token: str) -> str | None:
    """Convert numeric or English word number ('thirty') to canonical decimal string."""
    cleaned = token.strip().lower().replace(",", "")
    if not cleaned:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", cleaned):
        try:
            dec = Decimal(cleaned)
            normalized = format(dec.normalize(), "f")
            if "." in normalized:
                normalized = normalized.rstrip("0").rstrip(".")
            return normalized or "0"
        except InvalidOperation:
            return None

    if cleaned in _ONES:
        return str(_ONES[cleaned])
    if cleaned in _TENS:
        return str(_TENS[cleaned])
    if "-" in cleaned:
        parts = cleaned.split("-")
        if len(parts) == 2 and parts[0] in _TENS and parts[1] in _ONES:
            return str(_TENS[parts[0]] + _ONES[parts[1]])
    if cleaned == "hundred":
        return "100"
    return None


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def normalize_date_expression(text: str) -> NormalizedDateResult | None:
    """Extract and conservatively normalize an unambiguous date expression to ISO 8601."""
    if not text or not text.strip():
        return None

    iso_match = _ISO_DATE_RE.search(text)
    if iso_match:
        parsed = _safe_date(
            int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3))
        )
        if parsed is None:
            return NormalizedDateResult(iso_match.group(0), None, None, ambiguous=True)
        return NormalizedDateResult(iso_match.group(0), parsed, parsed.isoformat(), ambiguous=False)

    dmy_match = _DMY_NAMED_RE.search(text)
    if dmy_match:
        day = int(dmy_match.group(1))
        month = _MONTHS[dmy_match.group(2).lower()]
        year = int(dmy_match.group(3))
        parsed = _safe_date(year, month, day)
        if parsed is None:
            return NormalizedDateResult(dmy_match.group(0), None, None, ambiguous=True)
        return NormalizedDateResult(dmy_match.group(0), parsed, parsed.isoformat(), ambiguous=False)

    mdy_match = _MDY_NAMED_RE.search(text)
    if mdy_match:
        month = _MONTHS[mdy_match.group(1).lower()]
        day = int(mdy_match.group(2))
        year = int(mdy_match.group(3))
        parsed = _safe_date(year, month, day)
        if parsed is None:
            return NormalizedDateResult(mdy_match.group(0), None, None, ambiguous=True)
        return NormalizedDateResult(mdy_match.group(0), parsed, parsed.isoformat(), ambiguous=False)

    slash_match = _NUMERIC_SLASH_DATE_RE.search(text)
    if slash_match:
        first = int(slash_match.group(1))
        second = int(slash_match.group(2))
        year_raw = slash_match.group(3)
        if len(year_raw) == 2 or (first <= 12 and second <= 12):
            return NormalizedDateResult(slash_match.group(0), None, None, ambiguous=True)
        year = int(year_raw)
        parsed = _safe_date(year, second, first) if first > 12 else _safe_date(year, first, second)
        if parsed is None:
            return NormalizedDateResult(slash_match.group(0), None, None, ambiguous=True)
        return NormalizedDateResult(
            slash_match.group(0), parsed, parsed.isoformat(), ambiguous=False
        )

    partial_match = _PARTIAL_DATE_RE.search(text)
    if partial_match:
        return NormalizedDateResult(partial_match.group(0), None, None, ambiguous=True)

    return None


def normalize_money_expression(text: str) -> NormalizedMoneyResult | None:
    """Extract and normalize monetary values without performing currency conversion."""
    if not text or not text.strip():
        return None

    prefix_match = _MONEY_PREFIX_RE.search(text)
    if prefix_match:
        raw_curr = prefix_match.group(1) or prefix_match.group(3)
        raw_amount = prefix_match.group(2) or prefix_match.group(4)
        amount = parse_number_token(raw_amount)
        if amount is not None and raw_curr:
            currency = _CURRENCY_MAP[raw_curr.lower()]
            return NormalizedMoneyResult(prefix_match.group(0), amount, currency)

    suffix_match = _MONEY_SUFFIX_RE.search(text)
    if suffix_match:
        amount = parse_number_token(suffix_match.group(1))
        currency = _CURRENCY_MAP.get(suffix_match.group(2).lower())
        if amount is not None and currency:
            return NormalizedMoneyResult(suffix_match.group(0), amount, currency)

    return None


def find_all_money_expressions(text: str) -> list[NormalizedMoneyResult]:
    """Extract all monetary expressions present in a sentence in order of appearance."""
    if not text or not text.strip():
        return []
    hits: list[tuple[int, NormalizedMoneyResult]] = []
    for match in _MONEY_PREFIX_RE.finditer(text):
        raw_curr = match.group(1) or match.group(3)
        raw_amount = match.group(2) or match.group(4)
        amount = parse_number_token(raw_amount)
        if amount is not None and raw_curr:
            currency = _CURRENCY_MAP.get(raw_curr.lower())
            if currency:
                hits.append(
                    (match.start(), NormalizedMoneyResult(match.group(0), amount, currency))
                )
    for match in _MONEY_SUFFIX_RE.finditer(text):
        amount = parse_number_token(match.group(1))
        currency = _CURRENCY_MAP.get(match.group(2).lower())
        if amount is not None and currency:
            hits.append((match.start(), NormalizedMoneyResult(match.group(0), amount, currency)))
    hits.sort(key=lambda item: item[0])
    return [res for _, res in hits]


def normalize_percentage_expression(text: str) -> NormalizedPercentageResult | None:
    """Extract and normalize percentage values while preserving the original expression."""
    if not text or not text.strip():
        return None

    sym_match = _PERCENT_SYMBOL_RE.search(text)
    if sym_match:
        value = parse_number_token(sym_match.group(1))
        if value is not None:
            return NormalizedPercentageResult(sym_match.group(0), value)

    word_match = _PERCENT_RE.search(text)
    if word_match:
        value = parse_number_token(word_match.group(1))
        if value is not None:
            return NormalizedPercentageResult(word_match.group(0), value)

    return None


def normalize_quantity_expression(text: str) -> NormalizedQuantityResult | None:
    """Extract and conservatively normalize quantities and durations."""
    if not text or not text.strip():
        return None

    match = _QUANTITY_RE.search(text)
    if not match:
        return None

    value = parse_number_token(match.group(1))
    if value is None:
        return None

    raw_unit = " ".join(match.group(2).lower().split())
    unit = _DURATION_UNIT_MAP.get(raw_unit)
    if not unit:
        return None

    return NormalizedQuantityResult(match.group(0), value, unit)


def normalize_name(name: str) -> str:
    """Conservatively normalize entity names (whitespace collapse, punctuation trim, lowercase)."""
    collapsed = " ".join(name.strip().strip(",;:").split()).strip(",;:").strip()
    return collapsed.lower()


_DURATION_UNITS_ALL = frozenset(
    {"hours", "days", "calendar_days", "business_days", "weeks", "months", "years"}
)


def to_canonical_duration_days(
    value: Decimal,
    unit: str,
    *,
    hours_per_day: Decimal = Decimal("8"),
) -> Decimal | None:
    """Convert compatible duration units into canonical days for safe comparison.

    Exact calendar relations are preserved (1 week = 7 days, 1 year = 12 months,
    1 month = 30 days, 1 business/work day = hours_per_day work hours).
    """
    u = unit.strip().lower()
    if u in {"days", "calendar_days", "business_days"}:
        return value
    if u == "weeks":
        return value * Decimal("7")
    if u == "months":
        return value * Decimal("30")
    if u == "years":
        return value * Decimal("360")
    if u == "hours":
        return value / hours_per_day
    return None


def are_duration_units_convertible(unit_a: str | None, unit_b: str | None) -> bool:
    """Return True when two units belong to convertible duration families."""
    if not unit_a or not unit_b:
        return False
    ua = unit_a.strip().lower()
    ub = unit_b.strip().lower()
    if ua == ub:
        return True
    # Only convert days/calendar_days vs business_days explicitly when non-strict,
    # whereas weeks<->days, years<->months, months<->years, hours<->days are clean.
    if {ua, ub} in ({"calendar_days", "business_days"},):
        return False
    return ua in _DURATION_UNITS_ALL and ub in _DURATION_UNITS_ALL
