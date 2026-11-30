"""Deterministic, evidence-backed document classification."""

import re
from dataclasses import dataclass

from app.schemas.documents import ClassificationResult
from app.schemas.enums import (
    DOCUMENT_AUTHORITY_RANK,
    DocumentType,
    ExtractionMethod,
)


@dataclass(frozen=True)
class ClassificationRule:
    """A document type and its distinctive text patterns."""

    document_type: DocumentType
    patterns: tuple[str, ...]


RULES: tuple[ClassificationRule, ...] = (
    ClassificationRule(
        DocumentType.AMENDMENT,
        (
            r"\bamendment\s+(?:no\.?\s*)?\d+",
            r"\bhereby\s+amends?\b",
            r"\bdeed\s+of\s+amendment\b",
            r"\bmodified\s+and\s+restated\b",
            r"\bsupersedes?\s+the\s+previous\s+version\b",
        ),
    ),
    ClassificationRule(
        DocumentType.REGULATORY,
        (
            r"\bregulatory\s+(?:authority|requirement|guidance|framework)\b",
            r"\b(?:act|statute)\s+of\s+\d{4}\b",
            r"\bgovernment\s+gazette\b",
            r"\bregulation\s+\d+(?:\.\d+)*\b",
            r"\bissued\s+by\s+the\s+(?:ministry|regulator|authority)\b",
        ),
    ),
    ClassificationRule(
        DocumentType.CONTRACT,
        (
            r"\bthis\s+agreement\s+is\s+made\b",
            r"\bterms\s+and\s+conditions\b",
            r"\bparty\s+of\s+the\s+first\s+part\b",
            r"\bindemnif(?:y|ication)\b",
            r"\bgoverning\s+law\b",
            r"\btermination\s+of\s+this\s+agreement\b",
        ),
    ),
    ClassificationRule(
        DocumentType.EMPLOYEE_RECORD,
        (
            r"\bemployee\s+(?:id|number|record|profile)\b",
            r"\bdate\s+of\s+(?:joining|hire|employment)\b",
            r"\bpayroll\s+(?:record|statement)\b",
            r"\bperformance\s+appraisal\b",
            r"\bemployment\s+history\b",
        ),
    ),
    ClassificationRule(
        DocumentType.COMPLIANCE_REPORT,
        (
            r"\bcompliance\s+(?:report|assessment|review|audit)\b",
            r"\baudit\s+findings\b",
            r"\bcorrective\s+action\s+plan\b",
            r"\bnon[- ]compliance\s+(?:finding|report)\b",
            r"\bcompliance\s+status\b",
        ),
    ),
    ClassificationRule(
        DocumentType.ORIGINAL_POLICY,
        (
            r"\b(?:company|corporate|organizational)\s+policy\b",
            r"\bpolicy\s+statement\b",
            r"\beffective\s+date\s*:",
            r"\bpolicy\s+(?:owner|scope|purpose)\b",
            r"\bversion\s+\d+(?:\.\d+)*\b",
        ),
    ),
    ClassificationRule(
        DocumentType.SUPPORTING_EVIDENCE,
        (
            r"\bsupporting\s+evidence\b",
            r"\bproof\s+of\s+(?:payment|identity|delivery|completion)\b",
            r"\bcertificate\s+of\s+(?:completion|attendance|registration)\b",
            r"\breceipt\s+(?:number|no\.?)\b",
            r"\battachment\s+[a-z0-9]+\b",
        ),
    ),
)


def classify_document(text: str) -> ClassificationResult:
    """Classify document text using deterministic phrase matching.

    Returns UNKNOWN when no rule matches or when multiple document
    types have equal evidence scores.
    """
    if not text or not text.strip():
        return ClassificationResult(
            predicted_type=DocumentType.UNKNOWN,
            confidence=0.0,
            evidence_span="",
            method=ExtractionMethod.RULE_BASED,
        )

    matches: list[tuple[int, DocumentType, str]] = []

    for rule in RULES:
        rule_matches: list[tuple[int, str]] = []

        for pattern in rule.patterns:
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if match:
                rule_matches.append((match.start(), match.group(0)))

        if rule_matches:
            first_position, first_evidence = min(
                rule_matches,
                key=lambda item: item[0],
            )
            matches.append((len(rule_matches), rule.document_type, first_evidence))

    if not matches:
        return ClassificationResult(
            predicted_type=DocumentType.UNKNOWN,
            confidence=0.0,
            evidence_span="",
            method=ExtractionMethod.RULE_BASED,
        )

    matches.sort(key=lambda item: item[0], reverse=True)

    highest_score = matches[0][0]
    winners = [item for item in matches if item[0] == highest_score]

    if len(winners) != 1:
        return ClassificationResult(
            predicted_type=DocumentType.UNKNOWN,
            confidence=0.0,
            evidence_span="",
            method=ExtractionMethod.RULE_BASED,
        )

    score, document_type, evidence = winners[0]

    confidence = min(0.95, 0.75 + (score - 1) * 0.05)

    return ClassificationResult(
        predicted_type=document_type,
        confidence=confidence,
        evidence_span=evidence,
        method=ExtractionMethod.RULE_BASED,
    )


def get_authority_rank(document_type: DocumentType) -> int:
    """Return the configured authority rank for a document type."""
    return DOCUMENT_AUTHORITY_RANK[document_type]
