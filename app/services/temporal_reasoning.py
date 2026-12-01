"""Deterministic amendment extraction, supersession validation, and temporal reasoning."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any
from uuid import UUID, uuid4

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
    list_amendments_for_target,
    save_amendments,
)
from app.repositories.claims import get_claim_by_id, get_claims_by_document, list_claims
from app.repositories.documents import find_documents_by_reference, get_document_by_id
from app.repositories.evidence import get_evidence_by_document, get_evidence_by_id
from app.schemas.amendments import (
    AmendmentExtractionResponse,
    AmendmentRecordSchema,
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
from app.services.normalization import (
    normalize_date_expression,
    normalize_money_expression,
    normalize_name,
    normalize_percentage_expression,
    normalize_quantity_expression,
)
from app.services.relationship_validation import validate_and_create_relationship

_EXPLICIT_EFFECTIVE_MARKER_RE = re.compile(
    r"\b(?:effective\s*(?:date|from|on|as\s+of|[:\-])|takes?\s+effect\s+(?:on|from)|"
    r"in\s+force\s+(?:from|as\s+of))\b",
    re.IGNORECASE,
)

_EFFECTIVE_SEGMENT_RE = re.compile(
    r"(?:\beffective\s+(?:date\s*(?:is|:)?\s*|from\s+|on\s+|as\s+of\s+)|\beffective\s*[:\-]\s*|"
    r"\btakes?\s+effect\s+(?:on\s+|from\s+)|"
    r"\bin\s+force\s+(?:from\s+|as\s+of\s+))"
    r"([^.;\n]+?)(?=\s*(?:\b(?:until|through|expir(?:es?|ing|y)|for|to|replacing|replaces|amending|amends)\b|[.;\n()]|$))",
    re.IGNORECASE,
)

_EFFECTIVE_COMMA_FALLBACK_RE = re.compile(
    r"(?:\beffective\s+(?:from\s+|on\s+|as\s+of\s+|date\s*[:\-]?\s*)|\beffective\s*[:\-]\s*|"
    r"\btakes?\s+effect\s+(?:on\s+|from\s+))"
    r"((?:[A-Za-z]+\s+\d{1,2},?\s+\d{4})|(?:\d{1,2}\s+[A-Za-z]+,?\s+\d{4})|(?:\d{4}[-/]\d{2}[-/]\d{2})|(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}))",
    re.IGNORECASE,
)

_EXPIRY_SEGMENT_RE = re.compile(
    r"(?:\bexpir(?:es?|ing)\s+(?:on\s+)?|\bexpiry\s+date\s*(?:is|:)?\s*|"
    r"\bvalid\s+(?:until|through)\s+|\buntil\s+|\bthrough\s+)"
    r"((?:[A-Za-z]+\s+\d{1,2},?\s+\d{4})|(?:\d{1,2}\s+[A-Za-z]+,?\s+\d{4})|(?:\d{4}[-/]\d{2}[-/]\d{2})|(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}))",
    re.IGNORECASE,
)

_CLAUSE_RE = re.compile(
    r"\b(?:clause|section|article|paragraph|rule|item)\s+([A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*)\b",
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
_TARGET_DOC_PHRASE_RE = re.compile(
    r"\b(?:amendment\s+(?:no\.?\s*\d+\s+|\d+\s+)?to|amends?|modifies?|replaces?|supersedes?|"
    r"deletes?\s+(?:clause|section|article)\s+[A-Za-z0-9.]+\s+(?:of|in|from)|"
    r"adds?\s+(?:clause|section|article)\s+[A-Za-z0-9.]+\s+to|"
    r"(?:clause|section|article)\s+[A-Za-z0-9.]+\s+of)\s+"
    r"(?:the\s+)?([A-Za-z0-9][A-Za-z0-9 _\-().]{2,80}?"
    r"(?:Policy|Agreement|Contract|Standard|Handbook|Regulation|Guidelines?|Manual|Code|Document|"
    r"[A-Za-z0-9_\-]+\.(?:txt|pdf|docx)))",
    re.IGNORECASE,
)

_ENTITY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("employees", re.compile(r"\b(?:employees?|staff|personnel|workers?)\b", re.IGNORECASE)),
    ("contractors", re.compile(r"\bcontractors?\b", re.IGNORECASE)),
    ("managers", re.compile(r"\bmanagers?\b", re.IGNORECASE)),
    ("vendor", re.compile(r"\bvendor\b", re.IGNORECASE)),
    ("client", re.compile(r"\bclient\b", re.IGNORECASE)),
    ("company", re.compile(r"\bcompany\b", re.IGNORECASE)),
)

_ATTRIBUTE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("remote_work_days", re.compile(r"\bremote\s+work(?:\s+days?)?\b", re.IGNORECASE)),
    ("probation_period", re.compile(r"\bprobation(?:\s+period)?\b", re.IGNORECASE)),
    ("notice_period", re.compile(r"\bnotice(?:\s+period)?\b", re.IGNORECASE)),
    (
        "per_diem",
        re.compile(r"\b(?:per\s+diem|daily\s+meal\s+allowance|meal\s+allowance)\b", re.IGNORECASE),
    ),
    ("expense_limit", re.compile(r"\bexpense\s+(?:limit|cap|reimbursement)\b", re.IGNORECASE)),
    ("annual_leave", re.compile(r"\b(?:annual\s+leave|vacation\s+days?|pto)\b", re.IGNORECASE)),
    ("working_hours", re.compile(r"\bworking\s+hours\b", re.IGNORECASE)),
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


def _entities_compatible(left_entity: str | None, right_entity: str | None) -> bool:
    l_norm = normalize_name(left_entity or "")
    r_norm = normalize_name(right_entity or "")
    if not l_norm or not r_norm:
        return False
    if l_norm == r_norm:
        return True
    aliases = {
        "staff": "employees",
        "employee": "employees",
        "worker": "employees",
        "workers": "employees",
        "contractor": "contractors",
        "manager": "managers",
    }
    return aliases.get(l_norm, l_norm) == aliases.get(r_norm, r_norm)


def _load_all_document_evidence(db: Session, document_id: str) -> list[EvidenceRecord]:
    results: list[EvidenceRecord] = []
    offset = 0
    batch_size = 200
    while True:
        batch = get_evidence_by_document(db, document_id, offset=offset, limit=batch_size)
        results.extend(batch)
        if len(batch) < batch_size:
            break
        offset += batch_size
    return results


def _load_all_document_claims(db: Session, document_id: str) -> list[ExtractedClaim]:
    results: list[ExtractedClaim] = []
    offset = 0
    batch_size = 200
    while True:
        batch = get_claims_by_document(db, document_id, offset=offset, limit=batch_size)
        results.extend(batch)
        if len(batch) < batch_size:
            break
        offset += batch_size
    return results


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
        if is_eff_cat and eff_dt is None and AmendmentFlag.DATE_MISSING not in flags:
            dt, ambig = _parse_single_date(ev.evidence_text)
            if ambig:
                reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
            elif dt is not None:
                eff_dt = dt

        if AmendmentFlag.DATE_MISSING in flags and has_eff_phrase:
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


def _extract_target_reference(text: str) -> str:
    paren = _PAREN_FILENAME_RE.search(text)
    if paren:
        return paren.group(1).strip()

    fname = _FILENAME_RE.search(text)
    if fname:
        return fname.group(1).strip()

    phrase = _TARGET_DOC_PHRASE_RE.search(text)
    if phrase:
        candidate = phrase.group(1).strip(" .,:;()")
        candidate = re.sub(r"^(?:the|a|an)\s+", "", candidate, flags=re.IGNORECASE)
        return candidate.strip()

    return ""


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
    else:
        scope = "ambiguous"
        flags.append(AmendmentFlag.SCOPE_VAGUE)

    target_ref = _extract_target_reference(text)
    target_doc_id: str | None = None
    if target_ref:
        matches = find_documents_by_reference(
            db,
            target_ref,
            exclude_document_id=source_doc.document_id,
        )
        if len(matches) == 1:
            target_doc_id = matches[0].document_id
        else:
            flags.append(AmendmentFlag.TARGET_UNRESOLVED)
    else:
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
            clause_meta = _normalize_clause(
                str((target_claim.claim_metadata or {}).get("clause_id", ""))
            )
            if target_clause and clause_meta == target_clause:
                if entity is None:
                    entity = target_claim.subject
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
) -> AmendmentExtractionResponse:
    """Extract, validate, and persist amendments from a document without mutating sources."""
    doc = get_document_by_id(db, document_id)
    if doc is None:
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
        for ev in evidences:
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
            candidates_to_save.append(rec)
            for flag in flags:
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
                meta: dict[str, Any] = {
                    "amendment_id": rec.amendment_id,
                    "operation": rec.operation,
                    "scope": rec.scope,
                    "effective_date": rec.effective_date.isoformat(),
                }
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
    for flag in all_flags:
        if flag in {AmendmentFlag.SCOPE_VAGUE, AmendmentFlag.TARGET_UNRESOLVED}:
            abstention_reasons.append(AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS)
        elif flag == AmendmentFlag.DATE_MISSING:
            abstention_reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
        elif flag == AmendmentFlag.AUTHORITY_UNLINKED:
            abstention_reasons.append(AbstentionReasonCode.AUTHORITY_UNKNOWN)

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

    ent_ok = _entities_compatible(claim.subject, entity)
    attr_candidates = [
        claim.predicate,
        str((claim.claim_metadata or {}).get("attribute", "")),
        str((claim.claim_metadata or {}).get("topic", "")),
    ]
    attr_ok = any(_attributes_compatible(cand, attribute) for cand in attr_candidates if cand)
    if ent_ok and attr_ok:
        return True

    # Also match claim_text phrase when predicate is generic like "entitled_to" or "is"
    norm_text = _normalize_attr(claim.claim_text)
    attr_norm = _normalize_attr(attribute)
    if ent_ok and attr_norm and attr_norm in norm_text:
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
        return ent_match and attr_match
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
        # Discover candidate base documents holding matching claims (non-amendments first).
        all_claims = list_claims(db, limit=1000)
        matching_doc_ids = {
            c.document_id
            for c in all_claims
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

    # Detect same-date conflicts among clean amendments effective on or before as_of_date
    by_effective_date: dict[date, list[AmendmentRecord]] = defaultdict(list)
    for am in clean_candidates:
        if am.effective_date is not None and am.effective_date <= request.as_of_date:
            by_effective_date[am.effective_date].append(am)

    conflicting_ids: set[str] = set()
    for eff_dt, same_date_group in sorted(by_effective_date.items()):
        if len(same_date_group) > 1:
            distinct_effects = {
                (am.operation, am.new_value, am.unit, am.scope, am.target_clause)
                for am in same_date_group
            }
            if len(distinct_effects) > 1:
                _add_flag(AmendmentFlag.CONFLICTING_SAME_DATE)
                for am in same_date_group:
                    conflicting_ids.add(am.amendment_id)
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
    amendments = list_amendments_for_target(db, target_document_id=doc.document_id)
    applicable_clean: list[AmendmentRecord] = []
    for am in amendments:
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

        if am.flags or am.effective_date is None:
            for raw_fl in am.flags or []:
                if raw_fl in {
                    AmendmentFlag.SCOPE_VAGUE.value,
                    AmendmentFlag.TARGET_UNRESOLVED.value,
                }:
                    reasons.append(AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS)
                elif raw_fl == AmendmentFlag.DATE_MISSING.value:
                    reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
                elif raw_fl == AmendmentFlag.AUTHORITY_UNLINKED.value:
                    reasons.append(AbstentionReasonCode.AUTHORITY_UNKNOWN)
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
                    f"Flagged amendment {am.amendment_id} creates uncertainty for this claim."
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
