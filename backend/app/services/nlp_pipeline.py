"""Deterministic linguistic analysis for policy/legal clauses (polarity, modality, exceptions)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_NEGATED_AMENDMENT_RE = re.compile(
    r"\b(?:does\s+not|do\s+not|did\s+not|will\s+not|shall\s+not|cannot|can\s+not|"
    r"is\s+not|are\s+not|never|neither|nor|not\s+intended\s+to)(?:\s+|,\s*)"
    r"(?:by\s+itself\s*,?\s*)?(?:amend|amends|supersede|supersedes|replace|replaces|modify|"
    r"modifies|override|overrides|alter|alters|repeal|repeals)\b|"
    r"\b(?:is\s+not|not)\s+(?:a|an)\s+(?:formally\s+approved\s+)?(?:policy\s+)?amendment\b",
    re.IGNORECASE,
)

_PARTIAL_CLAUSE_SCOPE_RE = re.compile(
    r"\b(?:replaces|amends|supersedes|modifies)\s+only\s+"
    r"((?:clause|section|article|paragraph|rule|item)\s+[A-Za-z0-9.]+)",
    re.IGNORECASE,
)

_PREAMBLE_RE = re.compile(
    r"^(?:"
    r"Standard\s+Terms\s*\([^)]{1,120}\)\s*:\s*|"
    r"It\s+is\s+(?:hereby\s+)?agreed\s+(?:by|between)\s+.{3,220}?\s+that\s+|"
    r"Pursuant\s+to\s+[^,;\n]{3,120},\s+|"
    r"In\s+accordance\s+with\s+[^,;\n]{3,120},\s+"
    r")+",
    re.IGNORECASE,
)

_CONDITION_RE = re.compile(
    r"\b(?P<cond>(?:provided\s+that|subject\s+to|if|where|when|"
    r"for\s+expenses\s+(?:below|under|above|exceeding|over)|"
    r"on\s+journeys\s+(?:above|exceeding|over|under|below))\s+[^.;\n]+?)(?:[.;]|$)",
    re.IGNORECASE,
)

_EXCEPTION_RE = re.compile(
    r"\b(?P<exc>(?:unless|except(?:\s+where|\s+when|\s+for|\s+as)?|"
    r"save\s+for|excluding)\s+[^.;\n]+?)(?:[.;]|$)",
    re.IGNORECASE,
)

_EXEMPTION_OBLIGATION_RE = re.compile(
    r"\b(?:need\s+not|are\s+not\s+required\s+to|is\s+not\s+required\s+to|"
    r"not\s+required\s+to|do\s+not\s+need\s+to|does\s+not\s+need\s+to|"
    r"exempt\s+from)\b",
    re.IGNORECASE,
)

_PROHIBITION_RE = re.compile(
    r"\b(?:must\s+not|shall\s+not|may\s+not|is\s+prohibited\s+from|"
    r"are\s+prohibited\s+from|cannot|can\s+not|is\s+not\s+permitted\s+to)\b",
    re.IGNORECASE,
)

_REQUIRED_RE = re.compile(
    r"\b(?:must|shall|is\s+required\s+to|are\s+required\s+to|required\s+to|"
    r"must\s+adhere\s+to|is\s+mandatory)\b",
    re.IGNORECASE,
)

_PERMITTED_RE = re.compile(
    r"\b(?:may|is\s+permitted\s+to|are\s+permitted\s+to|is\s+allowed\s+to|are\s+allowed\s+to)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class LinguisticAnalysis:
    """Structured linguistic features extracted from a policy/contract sentence."""

    cleaned_clause: str
    polarity: str  # POSITIVE | NEGATIVE
    modality: str  # REQUIRED | PERMITTED | PROHIBITED | POSSIBLE | ASSERTED
    negation_scope: str | None
    condition: str | None
    exception: str | None
    is_negated_amendment: bool
    partial_clause_scope: str | None


def is_negated_amendment_statement(text: str) -> bool:
    """Return True when a sentence explicitly denies amending/superseding another policy."""
    return bool(_NEGATED_AMENDMENT_RE.search(text or ""))


def strip_legal_preamble(text: str) -> str:
    """Remove boilerplate agreement/standard-terms preambles while keeping core rule."""
    cleaned = " ".join((text or "").strip().split())
    return _PREAMBLE_RE.sub("", cleaned).strip()


def analyze_policy_clause(text: str) -> LinguisticAnalysis:
    """Analyze polarity, deontic modality, negation scope, exceptions, and amendment negation."""
    normalized = " ".join((text or "").strip().split())
    cleaned = strip_legal_preamble(normalized)
    neg_amend = is_negated_amendment_statement(normalized)

    partial_match = _PARTIAL_CLAUSE_SCOPE_RE.search(normalized)
    partial_scope = partial_match.group(1) if partial_match else None

    exc_match = _EXCEPTION_RE.search(cleaned)
    exception_text = exc_match.group("exc").strip() if exc_match else None
    cond_match = _CONDITION_RE.search(cleaned)
    condition_text = cond_match.group("cond").strip() if cond_match else None

    exemption_match = _EXEMPTION_OBLIGATION_RE.search(cleaned)
    prohibition_match = _PROHIBITION_RE.search(cleaned)

    if exemption_match:
        polarity = "NEGATIVE"
        modality = "PERMITTED"
        negation_scope = exemption_match.group(0).strip()
    elif prohibition_match:
        polarity = "NEGATIVE"
        modality = "PROHIBITED"
        negation_scope = prohibition_match.group(0).strip()
    elif neg_amend:
        polarity = "NEGATIVE"
        modality = "ASSERTED"
        neg_m = _NEGATED_AMENDMENT_RE.search(normalized)
        negation_scope = neg_m.group(0).strip() if neg_m else "negated amendment"
    elif _REQUIRED_RE.search(cleaned):
        polarity = "POSITIVE"
        modality = "REQUIRED"
        negation_scope = None
    elif _PERMITTED_RE.search(cleaned):
        polarity = "POSITIVE"
        modality = "PERMITTED"
        negation_scope = None
    else:
        polarity = "POSITIVE"
        modality = "ASSERTED"
        negation_scope = None

    return LinguisticAnalysis(
        cleaned_clause=cleaned,
        polarity=polarity,
        modality=modality,
        negation_scope=negation_scope,
        condition=condition_text,
        exception=exception_text,
        is_negated_amendment=neg_amend,
        partial_clause_scope=partial_scope,
    )
