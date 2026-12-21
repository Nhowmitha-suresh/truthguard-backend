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
    """A document type and its distinctive weighted text patterns."""

    document_type: DocumentType
    patterns: tuple[tuple[str, int], ...]


RULES: tuple[ClassificationRule, ...] = (
    ClassificationRule(
        DocumentType.AMENDMENT,
        (
            (r"\bamendment\s+(?:no\.?\s*)?[A-Z0-9][A-Z0-9-]{0,20}\b", 3),
            (r"\bpolicy\s+amendment(?:\s+notice)?\b", 3),
            (r"\bhereby\s+amends?\b", 3),
            (r"\bamend(?:s|ed|ing)?\s+(?:clause|section|article|policy)\b", 3),
            (r"\bthis\s+amendment\s+(?:modifies|revises|supersedes|replaces)\b", 3),
            (r"\bdeed\s+of\s+amendment\b", 3),
            (r"\bmodified\s+and\s+restated\b", 3),
            (r"\breplacement\s+(?:wording|text|provision|clause)\b", 2),
            (
                r"\bsupersedes?\s+(?:the\s+previous\s+version|only\s+the\s+clauses|"
                r"clause|section|[\w-]+)",
                2,
            ),
            (r"\bdocument\s+(?:id|reference)\s*[:\-]\s*[A-Z]{2,10}-AMD-[A-Z0-9-]+\b", 3),
            (r"\bauthority(?:\s+class)?\s*[:\-]\s*AMENDMENT\b", 4),
            (r"\bboard\s+amendment\b", 3),
            (r"\baddendum\b", 2),
        ),
    ),
    ClassificationRule(
        DocumentType.REGULATORY,
        (
            (r"\bauthority(?:\s+class)?\s*[:\-]\s*REGULATORY\b", 5),
            (r"\bregulatory\s+(?:authority|requirement|guidance|framework|directive|order)\b", 3),
            (r"\bbinding\s+directive\b", 3),
            (r"\brecords\s+retention\s+schedule\b", 3),
            (r"\b(?:act|statute)\s+of\s+\d{4}\b", 2),
            (r"\bgovernment\s+gazette\b", 3),
            (r"\bregulation\s+\d+(?:\.\d+)*\b", 2),
            (
                r"\bissued\s+by\s+the\s+(?:ministry|regulator|authority|board|commission|directorate)\b",
                2,
            ),
            (r"\bstatutory\s+(?:order|mandate|bulletin)\b", 3),
            (
                r"\b(?:executive|ceo|binding|board)\s+(?:directive|override|mandate|resolution)\b",
                4,
            ),
            (r"\bsupreme\s+internal\s+authority\b", 4),
        ),
    ),
    ClassificationRule(
        DocumentType.CONTRACT,
        (
            (r"\bcustomer\s+contract\b", 3),
            (r"\bcontract\s+[A-Z]{1,6}-\d{4}-\d+\b", 3),
            (r"\bprocurement\s+terms\s+schedule\b|\bterms\s+and\s+conditions\s+binding\b", 3),
            (r"\bauthority(?:\s+class)?\s*[:\-]\s*CONTRACT\b", 4),
            (r"\bthis\s+agreement\s+is\s+made\b", 2),
            (r"\bmaster\s+services\s+agreement\b", 2),
            (r"\bterms\s+and\s+conditions\b", 2),
            (r"\bparty\s+of\s+the\s+first\s+part\b", 2),
            (r"\bindemnif(?:y|ication)\b", 2),
            (r"\bgoverning\s+law\b", 2),
            (r"\btermination\s+of\s+this\s+agreement\b", 2),
            (r"\bvendor\s+service\s+agreement\b", 2),
            (r"\bcustomer\s+will\s+reimburse\b", 2),
            (r"\bit\s+is\s+agreed\s+by\b", 2),
        ),
    ),
    ClassificationRule(
        DocumentType.EMPLOYEE_RECORD,
        (
            (r"\bemail\s+thread\b", 3),
            (r"\bauthority(?:\s+class)?\s*[:\-]\s*EMPLOYEE_RECORD\b", 5),
            (r"\bindividual\s+accommodation\s+plan\b", 4),
            (r"^\s*From\s*:.*\n\s*To\s*:", 3),
            (r"\brecords\s+a\s+request\s+and\s+a\s+manager'?s\s+view\b", 2),
            (r"\bemployee\s+(?:id|number|record|profile)\b", 2),
            (r"\bdate\s+of\s+(?:joining|hire|employment)\b", 2),
            (r"\bpayroll\s+(?:record|statement)\b", 2),
            (r"\bperformance\s+appraisal\b", 2),
            (r"\bemployment\s+history\b", 2),
        ),
    ),
    ClassificationRule(
        DocumentType.COMPLIANCE_REPORT,
        (
            (r"\baudit\s+(?:report|findings|review)\b", 3),
            (r"\bauthority(?:\s+class)?\s*[:\-]\s*COMPLIANCE_REPORT\b", 4),
            (r"\bcompliance\s+(?:report|assessment|review|audit|verification\s+memo)\b", 3),
            (r"\b(?:vendor\s+invoice\s+schedule|financial\s+statement)\b", 4),
            (
                r"\b(?:quarterly|executive)\s+briefing\b|\bsummary\s+observations\b|"
                r"\binternal\s+review\s+notes\b",
                3,
            ),
            (r"\bcorrective\s+action\s+plan\b", 2),
            (r"\bnon[- ]compliance\s+(?:finding|report)\b", 2),
            (r"\bcompliance\s+status\b", 2),
            (r"\boperational\s+(?:schedule|standard|guidelines)\b", 2),
        ),
    ),
    ClassificationRule(
        DocumentType.ORIGINAL_POLICY,
        (
            (r"\bmaster\s+policy\b", 3),
            (r"\bauthority(?:\s+class)?\s*[:\-]\s*ORIGINAL_POLICY\b", 4),
            (r"\b(?:company|corporate|organizational|enterprise|governance)\s+policy\b", 2),
            (
                r"\b(?:remote\s+work|travel\s+(?:and\s+)?expense|information\s+security|"
                r"security\s+and\s+confidentiality|data\s+retention|expense\s+reimbursement|"
                r"acceptable\s+use|code\s+of\s+conduct|procurement)\s+policy\b",
                2,
            ),
            (r"\bpolicy\s+statement\b", 2),
            (r"\bthis\s+policy\s+(?:applies\s+to|governs|establishes|sets\s+forth|defines)\b", 2),
            (r"\bdocument\s+(?:id|reference)\s*[:\-]\s*[A-Z]{2,10}-POL-[A-Z0-9-]+\b", 2),
            (r"\beffective(?:\s+date)?\s*:", 1),
            (r"\bpolicy\s+(?:owner|scope|purpose)\b", 2),
            (r"\bstandard\s+terms\b", 2),
            (r"\bpolicy\s+with\s+staggered\b|\bpolicy\s+schedule\b", 2),
            (r"\b(?:policy|hr|employee|operations?|operational|compliance)\s+handbook\b", 2),
            (
                r"\b(?:standard\s+operating\s+procedure|technical\s+specification|"
                r"operational\s+procedure)\b",
                2,
            ),
            (r"\bversion\s+\d+(?:\.\d+)*\b", 1),
            (r"^\s*\d+(?:\.\d+)*\.\s*Scope\b", 1),
        ),
    ),
    ClassificationRule(
        DocumentType.SUPPORTING_EVIDENCE,
        (
            (r"\bsupporting\s+evidence(?:\s+(?:invoice|approval\s+email|copy))?\b", 3),
            (r"\backnowledgement\s+copy\b|\bsigned\s+acknowledgement\b", 3),
            (r"\bexternal\s+vendor\s+attachment\b|\bsigned\s+approval\s+communication\b", 3),
            (r"\bfinance\s+faq\b|\bfrequently\s+asked\s+questions\b", 3),
            (r"\bauthority(?:\s+class)?\s*[:\-]\s*SUPPORTING_EVIDENCE\b", 5),
            (
                r"\bemail\s+circulation\b|"
                r"\binformational\.\s+it\s+is\s+not\s+a\s+board\s+resolution\b",
                4,
            ),
            (r"\bexplanatory\s+guidance\b", 2),
            (r"^\s*Q:\s+.+", 2),
            (
                r"\bdraft\s+(?:amendment|revision|proposal|policy|handbook)\b|"
                r"\bunapproved\s+draft\b|\(DRAFT\)",
                3,
            ),
            (
                r"\bstatus\s*[:\-]\s*(?:draft|unapproved|unratified|proposed)\b|"
                r"\bpending\s+(?:board\s+)?ratification\b|\bnot\s+yet\s+effective\b",
                4,
            ),
            (r"\bproof\s+of\s+(?:payment|identity|delivery|completion)\b", 2),
            (r"\bcertificate\s+of\s+(?:completion|attendance|registration)\b", 2),
            (r"\breceipt\s+(?:number|no\.?)\b", 2),
            (r"\battachment\s+[a-z0-9]+\b", 2),
            (r"\bevidence\s+exhibit\b", 3),
        ),
    ),
)


def classify_document(text: str) -> ClassificationResult:
    """Classify document text using weighted deterministic phrase matching.

    Returns UNKNOWN when no rule matches or when multiple document
    types tie on highest weighted score.
    """
    if not text or not text.strip():
        return ClassificationResult(
            predicted_type=DocumentType.UNKNOWN,
            confidence=0.0,
            evidence_span="",
            method=ExtractionMethod.RULE_BASED,
        )

    # Explicit UNKNOWN authority / uncontrolled OCR / unapproved portal captures must stay UNKNOWN
    # regardless of policy-sounding document titles.
    unknown_auth_match = re.search(
        r"\bauthority\s+class(?:\s+metadata(?:\s+in\s+repository)?)?\s*[:\-]\s*UNKNOWN\b",
        text,
        re.IGNORECASE,
    )
    if unknown_auth_match:
        return ClassificationResult(
            predicted_type=DocumentType.UNKNOWN,
            confidence=0.0,
            evidence_span=unknown_auth_match.group(0),
            method=ExtractionMethod.RULE_BASED,
        )

    # Strip negated amendment disclaimers and draft markers before evaluating AMENDMENT
    # patterns so emails ("not a formally approved policy amendment"), FAQs ("does not amend"),
    # contracts, and unapproved drafts are never misclassified as authoritative amendments.
    is_email = bool(
        re.search(
            r"\bEMAIL\s+THREAD\b|\bEMAIL\s+CIRCULATION\b|^\s*From\s*:.*\n\s*To\s*:|"
            r"\bAuthority(?:\s+class)?\s*:\s*(?:EMPLOYEE_RECORD|SUPPORTING_EVIDENCE)\b",
            text,
            re.IGNORECASE | re.MULTILINE,
        )
    )
    is_unapproved_draft = bool(
        re.search(
            r"\b(?:DRAFT\s+AMENDMENT|UNAPPROVED\s+DRAFT|\bSTATUS\s*[:\-]\s*(?:DRAFT|UNAPPROVED)|"
            r"\(DRAFT\)|unapproved\s+proposal|not\s+(?:yet\s+)?formally\s+approved)\b",
            text,
            re.IGNORECASE,
        )
    ) and not bool(re.search(r"\bApproved\s+\d{1,2}\s+[A-Za-z]+\s+\d{4}\b", text, re.IGNORECASE))
    is_explanatory_faq = bool(
        re.search(
            r"\b(?:FINANCE\s+FAQ|explanatory\s+guidance)\b.*\bdoes\s+not\s+amend\b",
            text,
            re.IGNORECASE | re.DOTALL,
        )
    )
    scrubbed_for_amendment = re.sub(
        r"[^\n.;]*(?:\b(?:does\s+not|not\s+(?:a\s+)?(?:formally\s+)?(?:approved\s+)?|"
        r"never|cannot|without)\s+(?:by\s+itself,?\s+)?amend\w*|unapproved\s+draft|"
        r"does\s+not\s+override)[^\n.;]*",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    # Remove cross-references to external amendments inside invoices, emails, and audit reports
    scrubbed_for_amendment = re.sub(
        r"\b(?:despite|confirming|under|between|per|see|referencing|against|following|"
        r"variance\s+detected\s+between)\s+[^.;\n]{0,60}\bamendment\s+(?:no\.?\s*)?[A-Z0-9-]+",
        " ",
        scrubbed_for_amendment,
        flags=re.IGNORECASE,
    )

    matches: list[tuple[int, int, DocumentType, str]] = []

    for rule in RULES:
        if rule.document_type == DocumentType.AMENDMENT and (
            is_email or is_unapproved_draft or is_explanatory_faq
        ):
            continue
        target_text = (
            scrubbed_for_amendment if rule.document_type == DocumentType.AMENDMENT else text
        )
        weighted_score = 0
        rule_matches: list[tuple[int, str]] = []

        for pattern, weight in rule.patterns:
            match = re.search(pattern, target_text, flags=re.IGNORECASE | re.MULTILINE)
            if match:
                weighted_score += weight
                rule_matches.append((match.start(), match.group(0)))

        if rule_matches:
            _first_pos, first_evidence = min(rule_matches, key=lambda item: item[0])
            matches.append((weighted_score, len(rule_matches), rule.document_type, first_evidence))

    if not matches:
        return ClassificationResult(
            predicted_type=DocumentType.UNKNOWN,
            confidence=0.0,
            evidence_span="",
            method=ExtractionMethod.RULE_BASED,
        )

    matches.sort(key=lambda item: (item[0], item[1]), reverse=True)

    highest_score = matches[0][0]
    winners = [item for item in matches if item[0] == highest_score]

    if len(winners) != 1:
        return ClassificationResult(
            predicted_type=DocumentType.UNKNOWN,
            confidence=0.0,
            evidence_span="",
            method=ExtractionMethod.RULE_BASED,
        )

    weighted_score, raw_hits, document_type, evidence = winners[0]
    confidence = min(
        0.96, 0.75 + max(0, raw_hits - 1) * 0.05 + (0.04 if weighted_score >= 3 else 0.0)
    )

    return ClassificationResult(
        predicted_type=document_type,
        confidence=round(confidence, 4),
        evidence_span=evidence,
        method=ExtractionMethod.RULE_BASED,
    )


def get_authority_rank(document_type: DocumentType) -> int:
    """Return the configured authority rank for a document type."""
    return DOCUMENT_AUTHORITY_RANK[document_type]
