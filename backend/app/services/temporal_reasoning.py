"""Deterministic amendment extraction, supersession validation, and temporal reasoning."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from datetime import date
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import (
    AmendmentRecord,
    Document,
    EvidenceRecord,
    ExtractedClaim,
)
from app.exceptions import NotFoundError
from app.repositories.amendments import (
    compute_amendment_sha256,
    count_amendments,
    get_amendment_by_id,
    list_amendments,
    list_amendments_for_target,
    save_amendments,
)
from app.repositories.claims import get_claim_by_id, list_claims
from app.repositories.documents import find_documents_by_reference, get_document_by_id
from app.repositories.evidence import get_evidence_by_document, get_evidence_by_id
from app.repositories.relationships import list_relationships
from app.schemas.amendments import (
    AmendmentExtractionResponse,
    AmendmentListResponse,
    AmendmentRecordSchema,
    DocumentAmendmentLineageResponse,
    DocumentAmendmentLineageStep,
    EffectiveClauseState,
    LineageStep,
    TemporalResolutionRequest,
    TemporalResolutionResult,
    TemporalValidityAssessment,
)
from app.schemas.enums import (
    AbstentionReasonCode,
    AmendmentFlag,
    AmendmentOperation,
    ClaimType,
    DocumentType,
    EvidenceCategory,
    ExtractionMethod,
    GraphEdgeType,
    RelationshipBasis,
)
from app.schemas.graph import DocumentRelationshipCreate
from app.services.authority import (
    order_abstention_reasons,
    resolve_document_type_and_rank,
    verify_evidence_provenance,
)
from app.services.nlp_pipeline import is_negated_amendment_statement
from app.services.normalization import (
    normalize_date_expression,
    normalize_money_expression,
    normalize_name,
    normalize_percentage_expression,
    normalize_quantity_expression,
)
from app.services.relationship_validation import validate_and_create_relationship

_EXPLICIT_EFFECTIVE_MARKER_RE = re.compile(
    r"\b(?:effective\s*(?:date|from|on|as\s+of|[:\-])|with\s+effect\s+from|"
    r"takes?\s+effect\s+(?:on|from)|in\s+force\s+(?:from|as\s+of))\b",
    re.IGNORECASE,
)

_EFFECTIVE_SEGMENT_RE = re.compile(
    r"(?:\beffective\s+(?:date\s*(?:is|:)?\s*|from\s+|on\s+|as\s+of\s+)?|\beffective\s*[:\-]\s*|"
    r"\bwith\s+effect\s+from\s+|\btakes?\s+effect\s+(?:on\s+|from\s+)|"
    r"\bin\s+force\s+(?:from\s+|as\s+of\s+))"
    r"([^.;\n:|]+?)(?=\s*(?:\b(?:until|through|expir(?:es?|ing|y)|for|to|replacing|replaces|"
    r"amending|amends)\b|[.;\n():|]|$))",
    re.IGNORECASE,
)

_EFFECTIVE_COMMA_FALLBACK_RE = re.compile(
    r"(?:\beffective\s+(?:from\s+|on\s+|as\s+of\s+|date\s*[:\-]?\s*)?|\beffective\s*[:\-]\s*|"
    r"\bwith\s+effect\s+from\s+|\btakes?\s+effect\s+(?:on\s+|from\s+))"
    r"((?:[A-Za-z]+\s+\d{1,2},?\s+\d{4})|(?:\d{1,2}\s+[A-Za-z]+,?\s+\d{4})|"
    r"(?:\d{4}[-/]\d{2}[-/]\d{2})|(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}))",
    re.IGNORECASE,
)

_EXPIRY_SEGMENT_RE = re.compile(
    r"(?:\bexpir(?:es?|ing)\s+(?:on\s+)?|\bexpiry\s+date\s*(?:is|:)?\s*|"
    r"\bvalid\s+(?:until|through)\s+|\buntil\s+|\bthrough\s+)"
    r"((?:[A-Za-z]+\s+\d{1,2},?\s+\d{4})|(?:\d{1,2}\s+[A-Za-z]+,?\s+\d{4})|(?:\d{4}[-/]\d{2}[-/]\d{2})|(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}))",
    re.IGNORECASE,
)

_CLAUSE_RE = re.compile(
    r"\b(?:clause|section|article|paragraph|rule|item)\s+"
    r"([A-Za-z]*\d+[A-Za-z0-9]*(?:\.[A-Za-z0-9]+)*)\b",
    re.IGNORECASE,
)

_AMENDMENT_CUE_RE = re.compile(
    r"\b(?:amends?|amendment|modif(?:y|ies|ied)|replaces?|replaced|supersedes?|superseded|"
    r"deletes?|deleted|repeals?|repealed|rescinds?|adds?\s+(?:clause|section|article)|"
    r"revokes?\s+and\s+replaces?)\b",
    re.IGNORECASE,
)

_SUPERSEDE_CUE_RE = re.compile(
    r"\b(?:supersedes?|superseded|replaces?\s+in\s+full|revokes?\s+and\s+replaces?|"
    r"entirely\s+replaces?)\b",
    re.IGNORECASE,
)
_FULL_DOC_SCOPE_RE = re.compile(
    r"\b(?:in\s+full|in\s+its\s+entirety|entire\s+(?:document|policy|agreement|contract)|"
    r"supersedes?\s+(?:the\s+)?[A-Za-z0-9][A-Za-z0-9 _\-().]{1,80})\b",
    re.IGNORECASE,
)
_DELETE_CUE_RE = re.compile(
    r"\b(?:deletes?|deleted|removes?|removed|repeals?|repealed|rescinds?|rescinded)\b",
    re.IGNORECASE,
)
_REPLACE_CUE_RE = re.compile(
    r"\b(?:replaces?|replaced\s+with|instead\s+of|changed?\s+from\s+.+?\s+to)\b",
    re.IGNORECASE,
)
_ADD_CUE_RE = re.compile(
    r"\b(?:adds?|added|inserts?|inserted|introduces?|introduced)\b",
    re.IGNORECASE,
)
_CLARIFY_CUE_RE = re.compile(
    r"\b(?:clarif(?:y|ies|ied)|interprets?|interpreted)\b",
    re.IGNORECASE,
)

_PAREN_FILENAME_RE = re.compile(r"\(([A-Za-z0-9_\-]+\.(?:txt|pdf|docx))\)", re.IGNORECASE)
_FILENAME_RE = re.compile(r"\b([A-Za-z0-9_\-]+\.(?:txt|pdf|docx))\b", re.IGNORECASE)
_PAREN_DOC_REF_RE = re.compile(
    r"\((?:(?:Ref(?:erence)?|Doc(?:ument)?|Policy|Contract)\s*:\s*)?"
    r"([A-Z]{2,10}-[A-Z0-9]{2,12}(?:-[A-Z0-9]{1,12})*)\)"
)
_ACTION_DOC_REF_RE = re.compile(
    r"(?i:\b(?:amendment\s+(?:no\.?\s*)?(?:[A-Za-z0-9]+\s+)?to|"
    r"hereby\s+(?:amends?|modifies?|replaces?|supersedes?)|"
    r"amends?|modifies?|replaces?|supersedes?|(?:of|to)\s+(?:the\s+)?(?:Policy|Contract|Regulation|"
    r"Document|Agreement|Manual))\s+(?:the\s+)?(?:previous\s+version\s+of\s+)?)"
    r"(?i:(?:(?:clause|section|article|paragraph|rule|item)\s+[A-Za-z0-9.]+\s+(?:of|in|from)\s+(?:the\s+)?)?)"
    r"(?i:(?:[A-Za-z][A-Za-z0-9 '&/\-]{1,60}?\s+)?)"
    r"([A-Z]{2,10}-[A-Z0-9]{2,12}(?:-[A-Z0-9]{1,12})*)\b"
)
_INLINE_DOC_CODE_AFTER_ACTION_RE = re.compile(
    r"\b([A-Z]{2,10}-[A-Z0-9]{2,12}(?:-[A-Z0-9]{1,12})*)\b"
)
_EXPLICIT_VERSION_REF_RE = re.compile(
    r"\bVersion\s+(\d+(?:\.\d+)*)\b",
    re.IGNORECASE,
)
_AMENDMENT_REF_TARGET_RE = re.compile(
    r"\b(?:amends?|modifies?|replaces?|supersedes?|(?:of|to|in|from))\s+(?:the\s+)?"
    r"((?:Amendment\s+(?:No\.?\s*)?[A-Za-z0-9]+|Addendum\s+[A-Za-z0-9]+))\b",
    re.IGNORECASE,
)
_TARGET_DOC_PHRASE_RE = re.compile(
    r"\b(?:amendment\s+(?:no\.?\s*\d+\s+|\d+\s+)?to|amends?|modifies?|replaces?|supersedes?|"
    r"deletes?\s+(?:clause|section|article)\s+[A-Za-z0-9.]+\s+(?:of|in|from)|"
    r"adds?\s+(?:clause|section|article)\s+[A-Za-z0-9.]+\s+to|"
    r"(?:clause|section|article)\s+[A-Za-z0-9.]+\s+of)\s+"
    r"(?:the\s+)?([A-Za-z0-9][A-Za-z0-9 _\-().]{2,80}?"
    r"(?:Policy|Agreement|Contract|Standard|Handbook|Regulation|Guidelines?|Manual|Code|Document|Addendum|Schedule|"
    r"[A-Za-z0-9_\-]+\.(?:txt|pdf|docx)))",
    re.IGNORECASE,
)

_ENTITY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("employees", re.compile(r"\b(?:employees?|staff|personnel|workers?)\b", re.IGNORECASE)),
    ("contractors", re.compile(r"\bcontractors?\b", re.IGNORECASE)),
    ("managers", re.compile(r"\bmanagers?\b", re.IGNORECASE)),
    ("vendor_invoices", re.compile(r"\bvendor\s+invoices?\b", re.IGNORECASE)),
    ("audit_records", re.compile(r"\baudit\s+records?\b", re.IGNORECASE)),
    ("contracting_parties", re.compile(r"\bcontracting\s+parties\b", re.IGNORECASE)),
    ("vendor", re.compile(r"\bvendor\b", re.IGNORECASE)),
    ("client", re.compile(r"\bclient\b", re.IGNORECASE)),
    ("company", re.compile(r"\bcompany\b", re.IGNORECASE)),
)

_ATTRIBUTE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("remote_work_days", re.compile(r"\bremote\s+work(?:\s+days?)?\b", re.IGNORECASE)),
    ("probation_period", re.compile(r"\bprobation(?:\s+period)?\b", re.IGNORECASE)),
    ("notice_period", re.compile(r"\b(?:termination\s+)?notice(?:\s+period)?\b", re.IGNORECASE)),
    (
        "per_diem",
        re.compile(
            r"\b(?:per\s+diem|daily\s+meal\s+(?:allowance|cap)|meal\s+(?:allowance|cap))\b",
            re.IGNORECASE,
        ),
    ),
    ("payment_period", re.compile(r"\bpayment\s+period\b", re.IGNORECASE)),
    ("security_training", re.compile(r"\bsecurity\s+training(?:\s+window)?\b", re.IGNORECASE)),
    (
        "data_retention",
        re.compile(r"\b(?:data\s+)?retention\s+(?:duration|period)\b", re.IGNORECASE),
    ),
    ("expense_limit", re.compile(r"\bexpense\s+(?:limit|cap|reimbursement)\b", re.IGNORECASE)),
    ("annual_leave", re.compile(r"\b(?:annual\s+leave|vacation\s+days?|pto)\b", re.IGNORECASE)),
    ("working_hours", re.compile(r"\bworking\s+hours\b", re.IGNORECASE)),
)

_SUPERSEDE_WITH_VALUE_RE = re.compile(
    r"\b(?:supersed(?:e|es|ed|ing)|replac(?:e|es|ed|ing)|substitut(?:e|es|ed|ing))\s+"
    r"([^.;\n]+?)\s+with\s+([^.;)\n]+)",
    re.IGNORECASE,
)
_REPLACES_VALUE_RE = re.compile(
    r"(?:\breplaces?\b|\binstead\s+of\b)\s+([^.;)\n]+)",
    re.IGNORECASE,
)
_FROM_TO_VALUE_RE = re.compile(
    r"\bfrom\s+([^.;\n]+?)\s+to\s+([^.;\n]+?)(?=\s*(?:\b(?:effective|until|through|expir)\b|[.;\n]|$))",
    re.IGNORECASE,
)
_PER_PERIOD_RE = re.compile(r"\bper\s+(day|week|month|year|annum)\b", re.IGNORECASE)
_CLAUSE_PREFIX_RE = re.compile(
    r"\b(?:clause|section|article)\s+[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*\s*",
    re.IGNORECASE,
)


_FINITE_AMENDMENT_ACTION_RE = re.compile(
    r"\b(?:amends?|amended|modif(?:y|ies|ied)|replaces?|replaced|replacing|"
    r"supersedes?|superseded|superseding|deletes?|deleted|repeals?|repealed|"
    r"rescinds?|rescinded|revokes?|adds?\s+(?:clause|section|article)|added|"
    r"clarif(?:y|ies|ied)|updates?|updated|changes?|changed)\b",
    re.IGNORECASE,
)
_ENACTING_AMENDMENT_CLAUSE_RE = re.compile(
    r"\b(?:hereby\s+(?:amends?|modif(?:y|ies|ied)|replaces?|supersedes?|deletes?|clarifies?)|"
    r"(?:clause|section|article)\s+[A-Za-z0-9.]+\s+(?:of\s+.+?)?(?:is|are)\s+"
    r"(?:hereby\s+)?(?:amended|modified|replaced|superseded|deleted))\b",
    re.IGNORECASE,
)


def _is_non_enacting_heading_or_reference(doc: Document, text: str) -> bool:
    """Filter document/section title banners and non-enacting descriptive mentions."""
    cleaned = " ".join((text or "").strip().split())
    if not cleaned:
        return True
    if is_negated_amendment_statement(cleaned):
        return True

    if doc.document_type in {
        DocumentType.SUPPORTING_EVIDENCE.value,
        DocumentType.COMPLIANCE_REPORT.value,
    }:
        return not bool(_ENACTING_AMENDMENT_CLAUSE_RE.search(cleaned))

    if re.match(
        r"^(?:clause|section|article|paragraph|rule|item)\s+[A-Za-z0-9.]+\s*[·—\-:]\s*amendment\s+provision\s*$",
        cleaned,
        re.IGNORECASE,
    ):
        return True

    if re.match(
        r"^(?:replaced|previous|prior|superseded)\s+(?:provision|clause|wording|text)\s*:",
        cleaned,
        re.IGNORECASE,
    ):
        return True

    if re.match(
        r"^(?:Document\s+(?:ID|Reference)|Issued|Effective(?:\s+Date)?|Authority|Version)\s*:",
        cleaned,
        re.IGNORECASE,
    ):
        return True

    if not _FINITE_AMENDMENT_ACTION_RE.search(cleaned):
        if (
            cleaned.endswith(")") and re.search(r"\(\s*amendment\s*\)$", cleaned, re.IGNORECASE)
        ) or (
            len(cleaned) <= 140
            and not cleaned.endswith(".")
            and not re.search(r"\b(?:is|are|was|were|shall|must|may)\b", cleaned, re.IGNORECASE)
        ):
            return True

    return False


def _normalize_attr(value: str | None) -> str:
    if not value:
        return ""
    cleaned = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    return cleaned


def _normalize_clause(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip()
    m = _CLAUSE_RE.search(cleaned)
    if m:
        return m.group(1)
    return cleaned


def _attributes_compatible(left_attr: str | None, right_attr: str | None) -> bool:
    l_norm = _normalize_attr(left_attr)
    r_norm = _normalize_attr(right_attr)
    if not l_norm or not r_norm:
        return False
    if l_norm == r_norm:
        return True
    l_tokens = set(l_norm.split("_"))
    r_tokens = set(r_norm.split("_"))
    return l_tokens.issubset(r_tokens) or r_tokens.issubset(l_tokens)


def _strip_clause_prefix(value: str) -> str:
    return re.sub(
        r"^(?:clause|section|article|paragraph|rule|item)\s+[A-Za-z0-9.]+\s*[:\-]?\s*",
        "",
        value or "",
        flags=re.IGNORECASE,
    ).strip()


def _entities_compatible(left_entity: str | None, right_entity: str | None) -> bool:
    l_norm = normalize_name(_strip_clause_prefix(left_entity or ""))
    r_norm = normalize_name(_strip_clause_prefix(right_entity or ""))
    if not l_norm or not r_norm:
        return False
    if l_norm == r_norm:
        return True
    aliases = {
        "staff": "employees",
        "employee": "employees",
        "personnel": "employees",
        "worker": "employees",
        "workers": "employees",
        "contractor": "contractors",
        "manager": "managers",
    }
    l_canon = aliases.get(l_norm, l_norm)
    r_canon = aliases.get(r_norm, r_norm)
    if l_canon == r_canon:
        return True
    # Allow clean token containment when one side adds qualifiers or attribute hints
    l_tokens = set(l_canon.split())
    r_tokens = set(r_canon.split())
    return r_tokens.issubset(l_tokens) or l_tokens.issubset(r_tokens)


_FLAG_TO_ABSTENTION: dict[AmendmentFlag, AbstentionReasonCode] = {
    AmendmentFlag.SCOPE_VAGUE: AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS,
    AmendmentFlag.TARGET_UNRESOLVED: AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS,
    AmendmentFlag.DATE_MISSING: AbstentionReasonCode.DATE_UNRESOLVED,
    AmendmentFlag.AUTHORITY_UNLINKED: AbstentionReasonCode.AUTHORITY_UNKNOWN,
    AmendmentFlag.CONFLICTING_SAME_DATE: AbstentionReasonCode.CRITICAL_CONFLICT_UNRESOLVED,
}


def _flags_to_abstention_reasons(flags: Sequence[AmendmentFlag]) -> list[AbstentionReasonCode]:
    mapped: list[AbstentionReasonCode] = []
    for flag in flags:
        code = _FLAG_TO_ABSTENTION.get(flag)
        if code is not None:
            mapped.append(code)
    return mapped


def _load_all_amendments(
    db: Session, *, target_document_id: str | None = None
) -> list[AmendmentRecord]:
    """Load all persisted amendments via paginated repository batches without silent truncation."""
    results: list[AmendmentRecord] = []
    offset = 0
    batch_size = 200
    while True:
        batch = list_amendments(
            db,
            offset=offset,
            limit=batch_size,
            target_document_id=target_document_id,
        )
        results.extend(batch)
        if len(batch) < batch_size:
            break
        offset += batch_size
    return results


def _amendment_doc_association(
    db: Session,
    amendment: AmendmentRecord,
    target_doc: Document,
) -> tuple[bool, bool]:
    """Return (matches_doc, matched_via_unresolved_ref).

    A text match on TARGET_UNRESOLVED (target_document_id is None) associates the
    record as an unresolved candidate only and never promotes it to authoritative.
    """
    if amendment.target_document_id == target_doc.document_id:
        return True, False
    if amendment.target_document_id is not None:
        return False, False
    ref = (amendment.target_document_ref or "").strip()
    if not ref:
        return False, False
    candidates = find_documents_by_reference(
        db,
        ref,
        exclude_document_id=amendment.amendment_document_id,
        temporary_session_id=target_doc.temporary_session_id,
    )
    if any(cand.document_id == target_doc.document_id for cand in candidates):
        return True, True
    return False, False


def _load_candidate_amendments_for_document(
    db: Session,
    target_doc: Document,
) -> list[tuple[AmendmentRecord, bool]]:
    """Load all amendments targeting target_doc or textually referencing it while unresolved."""
    matches: list[tuple[AmendmentRecord, bool]] = []
    for am in _load_all_amendments(db):
        matched, via_unresolved_ref = _amendment_doc_association(db, am, target_doc)
        if matched:
            matches.append((am, via_unresolved_ref))
    return matches


def _extract_amendment_flags(
    amendment: AmendmentRecord,
    *,
    via_unresolved_ref: bool = False,
) -> list[AmendmentFlag]:
    flag_values: list[AmendmentFlag] = []
    for raw_fl in amendment.flags or []:
        try:
            fl = AmendmentFlag(raw_fl)
        except ValueError:
            continue
        if fl not in flag_values:
            flag_values.append(fl)
    if amendment.effective_date is None and AmendmentFlag.DATE_MISSING not in flag_values:
        flag_values.append(AmendmentFlag.DATE_MISSING)
    if (
        amendment.target_document_id is None or via_unresolved_ref
    ) and AmendmentFlag.TARGET_UNRESOLVED not in flag_values:
        flag_values.append(AmendmentFlag.TARGET_UNRESOLVED)
    return flag_values


def _load_all_document_evidence(db: Session, document_id: str) -> list[EvidenceRecord]:
    doc = get_document_by_id(db, document_id)
    include_temp = bool(doc and doc.temporary_session_id)
    results: list[EvidenceRecord] = []
    offset = 0
    batch_size = 200
    while True:
        batch = get_evidence_by_document(
            db, document_id, offset=offset, limit=batch_size, include_temporary=include_temp
        )
        results.extend(batch)
        if len(batch) < batch_size:
            break
        offset += batch_size
    return results


def _iter_all_claims(
    db: Session,
    *,
    document_id: str | None = None,
    batch_size: int = 200,
) -> Iterator[ExtractedClaim]:
    """Yield claims deterministically across all pages without silent truncation."""
    offset = 0
    while True:
        batch = list_claims(
            db,
            offset=offset,
            limit=batch_size,
            document_id=document_id,
        )
        if not batch:
            break
        yield from batch
        if len(batch) < batch_size:
            break
        offset += len(batch)


def _load_all_document_claims(db: Session, document_id: str) -> list[ExtractedClaim]:
    return list(_iter_all_claims(db, document_id=document_id))


def _is_explicit_effective_claim(claim: ExtractedClaim) -> bool:
    """Return True strictly for explicit effective-date assertions, never DEADLINE claims."""
    if claim.claim_type == ClaimType.DEADLINE.value:
        return False
    if bool((claim.claim_metadata or {}).get("is_effective_date")):
        return True
    pred = _normalize_attr(claim.predicate)
    if pred in {"effective_date", "takes_effect_on", "effective_from", "in_force_from"}:
        return True
    return bool(_EXPLICIT_EFFECTIVE_MARKER_RE.search(claim.claim_text))


def _parse_single_date(raw_fragment: str) -> tuple[date | None, bool]:
    parsed = normalize_date_expression(raw_fragment.strip())
    if parsed is None:
        return None, False
    if parsed.ambiguous or parsed.normalized_date is None:
        return None, True
    return parsed.normalized_date, False


def extract_explicit_effective_and_expiry_dates(
    text: str,
    *,
    fallback_effective_date: date | None = None,
) -> tuple[date | None, date | None, list[AmendmentFlag]]:
    """Extract explicit effective/expiry dates, excluding generic deadlines as effective dates."""
    flags: list[AmendmentFlag] = []
    eff_dates: set[date] = set()
    ambiguous_eff = False

    for pattern in (_EFFECTIVE_COMMA_FALLBACK_RE, _EFFECTIVE_SEGMENT_RE):
        for match in pattern.finditer(text):
            dt, is_ambig = _parse_single_date(match.group(1))
            if is_ambig:
                ambiguous_eff = True
            elif dt is not None:
                eff_dates.add(dt)

    exp_dates: set[date] = set()
    ambiguous_exp = False
    for match in _EXPIRY_SEGMENT_RE.finditer(text):
        dt, is_ambig = _parse_single_date(match.group(1))
        if is_ambig:
            ambiguous_exp = True
        elif dt is not None:
            exp_dates.add(dt)

    resolved_eff: date | None = None
    if ambiguous_eff or len(eff_dates) > 1:
        flags.append(AmendmentFlag.DATE_MISSING)
    elif len(eff_dates) == 1:
        resolved_eff = next(iter(eff_dates))
    elif fallback_effective_date is not None:
        resolved_eff = fallback_effective_date
    else:
        flags.append(AmendmentFlag.DATE_MISSING)

    resolved_exp: date | None = None
    if not ambiguous_exp and len(exp_dates) == 1:
        candidate_exp = next(iter(exp_dates))
        if resolved_eff is None or candidate_exp >= resolved_eff:
            resolved_exp = candidate_exp
        else:
            # Invalid ordering invalidates temporal certainty
            resolved_eff = None
            if AmendmentFlag.DATE_MISSING not in flags:
                flags.append(AmendmentFlag.DATE_MISSING)

    return resolved_eff, resolved_exp, flags


def resolve_document_effective_date(
    db: Session,
    document: Document,
) -> tuple[date | None, list[AbstentionReasonCode]]:
    """Resolve an explicit document effective date from validated metadata/provenance only.

    Generic ClaimType.DEADLINE claims are never treated as document effective dates.
    """
    if bool(document.injection_flagged):
        return None, [AbstentionReasonCode.INJECTION_SUSPECTED]

    explicit_candidates: set[date] = set()
    if document.effective_date is not None:
        explicit_candidates.add(document.effective_date)

    version_dates = {
        ver.effective_date for ver in (document.versions or []) if ver.effective_date is not None
    }
    if not explicit_candidates and version_dates:
        if len(version_dates) > 1:
            return None, [AbstentionReasonCode.DATE_UNRESOLVED]
        explicit_candidates.update(version_dates)

    reasons: list[AbstentionReasonCode] = []
    evidences = _load_all_document_evidence(db, document.document_id)
    for ev in evidences:
        is_eff_cat = ev.evidence_category == EvidenceCategory.EFFECTIVE_DATE.value
        has_eff_phrase = bool(_EXPLICIT_EFFECTIVE_MARKER_RE.search(ev.evidence_text))
        if not (is_eff_cat or has_eff_phrase):
            continue

        prov_ok, prov_reasons = verify_evidence_provenance(
            db,
            document_id=document.document_id,
            evidence=ev,
            document=document,
        )
        if not prov_ok:
            reasons.extend(prov_reasons)
            continue

        eff_dt, _, flags = extract_explicit_effective_and_expiry_dates(ev.evidence_text)
        # Do not treat standalone Execution Date / Publication Date / Expiry lines as effective_date
        is_non_effective_date_line = bool(
            re.match(
                r"^\s*(?:Execution|Publication|Expir(?:ation|y))\s+Date\s*:",
                ev.evidence_text.strip(),
                re.IGNORECASE,
            )
        )
        if (
            is_eff_cat
            and eff_dt is None
            and AmendmentFlag.DATE_MISSING not in flags
            and not is_non_effective_date_line
        ):
            dt, ambig = _parse_single_date(ev.evidence_text)
            if ambig:
                reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
            elif dt is not None:
                eff_dt = dt

        is_symbolic_eff_ref = bool(
            re.search(
                r"\b(?:its|that|this\s+amendment'?s|such)\s+effective\s+date\b",
                ev.evidence_text,
                re.IGNORECASE,
            )
        )
        if AmendmentFlag.DATE_MISSING in flags and has_eff_phrase:
            if not (is_symbolic_eff_ref and len(explicit_candidates) == 1):
                reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
        elif eff_dt is not None:
            explicit_candidates.add(eff_dt)

    claims = _load_all_document_claims(db, document.document_id)
    for claim in claims:
        if not _is_explicit_effective_claim(claim):
            continue
        prov_ok, prov_reasons = verify_evidence_provenance(
            db,
            document_id=document.document_id,
            evidence_id=claim.evidence_id,
            version_id=claim.document_version_id,
            document=document,
        )
        if not prov_ok:
            reasons.extend(prov_reasons)
            continue
        if claim.normalized_date is not None:
            explicit_candidates.add(claim.normalized_date)
        else:
            dt, ambig = _parse_single_date(claim.object_value or claim.claim_text)
            if ambig:
                reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
            elif dt is not None:
                explicit_candidates.add(dt)

    if len(explicit_candidates) == 1:
        ordered, _ = order_abstention_reasons(reasons)
        # Injection-flagged effective assertions prevent acceptance when metadata is missing.
        if AbstentionReasonCode.INJECTION_SUSPECTED in ordered and document.effective_date is None:
            return None, ordered
        return next(iter(explicit_candidates)), []

    if len(explicit_candidates) > 1 or not explicit_candidates:
        reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)

    ordered, _ = order_abstention_reasons(reasons)
    return None, ordered


def _detect_operation(text: str) -> AmendmentOperation:
    if _SUPERSEDE_CUE_RE.search(text):
        return AmendmentOperation.SUPERSEDE
    if _DELETE_CUE_RE.search(text):
        return AmendmentOperation.DELETE
    if _REPLACE_CUE_RE.search(text):
        return AmendmentOperation.REPLACE
    if _ADD_CUE_RE.search(text):
        return AmendmentOperation.ADD
    if _CLARIFY_CUE_RE.search(text):
        return AmendmentOperation.CLARIFY
    return AmendmentOperation.MODIFY


def _extract_target_candidates(text: str, *, source_doc_ref: str | None = None) -> list[str]:
    """Return ordered, deduplicated target document reference candidates from amendment text."""
    candidates: list[str] = []

    def _add(val: str | None) -> None:
        if not val:
            return
        cleaned = val.strip(" .,:;()")
        cleaned = re.sub(r"^(?:the|a|an)\s+", "", cleaned, flags=re.IGNORECASE).strip()
        if not cleaned or len(cleaned) < 2:
            return
        if source_doc_ref and cleaned.lower() == source_doc_ref.strip().lower():
            return
        if cleaned not in candidates:
            candidates.append(cleaned)

    for pat in (_PAREN_FILENAME_RE, _FILENAME_RE, _PAREN_DOC_REF_RE, _ACTION_DOC_REF_RE):
        match = pat.search(text)
        if match:
            _add(match.group(1))

    # Match explicit policy/document ID codes (e.g. HR-POL-017) when amendment cues exist.
    if _AMENDMENT_CUE_RE.search(text) or _CLAUSE_RE.search(text):
        for code_match in _INLINE_DOC_CODE_AFTER_ACTION_RE.finditer(text):
            _add(code_match.group(1))

    amend_ref = _AMENDMENT_REF_TARGET_RE.search(text)
    if amend_ref:
        _add(amend_ref.group(1))

    phrase = _TARGET_DOC_PHRASE_RE.search(text)
    if phrase:
        _add(phrase.group(1))

    return candidates


def _extract_target_reference(text: str) -> str:
    candidates = _extract_target_candidates(text)
    return candidates[0] if candidates else ""


def _resolve_target_document(
    db: Session,
    *,
    source_doc: Document,
    text: str,
) -> tuple[str | None, str]:
    """Resolve an amendment target document without linking genuinely ambiguous references."""
    source_meta = source_doc.document_metadata or {}
    source_ref = str(source_meta.get("document_ref") or source_meta.get("reference_id") or "")
    candidates = _extract_target_candidates(text, source_doc_ref=source_ref or None)
    if not candidates:
        return None, ""

    ver_match = _EXPLICIT_VERSION_REF_RE.search(text)
    req_version = ver_match.group(1) if ver_match else None

    for cand in candidates:
        matches = find_documents_by_reference(
            db,
            cand,
            exclude_document_id=source_doc.document_id,
            temporary_session_id=source_doc.temporary_session_id,
        )
        if len(matches) == 1:
            return matches[0].document_id, cand
        if len(matches) > 1 and req_version:
            req_major = req_version.split(".")[0]
            ver_filtered = [
                m
                for m in matches
                if str((m.document_metadata or {}).get("header_version") or "") == req_version
                or any(
                    v.version_label.lower().lstrip("v") in {req_version.lower(), req_major}
                    for v in (m.versions or [])
                )
                or bool(
                    re.search(
                        rf"(?:^|[_\-\s])v{re.escape(req_major)}(?:\b|[_\-.])",
                        m.filename,
                        re.IGNORECASE,
                    )
                )
            ]
            if len(ver_filtered) == 1:
                return ver_filtered[0].document_id, cand
        if len(matches) > 1:
            # Genuinely ambiguous reference without unambiguous identifier/version match.
            return None, cand

    return None, candidates[0]


def _extract_value_and_unit(fragment: str) -> tuple[str | None, str | None]:
    money = normalize_money_expression(fragment)
    if money is not None:
        per = _PER_PERIOD_RE.search(fragment)
        unit = f"{money.currency}_per_{per.group(1).lower()}" if per else money.currency
        return money.amount, unit

    pct = normalize_percentage_expression(fragment)
    if pct is not None:
        return pct.value, pct.unit

    # Strip clause identifiers (e.g., "Clause 4.2") before scanning quantities.
    cleaned_fragment = _CLAUSE_PREFIX_RE.sub("", fragment)
    qty = normalize_quantity_expression(cleaned_fragment)
    if qty is not None:
        per = _PER_PERIOD_RE.search(cleaned_fragment)
        unit = f"{qty.unit}_per_{per.group(1).lower()}" if per else qty.unit
        return qty.value, unit

    return None, None


def _extract_amendment_fields(
    db: Session,
    *,
    source_doc: Document,
    evidence: EvidenceRecord,
    doc_effective_date: date | None,
) -> tuple[AmendmentRecord, list[AmendmentFlag]]:
    text = evidence.evidence_text.strip()
    operation = _detect_operation(text)
    clause_match = _CLAUSE_RE.search(text)
    target_clause = clause_match.group(1) if clause_match else None

    flags: list[AmendmentFlag] = []

    if target_clause is not None:
        scope = "clause"
    elif operation == AmendmentOperation.SUPERSEDE and _FULL_DOC_SCOPE_RE.search(text):
        scope = "full_document"
    elif source_doc.document_type == DocumentType.AMENDMENT.value and re.search(
        r"\bhereby\s+(?:amends?|supersedes?|replaces?|modif(?:y|ies))\s+", text, re.IGNORECASE
    ):
        scope = "full_document"
    else:
        scope = "ambiguous"
        flags.append(AmendmentFlag.SCOPE_VAGUE)

    target_doc_id, target_ref = _resolve_target_document(
        db,
        source_doc=source_doc,
        text=text,
    )
    if target_doc_id is None:
        flags.append(AmendmentFlag.TARGET_UNRESOLVED)

    eff_date, exp_date, date_flags = extract_explicit_effective_and_expiry_dates(
        text,
        fallback_effective_date=doc_effective_date,
    )
    for f in date_flags:
        if f not in flags:
            flags.append(f)

    source_type, source_rank = resolve_document_type_and_rank(source_doc)
    if source_type == DocumentType.UNKNOWN or source_rank <= 0:
        flags.append(AmendmentFlag.AUTHORITY_UNLINKED)

    # Extract entity & attribute from text and validate against target claims if available
    entity: str | None = None
    for ent_name, pat in _ENTITY_PATTERNS:
        if pat.search(text):
            entity = ent_name
            break

    attribute: str | None = None
    for attr_name, pat in _ATTRIBUTE_PATTERNS:
        if pat.search(text):
            attribute = attr_name
            break

    if target_doc_id is not None and (entity is None or attribute is None):
        for target_claim in _load_all_document_claims(db, target_doc_id):
            if (
                target_claim.claim_type == ClaimType.DEADLINE.value
                or (target_claim.subject or "").strip().lower() == "document"
            ):
                continue
            clause_meta = _normalize_clause(
                str((target_claim.claim_metadata or {}).get("clause_id", ""))
            )
            if target_clause and clause_meta == target_clause:
                if entity is None:
                    cleaned_ent = _strip_clause_prefix(target_claim.subject)
                    for ent_name, pat in _ENTITY_PATTERNS:
                        if pat.search(cleaned_ent):
                            entity = ent_name
                            break
                    if entity is None:
                        entity = cleaned_ent or target_claim.subject
                if attribute is None:
                    attribute = _normalize_attr(target_claim.predicate)
                break

    original_value: str | None = None
    new_value: str | None = None
    unit: str | None = None

    if operation != AmendmentOperation.DELETE:
        from_to = _FROM_TO_VALUE_RE.search(text)
        if from_to:
            orig_val, orig_unit = _extract_value_and_unit(from_to.group(1))
            n_val, n_unit = _extract_value_and_unit(from_to.group(2))
            original_value = orig_val
            new_value = n_val
            unit = n_unit or orig_unit
        else:
            sup_with = _SUPERSEDE_WITH_VALUE_RE.search(text)
            if sup_with:
                orig_val, orig_unit = _extract_value_and_unit(sup_with.group(1))
                n_val, n_unit = _extract_value_and_unit(sup_with.group(2))
                original_value = orig_val
                new_value = n_val
                unit = n_unit or orig_unit
            else:
                rep_match = _REPLACES_VALUE_RE.search(text)
                if rep_match:
                    orig_val, orig_unit = _extract_value_and_unit(rep_match.group(1))
                    original_value = orig_val
                    unit = orig_unit
                    prefix_text = text[: rep_match.start()]
                    n_val, n_unit = _extract_value_and_unit(prefix_text)
                    new_value = n_val
                    unit = n_unit or unit
                else:
                    # Strip effective/expiry date clauses before scanning value
                    cleaned = _EFFECTIVE_SEGMENT_RE.sub("", text)
                    cleaned = _EXPIRY_SEGMENT_RE.sub("", cleaned)
                    n_val, n_unit = _extract_value_and_unit(cleaned)
                    new_value = n_val
                    unit = n_unit

    sha = compute_amendment_sha256(
        evidence_id=evidence.evidence_id,
        target_document_ref=target_ref,
        target_clause=target_clause,
        operation=operation.value,
        new_value=new_value,
    )
    record = AmendmentRecord(
        amendment_id=str(uuid4()),
        amendment_document_id=source_doc.document_id,
        amendment_version_id=evidence.version_id,
        evidence_id=evidence.evidence_id,
        target_document_id=target_doc_id,
        target_document_ref=target_ref,
        target_clause=target_clause,
        entity=entity,
        attribute=attribute,
        operation=operation.value,
        scope=scope,
        original_value=original_value,
        new_value=new_value,
        unit=unit,
        effective_date=eff_date,
        expiry_date=exp_date,
        source_reference=text[:500],
        page_number=evidence.page_number or 1,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        confidence=0.9 if not flags else 0.6,
        flags=[f.value for f in flags],
        amendment_sha256=sha,
    )
    return record, flags


def _validate_llm_candidate_against_evidence(
    db: Session,
    *,
    source_doc: Document,
    candidate: Mapping[str, Any],
    ev_by_id: Mapping[str, EvidenceRecord],
    doc_effective_date: date | None,
) -> tuple[AmendmentRecord | None, list[AmendmentFlag], bool]:
    """Validate an untrusted LLM amendment proposal deterministically against evidence."""
    ev_id = str(candidate.get("evidence_id") or "")
    ev = ev_by_id.get(ev_id)
    if ev is None:
        return None, [], False

    prov_ok, prov_reasons = verify_evidence_provenance(
        db,
        document_id=source_doc.document_id,
        evidence=ev,
        document=source_doc,
    )
    if not prov_ok:
        is_injection = AbstentionReasonCode.INJECTION_SUSPECTED in prov_reasons
        return None, [], is_injection

    # Re-parse deterministically from verified evidence; never trust raw LLM target or dates.
    record, flags = _extract_amendment_fields(
        db,
        source_doc=source_doc,
        evidence=ev,
        doc_effective_date=doc_effective_date,
    )

    # Verify optional LLM entity/attribute/new_value only if grounded in evidence_text
    text_lower = ev.evidence_text.lower()
    cand_entity = candidate.get("entity")
    if isinstance(cand_entity, str) and cand_entity.strip() and not record.entity:
        if cand_entity.strip().lower() in text_lower:
            record.entity = normalize_name(cand_entity)

    cand_attr = candidate.get("attribute")
    if isinstance(cand_attr, str) and cand_attr.strip() and not record.attribute:
        tokens = [t for t in _normalize_attr(cand_attr).split("_") if t]
        if tokens and any(t in text_lower for t in tokens):
            record.attribute = _normalize_attr(cand_attr)

    cand_new_val = candidate.get("new_value")
    if cand_new_val is not None and record.new_value is None:
        cand_str = str(cand_new_val).strip()
        if cand_str and cand_str.lower() in text_lower:
            record.new_value = cand_str

    record.extraction_method = ExtractionMethod.LLM_QWEN3.value
    record.amendment_sha256 = compute_amendment_sha256(
        evidence_id=ev.evidence_id,
        target_document_ref=record.target_document_ref,
        target_clause=record.target_clause,
        operation=record.operation,
        new_value=record.new_value,
    )
    return record, flags, False


def _to_amendment_schema(
    record: AmendmentRecord,
    *,
    filename: str,
    extra_flags: Sequence[AmendmentFlag] = (),
) -> AmendmentRecordSchema:
    flag_values: list[AmendmentFlag] = []
    for raw in record.flags or []:
        try:
            flag = AmendmentFlag(raw)
        except ValueError:
            continue
        if flag not in flag_values:
            flag_values.append(flag)
    for flag in extra_flags:
        if flag not in flag_values:
            flag_values.append(flag)

    return AmendmentRecordSchema(
        amendment_id=record.amendment_id,
        amendment_document_id=record.amendment_document_id,
        amendment_filename=filename,
        target_document_id=record.target_document_id,
        target_document_ref=record.target_document_ref,
        target_clause=record.target_clause,
        entity=record.entity,
        attribute=record.attribute,
        original_value=record.original_value,
        new_value=record.new_value,
        unit=record.unit,
        operation=AmendmentOperation(record.operation),
        scope=record.scope,
        effective_date=record.effective_date,
        expiry_date=record.expiry_date,
        source_reference=record.source_reference,
        page_number=record.page_number,
        extraction_method=ExtractionMethod(record.extraction_method),
        confidence=record.confidence,
        flags=flag_values,
    )


def extract_amendments_from_document(
    db: Session,
    document_id: str,
    *,
    llm_candidates: Sequence[Mapping[str, Any]] | None = None,
    create_relationships: bool = True,
    allow_temporary: bool = False,
) -> AmendmentExtractionResponse:
    """Extract, validate, and persist amendments from a document without mutating sources."""
    doc = get_document_by_id(db, document_id)
    if doc is None or (doc.temporary_session_id is not None and not allow_temporary):
        raise NotFoundError(f"Document {document_id!r} not found")

    doc_effective_date, date_reasons = resolve_document_effective_date(db, doc)
    evidences = _load_all_document_evidence(db, document_id)
    ev_by_id = {ev.evidence_id: ev for ev in evidences}

    candidates_to_save: list[AmendmentRecord] = []
    all_flags: list[AmendmentFlag] = []
    abstention_reasons: list[AbstentionReasonCode] = list(date_reasons)
    injection_rejected = 0

    if llm_candidates is not None:
        for cand in llm_candidates:
            rec, flags, was_injected = _validate_llm_candidate_against_evidence(
                db,
                source_doc=doc,
                candidate=cand,
                ev_by_id=ev_by_id,
                doc_effective_date=doc_effective_date,
            )
            if was_injected:
                injection_rejected += 1
                abstention_reasons.append(AbstentionReasonCode.INJECTION_SUSPECTED)
                continue
            if rec is None:
                continue
            candidates_to_save.append(rec)
            for flag in flags:
                if flag not in all_flags:
                    all_flags.append(flag)
    else:
        # Prefer EvidenceCategory.AMENDMENT spans first and deduplicate overlapping spans
        # generated for the same sentence under multiple evidence categories.
        ordered_evidences = sorted(
            evidences,
            key=lambda item: (
                item.evidence_category != EvidenceCategory.AMENDMENT.value,
                item.page_number or 0,
                item.start_offset or 0,
                item.evidence_id,
            ),
        )
        seen_signatures: set[tuple[str, str, str | None, str | None]] = set()
        for ev in ordered_evidences:
            if _is_non_enacting_heading_or_reference(doc, ev.evidence_text):
                continue
            is_amendment_ev = ev.evidence_category == EvidenceCategory.AMENDMENT.value
            has_cue = bool(_AMENDMENT_CUE_RE.search(ev.evidence_text))
            if not (is_amendment_ev or has_cue):
                continue

            prov_ok, prov_reasons = verify_evidence_provenance(
                db,
                document_id=document_id,
                evidence=ev,
                document=doc,
            )
            if not prov_ok:
                if AbstentionReasonCode.INJECTION_SUSPECTED in prov_reasons:
                    injection_rejected += 1
                abstention_reasons.extend(prov_reasons)
                continue

            rec, flags = _extract_amendment_fields(
                db,
                source_doc=doc,
                evidence=ev,
                doc_effective_date=doc_effective_date,
            )
            sig = (
                " ".join(rec.source_reference.strip().lower().split()),
                rec.operation,
                rec.target_clause,
                rec.new_value,
            )
            if sig in seen_signatures:
                continue
            seen_signatures.add(sig)
            # If an enacting amendment clause has no inline value change, look for an
            # accompanying replacement wording span within the same verified document.
            if (
                rec.operation != AmendmentOperation.DELETE.value
                and rec.new_value is None
                and not rec.flags
            ):
                for follow_ev in ordered_evidences:
                    if follow_ev.evidence_id == ev.evidence_id:
                        continue
                    f_text = follow_ev.evidence_text.strip()
                    if not f_text or _is_non_enacting_heading_or_reference(doc, f_text):
                        continue
                    if _REPLACES_VALUE_RE.search(f_text) or (
                        "with effect from" in f_text.lower()
                        and _EFFECTIVE_SEGMENT_RE.sub("", f_text) != f_text
                    ):
                        f_ok, _ = verify_evidence_provenance(
                            db,
                            document_id=document_id,
                            evidence=follow_ev,
                            document=doc,
                        )
                        if not f_ok:
                            continue
                        cleaned_f = _EFFECTIVE_SEGMENT_RE.sub("", f_text)
                        cleaned_f = _EXPIRY_SEGMENT_RE.sub("", cleaned_f)
                        n_val, n_unit = _extract_value_and_unit(cleaned_f)
                        if n_val is not None:
                            rec.new_value = n_val
                            rec.unit = rec.unit or n_unit
                            if rec.entity is None:
                                for ent_name, pat in _ENTITY_PATTERNS:
                                    if pat.search(f_text):
                                        rec.entity = ent_name
                                        break
                            rec.amendment_sha256 = compute_amendment_sha256(
                                evidence_id=rec.evidence_id,
                                target_document_ref=rec.target_document_ref,
                                target_clause=rec.target_clause,
                                operation=rec.operation,
                                new_value=rec.new_value,
                            )
                            break
            candidates_to_save.append(rec)
            for flag in flags:
                if flag not in all_flags:
                    all_flags.append(flag)

    has_substantive_clean_amendment = any(
        not c.flags
        and (c.target_clause is not None or c.scope == "full_document")
        and (c.new_value is not None or c.operation == AmendmentOperation.DELETE.value)
        for c in candidates_to_save
    )
    if has_substantive_clean_amendment:
        filtered = [
            rec
            for rec in candidates_to_save
            if not (
                rec.scope == "ambiguous"
                and rec.target_clause is None
                and rec.new_value is None
                and rec.original_value is None
                and set(rec.flags or []) <= {AmendmentFlag.SCOPE_VAGUE.value}
            )
        ]
        if filtered:
            candidates_to_save = filtered
            all_flags = []
            for rec in candidates_to_save:
                for raw_flag in rec.flags or []:
                    flag = AmendmentFlag(raw_flag)
                    if flag not in all_flags:
                        all_flags.append(flag)

    saved, skipped = save_amendments(db, candidates_to_save)

    # Also validate relationship creation for newly persisted valid amendments
    relationships_created = 0
    if create_relationships:
        for rec in saved:
            if (
                not rec.flags
                and rec.target_document_id is not None
                and rec.effective_date is not None
                and rec.scope in {"clause", "full_document"}
            ):
                rel_type = (
                    GraphEdgeType.SUPERSEDES
                    if rec.operation == AmendmentOperation.SUPERSEDE.value
                    else GraphEdgeType.AMENDS
                )
                exec_raw = (doc.document_metadata or {}).get("execution_date")
                exec_date: date | None = None
                if isinstance(exec_raw, str):
                    try:
                        exec_date = date.fromisoformat(exec_raw)
                    except ValueError:
                        exec_date = None

                meta: dict[str, Any] = {
                    "amendment_id": rec.amendment_id,
                    "operation": rec.operation,
                    "scope": rec.scope,
                    "effective_date": rec.effective_date.isoformat(),
                    "partial_supersession": bool(
                        rec.operation == AmendmentOperation.SUPERSEDE.value
                        and rec.scope == "clause"
                    ),
                }
                if exec_date is not None:
                    meta["execution_date"] = exec_date.isoformat()
                    meta["is_retroactive"] = rec.effective_date < exec_date
                if rec.expiry_date is not None:
                    meta["expiry_date"] = rec.expiry_date.isoformat()

                validate_and_create_relationship(
                    db,
                    DocumentRelationshipCreate(
                        source_document_id=UUID(rec.amendment_document_id),
                        target_document_id=UUID(rec.target_document_id),
                        target_clause_id=rec.target_clause,
                        evidence_id=UUID(rec.evidence_id),
                        evidence_reference=rec.source_reference,
                        relationship_type=rel_type,
                        relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE,
                        confidence=rec.confidence,
                        metadata=meta,
                    ),
                )
                relationships_created += 1

    # Add flag-derived abstention codes for transparency
    abstention_reasons.extend(_flags_to_abstention_reasons(all_flags))

    ordered_reasons, _ = order_abstention_reasons(abstention_reasons)
    schemas = [_to_amendment_schema(rec, filename=doc.filename) for rec in saved]
    return AmendmentExtractionResponse(
        document_id=doc.document_id,
        resolved_document_effective_date=doc_effective_date,
        extracted_count=len(candidates_to_save),
        persisted_count=len(saved),
        skipped_duplicates=skipped,
        relationships_created=relationships_created,
        injection_rejected_count=injection_rejected,
        amendments=schemas,
        flags=all_flags,
        abstention_reasons=ordered_reasons,
    )


def _claim_clause_id(claim: ExtractedClaim) -> str | None:
    meta = claim.claim_metadata or {}
    for key in ("clause_id", "clause", "section"):
        val = meta.get(key)
        if val is not None and str(val).strip():
            return _normalize_clause(str(val))
    m = _CLAUSE_RE.search(claim.claim_text)
    if m:
        return m.group(1)
    return None


def _claim_matches_query(
    claim: ExtractedClaim,
    *,
    entity: str,
    attribute: str,
    clause_id: str | None = None,
) -> bool:
    if clause_id is not None:
        c_clause = _claim_clause_id(claim)
        if c_clause != clause_id:
            return False
    if not entity or not attribute:
        return clause_id is not None

    cleaned_subject = re.sub(
        r"^(?:clause|section|article|paragraph|rule|item)\s+[A-Za-z0-9.]+\s*[:\-]?\s*",
        "",
        claim.subject or "",
        flags=re.IGNORECASE,
    )
    ent_ok = _entities_compatible(claim.subject, entity) or _entities_compatible(
        cleaned_subject, entity
    )
    attr_candidates = [
        claim.predicate,
        str((claim.claim_metadata or {}).get("attribute", "")),
        str((claim.claim_metadata or {}).get("topic", "")),
    ]
    attr_ok = any(_attributes_compatible(cand, attribute) for cand in attr_candidates if cand)
    if ent_ok and attr_ok:
        return True

    # Also match claim_text phrase or canonical domain attribute when predicate is generic.
    norm_text = _normalize_attr(claim.claim_text)
    attr_norm = _normalize_attr(attribute)
    if ent_ok and attr_norm and attr_norm in norm_text:
        return True
    if ent_ok and any(
        _attributes_compatible(canon_attr, attribute)
        for canon_attr, pat in _ATTRIBUTE_PATTERNS
        if pat.search(claim.claim_text)
    ):
        return True
    return False


def _amendment_matches_target(
    am: AmendmentRecord,
    *,
    target_doc_id: str,
    target_doc_filename: str,
    entity: str,
    attribute: str,
    target_clause: str | None,
) -> bool:
    if am.scope == "full_document" and am.target_document_id == target_doc_id:
        return True

    if am.target_document_id is not None and am.target_document_id != target_doc_id:
        return False

    # Unresolved target document: only match if attribute/entity explicitly aligns
    if am.target_document_id is None:
        if target_doc_filename and am.target_document_ref:
            ref_norm = _normalize_attr(am.target_document_ref)
            fn_norm = _normalize_attr(target_doc_filename.rsplit(".", 1)[0])
            if ref_norm == fn_norm:
                pass
            elif not (
                _entities_compatible(am.entity, entity)
                and _attributes_compatible(am.attribute, attribute)
            ):
                return False
        elif not (
            _entities_compatible(am.entity, entity)
            and _attributes_compatible(am.attribute, attribute)
        ):
            return False

    if target_clause is not None and am.target_clause is not None:
        if am.target_clause != target_clause:
            return False

    if am.scope == "ambiguous" and am.target_document_id == target_doc_id:
        # Ambiguous-scope amendment on this document applies if attribute matches or is empty.
        if am.attribute is None or _attributes_compatible(am.attribute, attribute):
            return True

    ent_match = am.entity is None or _entities_compatible(am.entity, entity)
    attr_match = am.attribute is None or _attributes_compatible(am.attribute, attribute)
    if target_clause is not None and am.target_clause == target_clause:
        generic_copula = (attribute or "").strip().lower() in {"is", "was", "are", "has", "equals"}
        return ent_match and (attr_match or generic_copula)
    return _entities_compatible(am.entity, entity) and _attributes_compatible(
        am.attribute, attribute
    )


def _amendment_doc_filename(db: Session, amendment: AmendmentRecord, cache: dict[str, str]) -> str:
    doc_id = amendment.amendment_document_id
    if doc_id not in cache:
        doc = get_document_by_id(db, doc_id)
        cache[doc_id] = doc.filename if doc is not None else doc_id
    return cache[doc_id]


def resolve_temporal_policy(
    db: Session,
    request: TemporalResolutionRequest,
    *,
    clause_id: str | None = None,
) -> TemporalResolutionResult:
    """Resolve the effective policy state for (entity, attribute) as of a target date."""
    doc_filename_cache: dict[str, str] = {}

    if request.target_document_id is not None:
        target_doc = get_document_by_id(db, request.target_document_id)
        if target_doc is None:
            raise NotFoundError(f"Document {request.target_document_id!r} not found")
        target_docs = [target_doc]
    else:
        # Discover candidate base documents holding matching claims across all pages.
        matching_doc_ids = {
            c.document_id
            for c in _iter_all_claims(db)
            if _claim_matches_query(
                c,
                entity=request.entity,
                attribute=request.attribute,
                clause_id=clause_id,
            )
        }
        target_docs = [
            d
            for doc_id in sorted(matching_doc_ids)
            if (d := get_document_by_id(db, doc_id)) is not None
        ]
        # Prefer non-AMENDMENT documents as lineage roots when amendments also carry claims.
        non_amendment_roots = [
            d for d in target_docs if d.document_type != DocumentType.AMENDMENT.value
        ]
        if non_amendment_roots:
            target_docs = non_amendment_roots

    if not target_docs:
        return TemporalResolutionResult(
            entity=request.entity,
            attribute=request.attribute,
            as_of_date=request.as_of_date,
            resolved=False,
            effective_value=None,
            rationale=(
                f"No base document or claim found for entity={request.entity!r}, "
                f"attribute={request.attribute!r}."
            ),
        )

    if len(target_docs) > 1:
        return TemporalResolutionResult(
            entity=request.entity,
            attribute=request.attribute,
            as_of_date=request.as_of_date,
            resolved=False,
            effective_value=None,
            flags=[AmendmentFlag.TARGET_UNRESOLVED],
            rationale=(
                f"Multiple candidate base documents found ({[d.filename for d in target_docs]}); "
                "specify target_document_id to disambiguate."
            ),
        )

    root_doc = target_docs[0]
    doc_filename_cache[root_doc.document_id] = root_doc.filename

    all_doc_claims = _load_all_document_claims(db, root_doc.document_id)
    matching_claims = [
        c
        for c in all_doc_claims
        if _claim_matches_query(
            c,
            entity=request.entity,
            attribute=request.attribute,
            clause_id=clause_id,
        )
    ]

    doc_effective_date, doc_date_reasons = resolve_document_effective_date(db, root_doc)
    lineage: list[LineageStep] = []
    step_order = 0

    current_value: Any = None
    current_unit: str | None = None
    has_active_base = False
    resolved_clause_id: str | None = _normalize_clause(clause_id)

    for claim in matching_claims:
        prov_ok, prov_reasons = verify_evidence_provenance(
            db,
            document_id=root_doc.document_id,
            evidence_id=claim.evidence_id,
            version_id=claim.document_version_id,
            document=root_doc,
        )
        c_clause = _claim_clause_id(claim)
        if resolved_clause_id is None and c_clause is not None:
            resolved_clause_id = c_clause

        raw_val = (
            claim.normalized_value if claim.normalized_value is not None else claim.object_value
        )
        if not prov_ok:
            lineage.append(
                LineageStep(
                    step_order=step_order,
                    source_document_id=root_doc.document_id,
                    source_filename=root_doc.filename,
                    clause_id=c_clause,
                    operation="INITIAL",
                    effective_date=doc_effective_date,
                    value=raw_val,
                    unit=claim.normalized_unit,
                    applied=False,
                    note=(
                        "Rejected due to invalid/injected provenance "
                        f"({', '.join(r.value for r in prov_reasons)})."
                    ),
                )
            )
            step_order += 1
            continue

        if doc_effective_date is None:
            lineage.append(
                LineageStep(
                    step_order=step_order,
                    source_document_id=root_doc.document_id,
                    source_filename=root_doc.filename,
                    clause_id=c_clause,
                    operation="INITIAL",
                    effective_date=None,
                    value=raw_val,
                    unit=claim.normalized_unit,
                    applied=False,
                    note=(
                        "Base document has no explicit effective date "
                        f"({', '.join(r.value for r in doc_date_reasons)}); "
                        "DEADLINE claims are excluded."
                    ),
                )
            )
            step_order += 1
            continue

        if request.as_of_date < doc_effective_date:
            lineage.append(
                LineageStep(
                    step_order=step_order,
                    source_document_id=root_doc.document_id,
                    source_filename=root_doc.filename,
                    clause_id=c_clause,
                    operation="INITIAL",
                    effective_date=doc_effective_date,
                    value=raw_val,
                    unit=claim.normalized_unit,
                    applied=False,
                    note=f"Base document not yet effective as of {request.as_of_date.isoformat()}.",
                )
            )
            step_order += 1
            continue

        current_value = raw_val
        current_unit = claim.normalized_unit
        has_active_base = True
        lineage.append(
            LineageStep(
                step_order=step_order,
                source_document_id=root_doc.document_id,
                source_filename=root_doc.filename,
                clause_id=c_clause,
                operation="INITIAL",
                effective_date=doc_effective_date,
                value=current_value,
                unit=current_unit,
                applied=True,
                note="Base policy value effective.",
            )
        )
        step_order += 1

    # Gather all amendment records and partition into relevant flagged vs clean candidates
    all_amendments = list_amendments_for_target(db)
    relevant_amendments = [
        am
        for am in all_amendments
        if _amendment_matches_target(
            am,
            target_doc_id=root_doc.document_id,
            target_doc_filename=root_doc.filename,
            entity=request.entity,
            attribute=request.attribute,
            target_clause=resolved_clause_id,
        )
    ]

    result_flags: list[AmendmentFlag] = []
    flagged_schemas: list[AmendmentRecordSchema] = []
    applied_schemas: list[AmendmentRecordSchema] = []
    clean_candidates: list[AmendmentRecord] = []

    def _add_flag(flag: AmendmentFlag) -> None:
        if flag not in result_flags:
            result_flags.append(flag)

    for am in relevant_amendments:
        am_doc = get_document_by_id(db, am.amendment_document_id)
        am_ev = get_evidence_by_id(db, am.evidence_id)
        prov_ok, _ = verify_evidence_provenance(
            db,
            document_id=am.amendment_document_id,
            evidence_id=am.evidence_id,
            evidence=am_ev,
            document=am_doc,
        )
        if not prov_ok:
            _add_flag(AmendmentFlag.AUTHORITY_UNLINKED)
            am_fn = _amendment_doc_filename(db, am, doc_filename_cache)
            flagged_schemas.append(
                _to_amendment_schema(
                    am, filename=am_fn, extra_flags=[AmendmentFlag.AUTHORITY_UNLINKED]
                )
            )
            lineage.append(
                LineageStep(
                    step_order=step_order,
                    source_document_id=am.amendment_document_id,
                    source_filename=am_fn,
                    clause_id=am.target_clause,
                    operation=am.operation,
                    effective_date=am.effective_date,
                    value=am.new_value,
                    unit=am.unit,
                    applied=False,
                    note="Amendment rejected due to invalid or injection-flagged provenance.",
                )
            )
            step_order += 1
            continue

        am_flags = []
        for raw_flag in am.flags or []:
            try:
                am_flags.append(AmendmentFlag(raw_flag))
            except ValueError:
                pass
        if am.effective_date is None and AmendmentFlag.DATE_MISSING not in am_flags:
            am_flags.append(AmendmentFlag.DATE_MISSING)

        if am_flags:
            for fl in am_flags:
                _add_flag(fl)
            am_fn = _amendment_doc_filename(db, am, doc_filename_cache)
            flagged_schemas.append(_to_amendment_schema(am, filename=am_fn, extra_flags=am_flags))
            lineage.append(
                LineageStep(
                    step_order=step_order,
                    source_document_id=am.amendment_document_id,
                    source_filename=am_fn,
                    clause_id=am.target_clause,
                    operation=am.operation,
                    effective_date=am.effective_date,
                    value=am.new_value,
                    unit=am.unit,
                    applied=False,
                    note=(
                        f"Amendment flagged ({', '.join(f.value for f in am_flags)}); "
                        "cannot apply cleanly."
                    ),
                )
            )
            step_order += 1
            continue

        clean_candidates.append(am)

    # Detect same-date conflicts among clean amendments on overlapping scopes,
    # while allowing explicit supersession edges or higher authority to resolve ties.
    by_effective_date: dict[date, list[AmendmentRecord]] = defaultdict(list)
    for am in clean_candidates:
        if am.effective_date is not None and am.effective_date <= request.as_of_date:
            by_effective_date[am.effective_date].append(am)

    explicit_superseded_docs: set[tuple[str, str]] = set()
    same_date_doc_ids = {am.amendment_document_id for am in clean_candidates}
    if len(same_date_doc_ids) >= 2:
        from app.database.models.relationship import DocumentRelationship

        for rel in db.scalars(
            select(DocumentRelationship).where(
                DocumentRelationship.relationship_type == "SUPERSEDES",
                DocumentRelationship.source_document_id.in_(same_date_doc_ids),
                DocumentRelationship.target_document_id.in_(same_date_doc_ids),
            )
        ).all():
            if rel.source_document_id and rel.target_document_id:
                explicit_superseded_docs.add((rel.source_document_id, rel.target_document_id))

    rank_cache: dict[str, int] = {}
    for did in same_date_doc_ids:
        d_obj = get_document_by_id(db, did)
        rank_cache[did] = resolve_document_type_and_rank(d_obj)[1] if d_obj is not None else 0

    superseded_same_date_am_ids: set[str] = set()
    conflicting_ids: set[str] = set()
    for eff_dt, same_date_group in sorted(by_effective_date.items()):
        if len(same_date_group) <= 1:
            continue
        for idx in range(len(same_date_group)):
            for jdx in range(idx + 1, len(same_date_group)):
                am_a = same_date_group[idx]
                am_b = same_date_group[jdx]
                if (
                    am_a.amendment_id in superseded_same_date_am_ids
                    or am_b.amendment_id in superseded_same_date_am_ids
                ):
                    continue
                clauses_overlap = (
                    am_a.scope == "full_document"
                    or am_b.scope == "full_document"
                    or (am_a.target_clause or "").strip().lower()
                    == (am_b.target_clause or "").strip().lower()
                )
                if not clauses_overlap:
                    continue
                eff_a = (am_a.operation, am_a.new_value, am_a.unit)
                eff_b = (am_b.operation, am_b.new_value, am_b.unit)
                if eff_a == eff_b:
                    continue
                # Check explicit supersession evidence or strictly higher authority rank
                if (
                    am_b.amendment_document_id,
                    am_a.amendment_document_id,
                ) in explicit_superseded_docs:
                    superseded_same_date_am_ids.add(am_a.amendment_id)
                    continue
                if (
                    am_a.amendment_document_id,
                    am_b.amendment_document_id,
                ) in explicit_superseded_docs:
                    superseded_same_date_am_ids.add(am_b.amendment_id)
                    continue
                rank_a = rank_cache.get(am_a.amendment_document_id, 0)
                rank_b = rank_cache.get(am_b.amendment_document_id, 0)
                if rank_a > rank_b:
                    superseded_same_date_am_ids.add(am_b.amendment_id)
                    continue
                if rank_b > rank_a:
                    superseded_same_date_am_ids.add(am_a.amendment_id)
                    continue
                conflicting_ids.add(am_a.amendment_id)
                conflicting_ids.add(am_b.amendment_id)

        if conflicting_ids:
            group_conflicts = [am for am in same_date_group if am.amendment_id in conflicting_ids]
            if group_conflicts:
                _add_flag(AmendmentFlag.CONFLICTING_SAME_DATE)
                for am in group_conflicts:
                    am_fn = _amendment_doc_filename(db, am, doc_filename_cache)
                    flagged_schemas.append(
                        _to_amendment_schema(
                            am,
                            filename=am_fn,
                            extra_flags=[AmendmentFlag.CONFLICTING_SAME_DATE],
                        )
                    )
                    lineage.append(
                        LineageStep(
                            step_order=step_order,
                            source_document_id=am.amendment_document_id,
                            source_filename=am_fn,
                            clause_id=am.target_clause,
                            operation=am.operation,
                            effective_date=eff_dt,
                            value=am.new_value,
                            unit=am.unit,
                            applied=False,
                            note=(
                                f"Conflicting amendments share effective_date {eff_dt.isoformat()}."
                            ),
                        )
                    )
                    step_order += 1

    clean_candidates = [
        am for am in clean_candidates if am.amendment_id not in superseded_same_date_am_ids
    ]

    # Walk chronological non-conflicting candidates
    expired_unreplaced: AmendmentRecord | None = None
    full_doc_superseded = False
    superseded_without_value = False
    amended_clauses_applied: set[str] = set()

    for am in sorted(
        clean_candidates,
        key=lambda item: (item.effective_date or date.max, item.created_at, item.amendment_id),
    ):
        if am.amendment_id in conflicting_ids:
            continue
        assert am.effective_date is not None
        am_fn = _amendment_doc_filename(db, am, doc_filename_cache)

        if am.effective_date > request.as_of_date:
            lineage.append(
                LineageStep(
                    step_order=step_order,
                    source_document_id=am.amendment_document_id,
                    source_filename=am_fn,
                    clause_id=am.target_clause,
                    operation=am.operation,
                    effective_date=am.effective_date,
                    value=am.new_value,
                    unit=am.unit,
                    applied=False,
                    note=f"Not yet effective as of {request.as_of_date.isoformat()}.",
                )
            )
            step_order += 1
            continue

        # Amendment took effect on am.effective_date <= as_of_date
        if am.expiry_date is not None and am.expiry_date < request.as_of_date:
            # Mandatory correction #4: do NOT assume expiration restores earlier value.
            lineage.append(
                LineageStep(
                    step_order=step_order,
                    source_document_id=am.amendment_document_id,
                    source_filename=am_fn,
                    clause_id=am.target_clause,
                    operation=am.operation,
                    effective_date=am.effective_date,
                    value=am.new_value,
                    unit=am.unit,
                    applied=True,
                    note=(
                        f"Applied on {am.effective_date.isoformat()}, "
                        f"expired on {am.expiry_date.isoformat()}."
                    ),
                )
            )
            step_order += 1
            expired_unreplaced = am
            if am.target_clause:
                amended_clauses_applied.add(am.target_clause)
            continue

        # Active amendment as of request.as_of_date clears any earlier expiry ambiguity
        expired_unreplaced = None
        superseded_without_value = False
        if am.operation == AmendmentOperation.SUPERSEDE.value and am.scope == "full_document":
            full_doc_superseded = True
            replacement_val = am.new_value
            replacement_unit = am.unit
            if replacement_val is None:
                # Inspect superseding document claims for a replacement value
                sup_claims = _load_all_document_claims(db, am.amendment_document_id)
                for sup_claim in sup_claims:
                    if _claim_matches_query(
                        sup_claim,
                        entity=request.entity,
                        attribute=request.attribute,
                        clause_id=clause_id,
                    ):
                        replacement_val = (
                            sup_claim.normalized_value
                            if sup_claim.normalized_value is not None
                            else sup_claim.object_value
                        )
                        replacement_unit = sup_claim.normalized_unit
                        break
            if replacement_val is not None:
                current_value = replacement_val
                current_unit = replacement_unit or current_unit
                has_active_base = True
            else:
                superseded_without_value = True
                current_value = None
                has_active_base = False
        elif am.operation == AmendmentOperation.DELETE.value:
            current_value = None
            has_active_base = False
            if am.target_clause:
                amended_clauses_applied.add(am.target_clause)
        else:
            current_value = am.new_value if am.new_value is not None else current_value
            current_unit = am.unit or current_unit
            has_active_base = True
            if am.target_clause:
                amended_clauses_applied.add(am.target_clause)

        applied_schemas.append(_to_amendment_schema(am, filename=am_fn))
        lineage.append(
            LineageStep(
                step_order=step_order,
                source_document_id=am.amendment_document_id,
                source_filename=am_fn,
                clause_id=am.target_clause,
                operation=am.operation,
                effective_date=am.effective_date,
                value=current_value,
                unit=current_unit,
                applied=True,
                note=f"Amendment active as of {request.as_of_date.isoformat()}.",
            )
        )
        step_order += 1

    # Track applied amendments on other clauses when computing unaffected_clauses.
    if not full_doc_superseded:
        for other_am in all_amendments:
            if (
                other_am.target_document_id == root_doc.document_id
                and not other_am.flags
                and other_am.effective_date is not None
                and other_am.effective_date <= request.as_of_date
                and other_am.target_clause is not None
            ):
                amended_clauses_applied.add(other_am.target_clause)

    unaffected_clauses: list[str] = []
    if (
        not full_doc_superseded
        and doc_effective_date is not None
        and request.as_of_date >= doc_effective_date
    ):
        all_root_clauses = sorted(
            {c_id for c in all_doc_claims if (c_id := _claim_clause_id(c)) is not None}
        )
        unaffected_clauses = [
            c_id for c_id in all_root_clauses if c_id not in amended_clauses_applied
        ]

    if expired_unreplaced is not None:
        am_fn = _amendment_doc_filename(db, expired_unreplaced, doc_filename_cache)
        lineage.append(
            LineageStep(
                step_order=step_order,
                source_document_id=expired_unreplaced.amendment_document_id,
                source_filename=am_fn,
                clause_id=expired_unreplaced.target_clause,
                operation="EXPIRE",
                effective_date=expired_unreplaced.expiry_date,
                value=None,
                unit=None,
                applied=False,
                note=(
                    f"Amendment expired on {expired_unreplaced.expiry_date.isoformat()} with no "
                    "subsequent active amendment or explicit restoration; abstaining rather than "
                    "restoring prior value."
                ),
            )
        )
        return TemporalResolutionResult(
            entity=request.entity,
            attribute=request.attribute,
            as_of_date=request.as_of_date,
            resolved=False,
            effective_value=None,
            unit=None,
            unaffected_clauses=unaffected_clauses,
            applied_amendments=applied_schemas,
            flagged_amendments=flagged_schemas,
            lineage=lineage,
            flags=result_flags,
            rationale=(
                f"Applied amendment {expired_unreplaced.amendment_id} expired on "
                f"{expired_unreplaced.expiry_date.isoformat()}; post-expiry state is "
                "ambiguous without explicit replacement."
            ),
        )

    if flagged_schemas or result_flags or superseded_without_value or not has_active_base:
        rationale_parts: list[str] = []
        if doc_effective_date is None and matching_claims:
            rationale_parts.append("Base document has no explicit effective date.")
        elif doc_effective_date is not None and request.as_of_date < doc_effective_date:
            rationale_parts.append(
                f"Base policy takes effect on {doc_effective_date.isoformat()}, "
                f"after {request.as_of_date.isoformat()}."
            )
        if superseded_without_value:
            rationale_parts.append(
                "Target policy was superseded in full without a replacement value "
                "for this attribute."
            )
        if result_flags:
            rationale_parts.append(
                f"Unresolved amendment flags present: {', '.join(f.value for f in result_flags)}."
            )
        return TemporalResolutionResult(
            entity=request.entity,
            attribute=request.attribute,
            as_of_date=request.as_of_date,
            resolved=False,
            effective_value=None,
            unit=None,
            unaffected_clauses=unaffected_clauses,
            applied_amendments=applied_schemas,
            flagged_amendments=flagged_schemas,
            lineage=lineage,
            flags=result_flags,
            rationale=" ".join(rationale_parts)
            or "Unable to resolve temporal policy state cleanly.",
        )

    return TemporalResolutionResult(
        entity=request.entity,
        attribute=request.attribute,
        as_of_date=request.as_of_date,
        resolved=True,
        effective_value=current_value,
        unit=current_unit,
        unaffected_clauses=unaffected_clauses,
        applied_amendments=applied_schemas,
        flagged_amendments=flagged_schemas,
        lineage=lineage,
        flags=result_flags,
        rationale=(
            f"Resolved {request.entity}.{request.attribute} as of {request.as_of_date.isoformat()} "
            f"to {current_value!r} ({len(applied_schemas)} amendment(s) applied)."
        ),
    )


def resolve_clause_state(
    db: Session,
    *,
    target_document_id: str,
    clause_id: str,
    as_of_date: date,
    entity: str | None = None,
    attribute: str | None = None,
) -> EffectiveClauseState:
    """Resolve the effective state of a specific clause on a specific date."""
    doc = get_document_by_id(db, target_document_id)
    if doc is None:
        raise NotFoundError(f"Document {target_document_id!r} not found")

    norm_clause = _normalize_clause(clause_id) or clause_id
    inferred_entity = entity or ""
    inferred_attr = attribute or ""

    if not inferred_entity or not inferred_attr:
        for claim in _load_all_document_claims(db, target_document_id):
            if _claim_clause_id(claim) == norm_clause:
                inferred_entity = inferred_entity or claim.subject
                inferred_attr = inferred_attr or claim.predicate
                break

    res = resolve_temporal_policy(
        db,
        TemporalResolutionRequest(
            entity=inferred_entity or "clause",
            attribute=inferred_attr or norm_clause,
            as_of_date=as_of_date,
            target_document_id=target_document_id,
        ),
        clause_id=norm_clause,
    )
    return EffectiveClauseState(
        target_document_id=target_document_id,
        clause_id=norm_clause,
        entity=inferred_entity or res.entity,
        attribute=inferred_attr or res.attribute,
        as_of_date=as_of_date,
        effective_value=res.effective_value,
        unit=res.unit,
        is_resolved=res.resolved,
        flags=res.flags,
        lineage=res.lineage,
    )


def evaluate_claim_temporal_validity(
    db: Session,
    claim_id: str,
    as_of_date: date,
) -> TemporalValidityAssessment:
    """Assess whether a claim is active, superseded, or unresolved on as_of_date."""
    claim = get_claim_by_id(db, claim_id)
    if claim is None:
        raise NotFoundError(f"Claim {claim_id!r} not found")

    doc = get_document_by_id(db, claim.document_id)
    if doc is None:
        raise NotFoundError(f"Document {claim.document_id!r} not found")

    ev = get_evidence_by_id(db, claim.evidence_id)
    prov_ok, prov_reasons = verify_evidence_provenance(
        db,
        document_id=doc.document_id,
        evidence_id=claim.evidence_id,
        evidence=ev,
        version_id=claim.document_version_id,
        document=doc,
    )

    doc_effective_date, doc_date_reasons = resolve_document_effective_date(db, doc)
    meta = claim.claim_metadata or {}
    effective_from: date | None = doc_effective_date
    effective_to: date | None = None

    if isinstance(meta.get("effective_from"), str) and meta["effective_from"].strip():
        try:
            effective_from = date.fromisoformat(meta["effective_from"].strip())
        except ValueError:
            effective_from = None
            doc_date_reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)

    raw_to = meta.get("effective_to") or meta.get("expiry_date")
    if isinstance(raw_to, str) and raw_to.strip():
        try:
            effective_to = date.fromisoformat(raw_to.strip())
        except ValueError:
            doc_date_reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)

    reasons: list[AbstentionReasonCode] = [*prov_reasons]
    if effective_from is None:
        reasons.extend(doc_date_reasons or [AbstentionReasonCode.DATE_UNRESOLVED])

    if not prov_ok or effective_from is None:
        ordered, primary = order_abstention_reasons(reasons)
        return TemporalValidityAssessment(
            claim_id=claim.claim_id,
            document_id=doc.document_id,
            as_of_date=as_of_date,
            effective_from=effective_from,
            effective_to=effective_to,
            is_active=False,
            is_superseded=False,
            provenance_verified=prov_ok,
            abstention_reasons=ordered,
            primary_abstention_reason=primary,
            rationale=(
                "Cannot establish claim temporal validity due to missing/invalid "
                "provenance or effective date."
            ),
        )

    if as_of_date < effective_from or (effective_to is not None and as_of_date > effective_to):
        ordered, primary = order_abstention_reasons(reasons)
        return TemporalValidityAssessment(
            claim_id=claim.claim_id,
            document_id=doc.document_id,
            as_of_date=as_of_date,
            effective_from=effective_from,
            effective_to=effective_to,
            is_active=False,
            is_superseded=False,
            provenance_verified=True,
            abstention_reasons=ordered,
            primary_abstention_reason=primary,
            rationale=f"Claim is outside its active window as of {as_of_date.isoformat()}.",
        )

    c_clause = _claim_clause_id(claim)
    candidate_amendments = _load_candidate_amendments_for_document(db, doc)
    applicable_clean: list[AmendmentRecord] = []
    for am, via_unresolved_ref in candidate_amendments:
        applies_to_claim = (
            (am.operation == AmendmentOperation.SUPERSEDE.value and am.scope == "full_document")
            or (c_clause is not None and am.target_clause == c_clause)
            or (
                _entities_compatible(am.entity, claim.subject)
                and _attributes_compatible(am.attribute, claim.predicate)
            )
            or (
                am.scope == "ambiguous"
                and (am.attribute is None or _attributes_compatible(am.attribute, claim.predicate))
            )
        )
        if not applies_to_claim:
            continue

        am_flags = _extract_amendment_flags(am, via_unresolved_ref=via_unresolved_ref)
        if am_flags or am.effective_date is None:
            reasons.extend(_flags_to_abstention_reasons(am_flags))
            if am.effective_date is None:
                reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
            ordered, primary = order_abstention_reasons(reasons)
            return TemporalValidityAssessment(
                claim_id=claim.claim_id,
                document_id=doc.document_id,
                as_of_date=as_of_date,
                effective_from=effective_from,
                effective_to=effective_to,
                is_active=False,
                is_superseded=False,
                provenance_verified=True,
                abstention_reasons=ordered,
                primary_abstention_reason=primary,
                rationale=(
                    f"Flagged/unresolved amendment {am.amendment_id} creates uncertainty "
                    "for this claim."
                ),
            )

        if am.effective_date <= as_of_date:
            applicable_clean.append(am)

    expired_am: AmendmentRecord | None = None
    active_am: AmendmentRecord | None = None
    for am in applicable_clean:
        if am.expiry_date is not None and am.expiry_date < as_of_date:
            expired_am = am
            active_am = None
        else:
            expired_am = None
            active_am = am

    if expired_am is not None:
        reasons.extend([AbstentionReasonCode.DATE_UNRESOLVED, AbstentionReasonCode.LINEAGE_UNKNOWN])
        ordered, primary = order_abstention_reasons(reasons)
        return TemporalValidityAssessment(
            claim_id=claim.claim_id,
            document_id=doc.document_id,
            as_of_date=as_of_date,
            effective_from=effective_from,
            effective_to=effective_to,
            is_active=False,
            is_superseded=False,
            provenance_verified=True,
            abstention_reasons=ordered,
            primary_abstention_reason=primary,
            rationale=(
                f"Amendment {expired_am.amendment_id} targeting this claim expired on "
                f"{expired_am.expiry_date.isoformat()}; post-expiry state cannot be "
                "automatically restored."
            ),
        )

    if active_am is not None:
        return TemporalValidityAssessment(
            claim_id=claim.claim_id,
            document_id=doc.document_id,
            as_of_date=as_of_date,
            effective_from=effective_from,
            effective_to=active_am.effective_date,
            is_active=False,
            is_superseded=True,
            superseded_by_document_id=active_am.amendment_document_id,
            superseded_by_amendment_id=active_am.amendment_id,
            provenance_verified=True,
            abstention_reasons=[],
            primary_abstention_reason=None,
            rationale=(
                f"Claim superseded/modified on {active_am.effective_date.isoformat()} "
                f"by amendment {active_am.amendment_id}."
            ),
        )

    return TemporalValidityAssessment(
        claim_id=claim.claim_id,
        document_id=doc.document_id,
        as_of_date=as_of_date,
        effective_from=effective_from,
        effective_to=effective_to,
        is_active=True,
        is_superseded=False,
        provenance_verified=True,
        abstention_reasons=[],
        primary_abstention_reason=None,
        rationale=f"Claim is temporally active and unsuperseded as of {as_of_date.isoformat()}.",
    )


def list_amendments_paginated(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 50,
    target_document_id: str | None = None,
    amendment_document_id: str | None = None,
    target_clause: str | None = None,
) -> AmendmentListResponse:
    """List persisted amendments (including flagged unresolved records) with pagination."""
    rows = list_amendments(
        db,
        offset=offset,
        limit=limit,
        target_document_id=target_document_id,
        amendment_document_id=amendment_document_id,
        target_clause=target_clause,
    )
    total = count_amendments(
        db,
        target_document_id=target_document_id,
        amendment_document_id=amendment_document_id,
        target_clause=target_clause,
    )
    filename_cache: dict[str, str] = {}
    items = [
        _to_amendment_schema(row, filename=_amendment_doc_filename(db, row, filename_cache))
        for row in rows
    ]
    return AmendmentListResponse(
        items=items,
        total=total,
        offset=offset,
        limit=limit,
    )


def get_amendment_detail(db: Session, amendment_id: str) -> AmendmentRecordSchema:
    """Retrieve a single persisted AmendmentRecord by ID."""
    row = get_amendment_by_id(db, amendment_id)
    if row is None:
        raise NotFoundError(
            "Amendment record not found.",
            details={"amendment_id": amendment_id},
        )
    doc = get_document_by_id(db, row.amendment_document_id)
    filename = doc.filename if doc is not None else row.amendment_document_id
    return _to_amendment_schema(row, filename=filename)


def list_unresolved_amendments_for_document(
    db: Session,
    document_id: str,
    *,
    target_clause: str | None = None,
) -> list[AmendmentRecordSchema]:
    """Return all flagged/unresolved amendments targeting or referencing a document."""
    doc = get_document_by_id(db, document_id)
    if doc is None:
        raise NotFoundError(
            "Document not found.",
            details={"document_id": document_id},
        )
    norm_clause = _normalize_clause(target_clause) if target_clause else None
    filename_cache: dict[str, str] = {}
    unresolved: list[AmendmentRecordSchema] = []
    for am, via_unresolved_ref in _load_candidate_amendments_for_document(db, doc):
        am_flags = _extract_amendment_flags(am, via_unresolved_ref=via_unresolved_ref)
        if not am_flags:
            continue
        if (
            norm_clause is not None
            and am.target_clause is not None
            and am.target_clause != norm_clause
        ):
            continue
        if (
            norm_clause is not None
            and am.target_clause is None
            and am.scope not in {"ambiguous", "full_document"}
        ):
            continue
        unresolved.append(
            _to_amendment_schema(
                am,
                filename=_amendment_doc_filename(db, am, filename_cache),
                extra_flags=am_flags,
            )
        )
    return unresolved


def get_document_amendment_lineage(
    db: Session,
    document_id: str,
    *,
    as_of_date: date | None = None,
    clause_id: str | None = None,
) -> DocumentAmendmentLineageResponse:
    """Build chronological document-level amendment lineage across clauses from SQLite."""
    doc = get_document_by_id(db, document_id)
    if doc is None:
        raise NotFoundError(
            "Document not found.",
            details={"document_id": document_id},
        )

    norm_clause = _normalize_clause(clause_id) if clause_id else None
    doc_effective_date, doc_date_reasons = resolve_document_effective_date(db, doc)
    filename_cache: dict[str, str] = {doc.document_id: doc.filename}

    def _doc_filename(doc_id_val: str | None) -> str | None:
        if doc_id_val is None:
            return None
        if doc_id_val not in filename_cache:
            found = get_document_by_id(db, doc_id_val)
            filename_cache[doc_id_val] = found.filename if found is not None else doc_id_val
        return filename_cache[doc_id_val]

    candidate_amendments = _load_candidate_amendments_for_document(db, doc)
    filtered_amendments: list[tuple[AmendmentRecord, bool]] = []
    for am, via_unresolved_ref in candidate_amendments:
        if norm_clause is not None:
            matches_clause = (
                am.target_clause == norm_clause
                or (
                    am.operation == AmendmentOperation.SUPERSEDE.value
                    and am.scope == "full_document"
                )
                or (am.target_clause is None and am.scope == "ambiguous")
            )
            if not matches_clause:
                continue
        filtered_amendments.append((am, via_unresolved_ref))

    # Detect same-date conflicts among otherwise clean amendments targeting this document.
    date_scope_counts: dict[tuple[str, date], int] = defaultdict(int)
    for am, via_unresolved_ref in filtered_amendments:
        am_flags = _extract_amendment_flags(am, via_unresolved_ref=via_unresolved_ref)
        if not am_flags and am.effective_date is not None:
            scope_key = (
                f"full_document:{am.entity or ''}:{am.attribute or ''}"
                if am.scope == "full_document"
                else f"clause:{am.target_clause or ''}:{am.entity or ''}:{am.attribute or ''}"
            )
            date_scope_counts[(scope_key, am.effective_date)] += 1

    raw_steps: list[tuple[tuple[bool, date, Any, str], DocumentAmendmentLineageStep]] = []
    unresolved_schemas: list[AmendmentRecordSchema] = []
    all_flags: list[AmendmentFlag] = []
    all_reasons: list[AbstentionReasonCode] = list(doc_date_reasons)
    seen_amendment_ids: set[str] = set()
    seen_am_signatures: set[tuple[str, str, str | None]] = set()

    for am, via_unresolved_ref in filtered_amendments:
        seen_amendment_ids.add(am.amendment_id)
        am_flags = _extract_amendment_flags(am, via_unresolved_ref=via_unresolved_ref)
        if not am_flags and am.effective_date is not None:
            scope_key = (
                f"full_document:{am.entity or ''}:{am.attribute or ''}"
                if am.scope == "full_document"
                else f"clause:{am.target_clause or ''}:{am.entity or ''}:{am.attribute or ''}"
            )
            if date_scope_counts[(scope_key, am.effective_date)] > 1:
                am_flags.append(AmendmentFlag.CONFLICTING_SAME_DATE)

        am_doc = get_document_by_id(db, am.amendment_document_id)
        am_ev = get_evidence_by_id(db, am.evidence_id)
        prov_ok, prov_reasons = verify_evidence_provenance(
            db,
            document_id=am.amendment_document_id,
            evidence_id=am.evidence_id,
            evidence=am_ev,
            version_id=am.amendment_version_id,
            document=am_doc,
        )

        step_reasons: list[AbstentionReasonCode] = [
            *prov_reasons,
            *_flags_to_abstention_reasons(am_flags),
        ]
        if (
            via_unresolved_ref
            and AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS not in step_reasons
        ):
            step_reasons.append(AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS)
        ordered_step_reasons, _ = order_abstention_reasons(step_reasons)

        rel_type = (
            GraphEdgeType.SUPERSEDES
            if am.operation == AmendmentOperation.SUPERSEDE.value
            else GraphEdgeType.AMENDS
        )
        seen_am_signatures.add((am.evidence_id, rel_type.value, am.target_clause))

        is_authoritative = (
            prov_ok
            and not am_flags
            and not via_unresolved_ref
            and am.target_document_id == document_id
            and am.effective_date is not None
            and am.scope in {"clause", "full_document"}
        )

        if AbstentionReasonCode.INJECTION_SUSPECTED in ordered_step_reasons:
            resolution_status = "injection_rejected"
            rationale = (
                "Amendment rejected due to suspected prompt injection or invalid provenance."
            )
        elif not is_authoritative:
            resolution_status = "unresolved"
            rationale = (
                "Unresolved/flagged amendment preserved for auditability without applying "
                f"({', '.join(f.value for f in am_flags) or 'provenance_invalid'})."
            )
        elif as_of_date is not None:
            if as_of_date < am.effective_date:  # type: ignore[operator]
                resolution_status = "authoritative_pending"
                rationale = (
                    f"Authoritative amendment takes effect on {am.effective_date.isoformat()}."  # type: ignore[union-attr]
                )
            elif am.expiry_date is not None and am.expiry_date < as_of_date:
                resolution_status = "authoritative_expired"
                rationale = (
                    f"Authoritative amendment took effect {am.effective_date.isoformat()} "  # type: ignore[union-attr]
                    f"and expired {am.expiry_date.isoformat()}."
                )
            else:
                resolution_status = "authoritative_active"
                rationale = f"Authoritative amendment active as of {as_of_date.isoformat()}."
        else:
            resolution_status = "authoritative_active"
            rationale = "Validated authoritative amendment."

        src_filename = _doc_filename(am.amendment_document_id) or am.amendment_document_id
        tgt_filename = _doc_filename(am.target_document_id)
        for fl in am_flags:
            if fl not in all_flags:
                all_flags.append(fl)
        all_reasons.extend(ordered_step_reasons)

        if not is_authoritative:
            unresolved_schemas.append(
                _to_amendment_schema(am, filename=src_filename, extra_flags=am_flags)
            )

        step = DocumentAmendmentLineageStep(
            step_order=0,
            source_kind="amendment_record",
            amendment_id=am.amendment_id,
            relationship_id=None,
            source_document_id=am.amendment_document_id,
            source_filename=src_filename,
            target_document_id=am.target_document_id,
            target_filename=tgt_filename,
            relationship_type=rel_type,
            relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE,
            operation=AmendmentOperation(am.operation),
            scope=am.scope,
            target_clause=am.target_clause,
            entity=am.entity,
            attribute=am.attribute,
            original_value=am.original_value,
            new_value=am.new_value,
            unit=am.unit,
            effective_date=am.effective_date,
            expiry_date=am.expiry_date,
            resolution_status=resolution_status,
            is_authoritative=is_authoritative,
            flags=am_flags,
            abstention_reasons=ordered_step_reasons,
            evidence_reference=am.source_reference,
            rationale=rationale,
        )
        sort_key = (
            am.effective_date is None,
            am.effective_date or date.max,
            am.created_at,
            am.amendment_id,
        )
        raw_steps.append((sort_key, step))

    # Load standalone persisted DocumentRelationship AMENDS/SUPERSEDES rows targeting this doc.
    rel_offset = 0
    while True:
        rel_batch = list_relationships(db, offset=rel_offset, limit=200, document_id=document_id)
        for rel in rel_batch:
            if rel.target_document_id != document_id:
                continue
            if rel.relationship_type not in {
                GraphEdgeType.AMENDS.value,
                GraphEdgeType.SUPERSEDES.value,
            }:
                continue
            meta = dict(rel.relationship_metadata or {})
            linked_am_id = meta.get("amendment_id")
            if isinstance(linked_am_id, str) and linked_am_id in seen_amendment_ids:
                continue
            if (rel.evidence_id, rel.relationship_type, rel.target_clause_id) in seen_am_signatures:
                continue
            if norm_clause is not None:
                if (
                    rel.target_clause_id != norm_clause
                    and rel.relationship_type != GraphEdgeType.SUPERSEDES.value
                ):
                    continue

            ev = get_evidence_by_id(db, rel.evidence_id)
            ev_doc = get_document_by_id(db, ev.document_id) if ev is not None else None
            src_doc_id = rel.source_document_id or (
                ev.document_id if ev is not None else document_id
            )
            src_doc_obj = get_document_by_id(db, src_doc_id)
            prov_ok, prov_reasons = (
                verify_evidence_provenance(
                    db,
                    document_id=ev.document_id,
                    evidence_id=ev.evidence_id,
                    evidence=ev,
                    document=ev_doc,
                )
                if ev is not None
                else (False, [AbstentionReasonCode.NO_EVIDENCE])
            )
            if src_doc_obj is not None and bool(src_doc_obj.injection_flagged):
                prov_ok = False
                prov_reasons = [*prov_reasons, AbstentionReasonCode.INJECTION_SUSPECTED]

            eff_dt: date | None = None
            raw_eff = meta.get("effective_date")
            if isinstance(raw_eff, str) and raw_eff.strip():
                eff_dt, _ = _parse_single_date(raw_eff)

            exp_dt: date | None = None
            raw_exp = meta.get("expiry_date")
            if isinstance(raw_exp, str) and raw_exp.strip():
                exp_dt, _ = _parse_single_date(raw_exp)

            ordered_rel_reasons, _ = order_abstention_reasons(prov_reasons)
            is_auth_rel = prov_ok
            if AbstentionReasonCode.INJECTION_SUSPECTED in ordered_rel_reasons:
                rel_status = "injection_rejected"
            elif not is_auth_rel:
                rel_status = "unresolved"
            elif eff_dt is not None and as_of_date is not None and as_of_date < eff_dt:
                rel_status = "authoritative_pending"
            elif exp_dt is not None and as_of_date is not None and exp_dt < as_of_date:
                rel_status = "authoritative_expired"
            else:
                rel_status = "authoritative_relationship"

            all_reasons.extend(ordered_rel_reasons)
            step = DocumentAmendmentLineageStep(
                step_order=0,
                source_kind="document_relationship",
                amendment_id=None,
                relationship_id=rel.relationship_id,
                source_document_id=src_doc_id,
                source_filename=_doc_filename(src_doc_id) or src_doc_id,
                target_document_id=document_id,
                target_filename=doc.filename,
                relationship_type=GraphEdgeType(rel.relationship_type),
                relationship_basis=RelationshipBasis(rel.relationship_basis),
                operation=None,
                scope="clause" if rel.target_clause_id else "full_document",
                target_clause=rel.target_clause_id,
                effective_date=eff_dt,
                expiry_date=exp_dt,
                resolution_status=rel_status,
                is_authoritative=is_auth_rel,
                flags=[],
                abstention_reasons=ordered_rel_reasons,
                evidence_reference=rel.evidence_reference,
                rationale="Persisted semantic relationship targeting document.",
            )
            sort_key = (eff_dt is None, eff_dt or date.max, rel.created_at, rel.relationship_id)
            raw_steps.append((sort_key, step))

        if len(rel_batch) < 200:
            break
        rel_offset += len(rel_batch)

    raw_steps.sort(key=lambda item: item[0])
    ordered_steps: list[DocumentAmendmentLineageStep] = []
    for idx, (_key, step) in enumerate(raw_steps):
        ordered_steps.append(step.model_copy(update={"step_order": idx}))

    ordered_all_reasons, _ = order_abstention_reasons(all_reasons if ordered_steps else [])
    authoritative_count = sum(1 for step in ordered_steps if step.is_authoritative)
    unresolved_count = len(ordered_steps) - authoritative_count

    return DocumentAmendmentLineageResponse(
        document_id=UUID(doc.document_id),
        filename=doc.filename,
        document_effective_date=doc_effective_date,
        as_of_date=as_of_date,
        clause_id=norm_clause,
        total_steps=len(ordered_steps),
        authoritative_count=authoritative_count,
        unresolved_count=unresolved_count,
        lineage_steps=ordered_steps,
        unresolved_amendments=unresolved_schemas,
        flags=all_flags,
        abstention_reasons=ordered_all_reasons,
    )
