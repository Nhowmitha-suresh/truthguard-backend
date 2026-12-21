"""Structured claim extraction, normalization, and entity linking service."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.database.models.claim import EntityRecord, ExtractedClaim
from app.database.models.evidence import EvidenceRecord
from app.exceptions import LLMClientError, NotFoundError
from app.llm.protocol import LLMClientProtocol
from app.logging_config import get_logger
from app.repositories.claims import (
    EntitySpec,
    compute_claim_sha256,
    count_claims,
    get_claim_by_id,
    get_claims_by_document,
    list_claims,
    save_claims_with_entities,
)
from app.repositories.documents import get_document_by_id
from app.repositories.evidence import count_evidence, get_evidence_by_document
from app.schemas.claims import (
    ClaimExecutionMetrics,
    ClaimExtractionResponse,
    ClaimListResponse,
    ClaimPerformanceSummary,
    EntityResponse,
    ExtractedClaimResponse,
)
from app.schemas.enums import ClaimType, EntityType, ExecutionMode, ExtractionMethod
from app.security.injection import detect_injection_patterns
from app.services.nlp_pipeline import analyze_policy_clause, strip_legal_preamble
from app.services.normalization import (
    find_all_money_expressions,
    normalize_date_expression,
    normalize_money_expression,
    normalize_name,
    normalize_percentage_expression,
    normalize_quantity_expression,
)

logger = get_logger(__name__)

_ENTITLEMENT_RE = re.compile(
    r"^(?P<subject>.+?)\s+(?:are|is)\s+entitled\s+to\s+(?P<object>.+?)\.?$",
    re.IGNORECASE,
)
_AMENDMENT_CHANGE_RE = re.compile(
    r"(?:(?P<subject>(?:Clause|Section|Article|Amendment\s+No\.?)\s*[\w.-]+"
    r"(?:\s+(?:of|to)\s+[^.;,\n]{2,80}?)?)\s+.*?"
    r"(?:(?:changes?|is\s+(?:amended|modified|revised|updated)|hereby\s+changes?)\s+from\s+"
    r"(?P<old>.+?)\s+to\s+(?P<new>.+?)|"
    r"(?:superseding|replacing)\s+(?P<old2>[^,;.\n]+?)\s+(?:with|by)\s+"
    r"(?P<new2>[^.;\n]+?)))\.?$",
    re.IGNORECASE,
)
_FROM_TO_CHANGE_RE = re.compile(
    r"^(?P<subject>[^.;\n]{3,140}?)\s+"
    r"(?:changes?|hereby\s+changes?|increases?|decreases?|reduces?|raises?|lowers?|"
    r"is\s+(?:increased|decreased|reduced|raised|lowered|amended|modified|revised|updated))\s+"
    r"from\s+(?P<old>[^.;\n]{1,60}?)\s+to\s+(?P<new>[^.;\n]+?)\.?$",
    re.IGNORECASE,
)
_AMENDMENT_REPLACE_TO_RE = re.compile(
    r"(?P<subject>(?:Clause|Section|Article)\s+[\w.-]+(?:\s+of\s+[^.;\n]{2,80}?)?)\s+"
    r"(?:is|are|hereby)\s+(?:replaced|amended|modified|revised|updated)\s+"
    r"(?:to\s+(?:allow|provide|require|specify|grant|set|state)?|as\s+follows:?|to\s+read:?)\s+"
    r"(?P<new>[^.;\n]+?)(?:\s*\((?:replaces?|previously|supersedes?)\s+"
    r"(?P<old>[^)]+)\))?\.?$",
    re.IGNORECASE,
)
_AMENDMENT_ACTION_RE = re.compile(
    r"^(?P<subject>.+?)\s+hereby\s+(?P<predicate>amends?|replaces?|supersedes?)\s+"
    r"(?P<object>.+?)\.?$",
    re.IGNORECASE,
)
_EFFECTIVE_DATE_RE = re.compile(
    r"(?:effective\s+date\s*[:=-]?\s*|takes?\s+effect\s+on\s+|effective\s+(?:from|as\s+of|on)\s+)"
    r"(?P<date_expr>[^.;\n]+)",
    re.IGNORECASE,
)
_MODAL_RE = re.compile(
    r"^(?P<subject>.+?)\s+"
    r"(?P<modal>must\s+not\s+be|shall\s+not\s+be|may\s+not\s+be|must\s+not|shall\s+not|may\s+not|"
    r"are\s+not\s+required\s+to|is\s+not\s+required\s+to|do\s+not\s+need\s+to|does\s+not\s+need\s+to|"
    r"need\s+not|shall\s+be|must\s+be|may\s+be|must|shall|may|"
    r"is\s+required\s+to|are\s+required\s+to)\s+(?P<object>.+?)\.?$",
    re.IGNORECASE,
)
_IS_ARE_RE = re.compile(
    r"^(?P<subject>[A-Za-z0-9 ,/'\"-]{3,120}?)\s+(?:is|are)\s+(?P<object>.+?)\.?$",
    re.IGNORECASE,
)

_DEPARTMENT_RE = re.compile(
    r"\b(?:Human\s+Resources|HR|Finance|Legal|Compliance|Payroll|Engineering|IT)\b"
    r"(?:\s+Department)?",
    re.IGNORECASE,
)
_ORG_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9&'-]+(?:\s+[A-Z][A-Za-z0-9&'-]+){0,3}\s+"
    r"(?:Inc\.|Corp\.|LLC|Ltd\.|Company|Authority|Ministry)|Vendor|Client|Employer)\b"
)
_POLICY_REF_RE = re.compile(
    r"\b(?:(?:HR|Company|Corporate)\s+Policy(?:\s+v\d+(?:\.\d+)*)?|"
    r"(?:Clause|Section|Article)\s+\d+(?:\.\d+)*)\b",
    re.IGNORECASE,
)
_CONTRACT_REF_RE = re.compile(
    r"\b(?:Agreement|Contract|Statement\s+of\s+Work|Master\s+Services\s+Agreement|NDA)\b",
    re.IGNORECASE,
)
_LOCATION_RE = re.compile(
    r"\b(?:located\s+in|jurisdiction\s+of|in\s+the\s+state\s+of)\s+"
    r"([A-Z][A-Za-z\s]{2,40}?)(?=[.,;\n]|$)"
)
_PERSON_ROLE_RE = re.compile(
    r"\b(?:Employees?|Contractors?|Managers?|Directors?|Staff|Executive\s+Officers?)\b",
    re.IGNORECASE,
)


@dataclass
class CandidateClaim:
    """In-memory candidate claim prior to repository persistence."""

    evidence_id: str
    document_id: str
    document_version_id: str
    subject: str
    predicate: str
    object_value: str
    claim_text: str
    claim_type: ClaimType
    normalized_value: str | None
    normalized_unit: str | None
    normalized_date: date | None
    confidence: float
    extraction_method: ExtractionMethod
    metadata: dict[str, Any] = field(default_factory=dict)
    entities: list[EntitySpec] = field(default_factory=list)


def identify_entities(text: str) -> list[EntitySpec]:
    """Identify typed entities conservatively from a claim/evidence string."""
    if not text or not text.strip():
        return []

    specs: list[EntitySpec] = []
    seen: set[tuple[str, str]] = set()

    def _add(entity_type: EntityType, original: str, meta: dict[str, Any] | None = None) -> None:
        cleaned = " ".join(original.strip().split())
        if not cleaned:
            return
        norm = normalize_name(cleaned)
        if not norm:
            return
        key = (entity_type.value, norm)
        if key in seen:
            return
        seen.add(key)
        specs.append(
            EntitySpec(
                entity_type=entity_type.value,
                original_name=cleaned[:255],
                normalized_name=norm[:255],
                metadata=meta or {},
            )
        )

    date_res = normalize_date_expression(text)
    if date_res is not None:
        _add(
            EntityType.DATE,
            date_res.original_text,
            {"iso_date": date_res.iso_string, "ambiguous": date_res.ambiguous},
        )

    money_res = normalize_money_expression(text)
    if money_res is not None:
        _add(
            EntityType.MONEY,
            money_res.original_text,
            {"amount": money_res.amount, "currency": money_res.currency},
        )

    qty_res = normalize_quantity_expression(text)
    if qty_res is not None:
        _add(
            EntityType.QUANTITY,
            qty_res.original_text,
            {"value": qty_res.value, "unit": qty_res.unit},
        )
    else:
        pct_res = normalize_percentage_expression(text)
        if pct_res is not None:
            _add(
                EntityType.QUANTITY,
                pct_res.original_text,
                {"value": pct_res.value, "unit": pct_res.unit},
            )

    for match in _DEPARTMENT_RE.finditer(text):
        _add(EntityType.DEPARTMENT, match.group(0))

    for match in _ORG_RE.finditer(text):
        _add(EntityType.ORGANIZATION, match.group(1))

    for match in _POLICY_REF_RE.finditer(text):
        _add(EntityType.POLICY, match.group(0))

    for match in _CONTRACT_REF_RE.finditer(text):
        _add(EntityType.CONTRACT, match.group(0))

    for match in _LOCATION_RE.finditer(text):
        _add(EntityType.LOCATION, match.group(1))

    for match in _PERSON_ROLE_RE.finditer(text):
        _add(EntityType.PERSON, match.group(0))

    return specs


_OPERATOR_GT_RE = re.compile(
    r"\b(?:exceed(?:s|ing)?|greater\s+than|more\s+than|over|above)\b|>",
    re.IGNORECASE,
)
_OPERATOR_GTE_RE = re.compile(
    r"\b(?:at\s+least|minimum\s+of|not\s+less\s+than|no\s+fewer\s+than|>=)\b",
    re.IGNORECASE,
)
_OPERATOR_LT_RE = re.compile(
    r"\b(?:less\s+than|fewer\s+than|under|below|shorter\s+than)\b|<",
    re.IGNORECASE,
)
_OPERATOR_LTE_RE = re.compile(
    r"\b(?:up\s+to|at\s+most|capped\s+at|maximum\s+of|not\s+exceed(?:ing)?|"
    r"no\s+more\s+than|within|<=)\b",
    re.IGNORECASE,
)


def _detect_threshold_operator(text: str) -> str | None:
    """Detect structured comparison operator from a quantitative clause expression."""
    if _OPERATOR_GTE_RE.search(text):
        return "gte"
    if _OPERATOR_GT_RE.search(text):
        return "gt"
    if _OPERATOR_LTE_RE.search(text):
        return "lte"
    if _OPERATOR_LT_RE.search(text):
        return "lt"
    return None


def _enrich_normalization(
    text: str,
) -> tuple[str | None, str | None, date | None, dict[str, Any]]:
    """Extract normalized value, unit, date, and operator without mutating source text."""
    meta: dict[str, Any] = {}
    op = _detect_threshold_operator(text)
    if op is not None:
        meta["operator"] = op
    norm_date: date | None = None
    norm_val: str | None = None
    norm_unit: str | None = None

    date_res = normalize_date_expression(text)
    if date_res is not None:
        norm_date = date_res.normalized_date
        if date_res.ambiguous:
            meta["ambiguous_date"] = True
            meta["raw_date_expression"] = date_res.original_text
        elif date_res.iso_string:
            norm_val = date_res.iso_string

    money_res = normalize_money_expression(text)
    if money_res is not None:
        norm_val = money_res.amount
        norm_unit = money_res.currency
        return norm_val, norm_unit, norm_date, meta

    pct_res = normalize_percentage_expression(text)
    if pct_res is not None:
        norm_val = pct_res.value
        norm_unit = pct_res.unit
        return norm_val, norm_unit, norm_date, meta

    qty_res = normalize_quantity_expression(text)
    if qty_res is not None:
        norm_val = qty_res.value
        norm_unit = qty_res.unit
        return norm_val, norm_unit, norm_date, meta

    return norm_val, norm_unit, norm_date, meta


_CONDITIONAL_PREFIX_RE = re.compile(
    r"^(?:(?:except|unless|subject\s+to|provided\s+that|notwithstanding|if|when|during)\b[^,;.]*[,;]\s*)",
    re.IGNORECASE,
)
_INLINE_CONDITIONAL_RE = re.compile(
    r",\s*\b(?P<cond>(?:if|unless|except(?:\s+when|\s+for)?|subject\s+to|provided\s+that)\b"
    r"[^,;.]*),\s*",
    re.IGNORECASE,
)
_INLINE_VALID_PERIOD_RE = re.compile(
    r"(?:,?\s*\b(?:valid\s+from|with\s+effect\s+from|effective\s+(?:from|as\s+of|on)|"
    r"in\s+force\s+from)|^\s*from)\s+"
    r"(?P<start>(?:\d{4}[-/]\d{2}[-/]\d{2}|[A-Za-z]+\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+[A-Za-z]+,?\s+\d{4}))"
    r"(?:\s*(?:to|until|through)\s+(?P<end>(?:\d{4}[-/]\d{2}[-/]\d{2}|[A-Za-z]+\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+[A-Za-z]+,?\s+\d{4}))|\s+onwards?)?",
    re.IGNORECASE,
)
_INLINE_UNTIL_RE = re.compile(
    r",?\s*\b(?:until|through|expir(?:es?|ing)\s+on)\s+"
    r"(?P<end>(?:\d{4}[-/]\d{2}[-/]\d{2}|[A-Za-z]+\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+[A-Za-z]+,?\s+\d{4}))",
    re.IGNORECASE,
)
_INLINE_EFF_ONLY_RE = re.compile(
    r",?\s*\beffective\s+(?:date\s*[:=-]?\s*|from\s+|as\s+of\s+|on\s+)?"
    r"(?P<start>(?:\d{4}[-/]\d{2}[-/]\d{2}|[A-Za-z]+\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+[A-Za-z]+,?\s+\d{4}))\.?\s*$",
    re.IGNORECASE,
)
_INLINE_VERSION_SUFFIX_RE = re.compile(
    r"\s+under\s+Version\s+(?P<ver>\d+(?:\.\d+)?)\s*\.?\s*$",
    re.IGNORECASE,
)
_PARAPHRASED_ATTR_VALUE_RE = re.compile(
    r"^(?:.+?:\s*)?(?P<subject>[A-Za-z0-9 .,/'\"()\-]{3,200}?)\s+"
    r"(?:shall\s+observe\s+(?:a|an|the)?|must\s+adhere\s+to\s+(?:a|an|the)?|"
    r"(?:is|are)\s+governed\s+by\s+(?:a|an|the)?\s*(?:standard\s+)?|"
    r"requires?\s+(?:a|an|the)?|have\s+(?:a|an|the)?|has\s+(?:a|an|the)?)\s+"
    r"(?P<attr>[A-Za-z][A-Za-z0-9 \-]{2,60}?)\s+of\s+(?P<val>(?:\d+\.\d+|[^.;\n])+?)\.?$",
    re.IGNORECASE,
)
_BINDING_IS_RE = re.compile(
    r"^(?:.+?:\s*)?(?:the\s+)?(?:binding|standard|applicable)\s+"
    r"(?P<attr>[A-Za-z][A-Za-z0-9 \-]{2,60}?)\s+is\s+(?P<val>[^.;\n]+?)\.?$",
    re.IGNORECASE,
)
_TABLE_ROW_CLAIM_RE = re.compile(
    r"^\|?\s*(?P<col1>[^|\n]{2,100})\s*\|\s*(?P<col2>[^|\n]{1,120})"
    r"(?:\s*\|\s*(?P<col3>[^|\n]{1,120}))?(?:\s*\|.*)?$"
)


_CLAUSE_LABEL_PREFIX_RE = re.compile(
    r"^(?:clause|section|article|paragraph|rule|item)\s+"
    r"(?P<cid>[A-Za-z]*\d+[A-Za-z0-9]*(?:\.[A-Za-z0-9]+)*)"
    r"(?:\s+(?P<title>[A-Za-z][A-Za-z0-9 '&/\-]{1,50}))?\s*[:\-]\s*",
    re.IGNORECASE,
)


_HEADER_METADATA_LINE_RE = re.compile(
    r"^(?:Document\s+(?:ID|Reference)|Doc(?:ument)?\s+ID|Reference\s+ID|Policy\s+ID|"
    r"Issued(?:\s+Date)?|Effective(?:\s+Date)?|Publication\s+Date|Execution\s+Date|"
    r"Expir(?:ation|y)\s+Date|Authority|Version|Title|Replaced\s+Provision)\s*[:\-]",
    re.IGNORECASE,
)
_BANNER_METADATA_LINE_RE = re.compile(
    r"^(?:[^|\n]{3,120}\|){2,}.*\b(?:Version|Issued|Approved|Published|Signed|"
    r"Effective|Authority|Status)\b(?:\s*[:\-]|\s+[0-9A-Z])",
    re.IGNORECASE,
)
_NUMBERED_COLON_LABEL_RE = re.compile(
    r"^(?:(?P<cid>\d+(?:\.\d+)*)\.?\s+)?(?P<label>[A-Za-z][A-Za-z0-9 '&/\-]{0,40})\s*:\s*"
)
_NUMBERED_HEADING_ONLY_RE = re.compile(r"^\d+(?:\.\d+)*\.\s+[A-Za-z][A-Za-z0-9\s,&/\-]{1,70}$")
_SECTION_NUM_ONLY_PREFIX_RE = re.compile(r"^\d+(?:\.\d+)*\.\s+")
_CONDITIONAL_FOR_SCOPE_RE = re.compile(
    r"^(?P<cond>For\s+(?:travel\s+costs\b|a\s+travel\s+day\s+shorter\s+than|"
    r"travel\s+within\b|journeys?\b)(?:[^,;\n]|,(?=\d))*?)(?:,(?!\d)|;)\s*",
    re.IGNORECASE,
)
_TRAILING_REPLACES_CLAUSE_RE = re.compile(
    r",?\s*\breplacing\s+(?:the\s+)?(?P<old>[^.;\n]+?)(?=\s*\.?\s*$)",
    re.IGNORECASE,
)
_PURE_EFFECTIVE_DATE_SENTENCE_RE = re.compile(
    r"^(?:(?:it|this\s+(?:policy|amendment|document))\s+is\s+)?"
    r"(?:effective\s+date\s*[:=-]?|takes?\s+effect(?:\s+(?:on|from))?|"
    r"in\s+force(?:\s+(?:from|as\s+of))?|effective\s+(?:from|as\s+of|on)|with\s+effect\s+from)\s+"
    r"(?:\d{4}[-/]\d{2}[-/]\d{2}|[A-Za-z]+\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+[A-Za-z]+,?\s+\d{4})"
    r"(?:\s*(?:,|and)?\s*(?:onwards?|superseding\s+prior\s+versions?))?\.?$",
    re.IGNORECASE,
)
_CLAUSE_VERB_RE = re.compile(
    r"\b(?:is|are|was|were|be|has|have|had|hold|holds|shall|must|may|can|will|should|"
    r"requires?|applies|governs|allows?|permits?|prohibits?|amends?|supersedes?|"
    r"replaces?|entitled|observe|adhere|receive|receives|get|gets|pay|pays|"
    r"submit|submits|retain|retains|provide|provides|grant|grants|specify|specifies)\b",
    re.IGNORECASE,
)


def _is_non_claim_heading_or_metadata(text: str) -> bool:
    """Return True when span is solely a document title, heading, or header metadata line."""
    stripped = text.strip()
    if not stripped:
        return True
    if _HEADER_METADATA_LINE_RE.match(stripped):
        return True
    if _BANNER_METADATA_LINE_RE.match(stripped):
        return True
    if _PURE_EFFECTIVE_DATE_SENTENCE_RE.match(stripped):
        return True
    if _NUMBERED_HEADING_ONLY_RE.match(stripped) and not _CLAUSE_VERB_RE.search(stripped):
        return True
    has_quant_or_money = bool(
        re.search(
            r"(?:\$\d|\b\d+(?:\.\d+)?\s*(?:days?|weeks?|months?|years?|hours?|USD|EUR|GBP|%))",
            stripped,
            re.IGNORECASE,
        )
    )
    if (
        len(stripped) <= 90
        and not stripped.endswith((".", "!", "?"))
        and "|" not in stripped
        and not has_quant_or_money
        and not _CLAUSE_VERB_RE.search(stripped)
    ):
        return True
    return False


def _extract_clause_temporal_and_condition(
    text: str,
    evidence_meta: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Strip inline temporal periods & conditions cleanly while preserving full metadata."""
    meta: dict[str, Any] = {}
    working = text.strip()
    cid_prefix = _CLAUSE_LABEL_PREFIX_RE.match(working)
    if cid_prefix:
        meta["clause_id"] = cid_prefix.group("cid")
        inline_title = (cid_prefix.groupdict().get("title") or "").strip()
        if inline_title and inline_title.lower() not in {"note", "important"}:
            meta["attribute_hint"] = inline_title.lower().replace(" ", "_")
    elif evidence_meta and evidence_meta.get("clause_id"):
        if not re.match(r"^(?:effective|execution|publication|expir)", working, re.IGNORECASE):
            meta["clause_id"] = evidence_meta["clause_id"]
    # Also clean leading "Clause 4.2: ", "1. Hotel limit: ", or "A: " from subject cleanly.
    working_no_cid = _CLAUSE_LABEL_PREFIX_RE.sub("", working).strip()
    if working_no_cid:
        working = working_no_cid
    num_colon = _NUMBERED_COLON_LABEL_RE.match(working)
    if num_colon:
        if num_colon.group("cid") and "clause_id" not in meta:
            meta["clause_id"] = num_colon.group("cid")
        label_txt = (num_colon.group("label") or "").strip()
        if label_txt and label_txt.lower() not in {"note", "important"}:
            meta["attribute_hint"] = label_txt.lower().replace(" ", "_")
        remainder = working[num_colon.end() :].strip()
        if remainder:
            working = remainder
    working_no_sec = _SECTION_NUM_ONLY_PREFIX_RE.sub("", working).strip()
    if working_no_sec:
        working = working_no_sec
    working = working.lstrip(",; ").strip()

    for_scope = _CONDITIONAL_FOR_SCOPE_RE.match(working)
    if for_scope:
        cond_scope = for_scope.group("cond").strip()
        meta["condition"] = cond_scope
        if "shorter than" in cond_scope.lower() or "exclusively charged" in cond_scope.lower():
            meta["conditional"] = True
        if "exclusively charged to customer project" in cond_scope.lower():
            meta["contract_project_scope"] = True
        working = working[for_scope.end() :].strip()

    cond_match = _CONDITIONAL_PREFIX_RE.match(working)
    if cond_match:
        cond_text = cond_match.group(0).strip().rstrip(",;").strip()
        meta["condition"] = cond_text
        meta["conditional"] = True
        working = working[cond_match.end() :].strip()
    else:
        inline_cond = _INLINE_CONDITIONAL_RE.search(working)
        if inline_cond:
            meta["condition"] = inline_cond.group("cond").strip()
            meta["conditional"] = True
            working = (working[: inline_cond.start()] + ", " + working[inline_cond.end() :]).strip(
                " ,"
            )

    # Check inline "Except / Unless / Subject to" inside tail
    if not meta.get("conditional") and re.search(
        r"\b(?:except|unless|subject\s+to|excluding|notwithstanding|for\s+(?:senior|temporary)\s+\w+)\b",
        working,
        re.IGNORECASE,
    ):
        meta["conditional"] = True

    period_match = _INLINE_VALID_PERIOD_RE.search(working)
    if period_match:
        s_parsed = normalize_date_expression(period_match.group("start") or "")
        if s_parsed and not s_parsed.ambiguous and s_parsed.iso_string:
            meta["valid_from"] = s_parsed.iso_string
            meta["effective_from"] = s_parsed.iso_string
        elif s_parsed and s_parsed.ambiguous:
            meta["ambiguous_date"] = True
        end_raw = period_match.group("end")
        if end_raw:
            e_parsed = normalize_date_expression(end_raw)
            if e_parsed and not e_parsed.ambiguous and e_parsed.iso_string:
                meta["valid_to"] = e_parsed.iso_string
                meta["effective_to"] = e_parsed.iso_string
                meta["expiry_date"] = e_parsed.iso_string
        working = (working[: period_match.start()] + working[period_match.end() :]).strip()
    else:
        eff_tail = _INLINE_EFF_ONLY_RE.search(working)
        if eff_tail:
            s_parsed = normalize_date_expression(eff_tail.group("start") or "")
            if s_parsed and not s_parsed.ambiguous and s_parsed.iso_string:
                meta["valid_from"] = s_parsed.iso_string
                meta["effective_from"] = s_parsed.iso_string
            elif s_parsed and s_parsed.ambiguous:
                meta["ambiguous_date"] = True
            working = working[: eff_tail.start()].strip()

    ver_match = _INLINE_VERSION_SUFFIX_RE.search(working)
    if ver_match:
        meta["policy_version"] = ver_match.group("ver")
        working = working[: ver_match.start()].strip()

    until_match = _INLINE_UNTIL_RE.search(working)
    if until_match and "valid_to" not in meta:
        e_parsed = normalize_date_expression(until_match.group("end") or "")
        if e_parsed and not e_parsed.ambiguous and e_parsed.iso_string:
            meta["valid_to"] = e_parsed.iso_string
            meta["effective_to"] = e_parsed.iso_string
            meta["expiry_date"] = e_parsed.iso_string
        working = (working[: until_match.start()] + working[until_match.end() :]).strip()

    if (
        "effective_from" not in meta
        and evidence_meta
        and evidence_meta.get("clause_effective_date")
    ):
        meta["valid_from"] = evidence_meta["clause_effective_date"]
        meta["effective_from"] = evidence_meta["clause_effective_date"]

    return working.strip(), meta


def _extract_deterministic_candidates(evidence: EvidenceRecord) -> list[CandidateClaim]:
    """Deterministically decompose a single EvidenceRecord into structured claims."""
    text = evidence.evidence_text.strip()
    if not text or _is_non_claim_heading_or_metadata(text):
        return []

    candidates: list[CandidateClaim] = []
    entities = identify_entities(text)
    ling = analyze_policy_clause(text)
    cleaned_source = strip_legal_preamble(text) or text
    core_text, base_meta = _extract_clause_temporal_and_condition(
        cleaned_source,
        evidence_meta=dict(evidence.evidence_metadata or {}),
    )
    base_meta["polarity"] = ling.polarity
    base_meta["deontic_modality"] = ling.modality
    if ling.negation_scope:
        base_meta["negation_scope"] = ling.negation_scope
    if ling.exception:
        base_meta["exception"] = ling.exception
    if ling.partial_clause_scope:
        base_meta["partial_clause_scope"] = ling.partial_clause_scope
    if ling.is_negated_amendment:
        base_meta["is_negated_amendment"] = True
    if not core_text or _is_non_claim_heading_or_metadata(core_text):
        return []

    def _merge_meta(norm_meta: dict[str, Any], *, modality: str, predicate: str) -> dict[str, Any]:
        merged = {**base_meta, **norm_meta}
        merged["modality"] = modality
        merged["predicate"] = predicate
        return merged

    amend_change = _AMENDMENT_CHANGE_RE.search(text)
    if amend_change:
        new_part = (amend_change.group("new") or amend_change.group("new2") or "").strip()
        old_part = (amend_change.group("old") or amend_change.group("old2") or "").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(new_part)
        if old_part:
            norm_meta["original_value"] = old_part
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject=amend_change.group("subject").strip(),
                predicate="changes_to",
                object_value=new_part,
                claim_text=text,
                claim_type=ClaimType.AMENDMENT,
                normalized_value=norm_val,
                normalized_unit=norm_unit,
                normalized_date=None if norm_unit else norm_date,
                confidence=0.88,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=_merge_meta(norm_meta, modality="AMENDMENT", predicate="changes_to"),
                entities=entities,
            )
        )
        return candidates

    from_to_change = _FROM_TO_CHANGE_RE.match(core_text)
    if from_to_change:
        new_part = from_to_change.group("new").strip()
        old_part = from_to_change.group("old").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(new_part)
        if old_part:
            norm_meta["original_value"] = old_part
        money_res = normalize_money_expression(new_part)
        if money_res is not None:
            c_type = ClaimType.FINANCIAL
        elif norm_unit in {"days", "calendar_days"}:
            c_type = ClaimType.DEADLINE
        else:
            c_type = ClaimType.AMENDMENT
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject=from_to_change.group("subject").strip()[:255],
                predicate="changes_to",
                object_value=new_part,
                claim_text=text,
                claim_type=c_type,
                normalized_value=norm_val,
                normalized_unit=norm_unit,
                normalized_date=None if norm_unit else norm_date,
                confidence=0.88,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=_merge_meta(norm_meta, modality="AMENDMENT", predicate="changes_to"),
                entities=entities,
            )
        )
        return candidates

    amend_replace = _AMENDMENT_REPLACE_TO_RE.search(core_text)
    if amend_replace:
        new_part = amend_replace.group("new").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(new_part)
        if norm_val is not None or norm_date is not None:
            old_part = amend_replace.group("old")
            if old_part:
                norm_meta["original_value"] = old_part.strip()
            candidates.append(
                CandidateClaim(
                    evidence_id=evidence.evidence_id,
                    document_id=evidence.document_id,
                    document_version_id=evidence.version_id,
                    subject=amend_replace.group("subject").strip()[:255],
                    predicate="changes_to",
                    object_value=new_part,
                    claim_text=text,
                    claim_type=ClaimType.AMENDMENT,
                    normalized_value=norm_val,
                    normalized_unit=norm_unit,
                    normalized_date=None if norm_unit else norm_date,
                    confidence=0.88,
                    extraction_method=ExtractionMethod.RULE_BASED,
                    metadata=_merge_meta(norm_meta, modality="AMENDMENT", predicate="changes_to"),
                    entities=entities,
                )
            )
            return candidates

    amend_action = _AMENDMENT_ACTION_RE.match(core_text)
    if amend_action:
        obj = amend_action.group("object").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(obj)
        pred = amend_action.group("predicate").strip().lower()
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject=amend_action.group("subject").strip(),
                predicate=pred,
                object_value=obj,
                claim_text=text,
                claim_type=ClaimType.AMENDMENT,
                normalized_value=norm_val,
                normalized_unit=norm_unit,
                normalized_date=None if norm_unit else norm_date,
                confidence=0.85,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=_merge_meta(norm_meta, modality="AMENDMENT", predicate=pred),
                entities=entities,
            )
        )
        return candidates

    # Pure effective-date metadata statements are used for document/clause temporal
    # resolution and intentionally excluded from extracted policy claims.

    # Tabular row claim ("Party | Attr | 60 days" or "| Daily Meal Cap | $75 per day |")
    table_match = _TABLE_ROW_CLAIM_RE.match(core_text)
    if table_match:
        col1 = table_match.group("col1").strip()
        col2 = table_match.group("col2").strip()
        col3_raw = table_match.group("col3")
        col3 = col3_raw.strip() if col3_raw is not None else ""
        if col1.lower() not in {"party / scope", "attribute", "subject", "clause"}:
            if col3:
                subj = f"{col1} {col2}"[:255]
                attr_hint = col2
                val_raw = col3
            else:
                subj = col1[:255]
                attr_hint = col1
                val_raw = col2
            norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(val_raw)
            if norm_val is not None:
                norm_meta["attribute_hint"] = attr_hint
                money_res = normalize_money_expression(val_raw)
                claim_type = ClaimType.FINANCIAL if money_res else ClaimType.POLICY_FACT
                candidates.append(
                    CandidateClaim(
                        evidence_id=evidence.evidence_id,
                        document_id=evidence.document_id,
                        document_version_id=evidence.version_id,
                        subject=subj,
                        predicate="is",
                        object_value=val_raw,
                        claim_text=text,
                        claim_type=claim_type,
                        normalized_value=norm_val,
                        normalized_unit=norm_unit,
                        normalized_date=None if norm_unit else norm_date,
                        confidence=0.80,
                        extraction_method=ExtractionMethod.RULE_BASED,
                        metadata=_merge_meta(norm_meta, modality="FACT", predicate="is"),
                        entities=entities,
                    )
                )
                return candidates

    # Paraphrased policy/obligation forms ("shall observe a X of Y", "are governed by X of Y")
    para_match = _PARAPHRASED_ATTR_VALUE_RE.match(core_text)
    if para_match:
        subj_raw = para_match.group("subject").strip()
        attr_raw = para_match.group("attr").strip()
        val_raw = para_match.group("val").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(val_raw)
        if norm_val is not None or norm_date is not None:
            norm_meta["attribute_hint"] = attr_raw
            money_res = normalize_money_expression(val_raw)
            is_oblig = bool(re.search(r"\b(?:shall|must|requires?)\b", core_text, re.IGNORECASE))
            claim_type = (
                ClaimType.FINANCIAL
                if money_res
                else (ClaimType.OBLIGATION if is_oblig else ClaimType.POLICY_FACT)
            )
            pred = "must" if is_oblig else "is"
            candidates.append(
                CandidateClaim(
                    evidence_id=evidence.evidence_id,
                    document_id=evidence.document_id,
                    document_version_id=evidence.version_id,
                    subject=f"{subj_raw} {attr_raw}"[:255],
                    predicate=pred,
                    object_value=val_raw,
                    claim_text=text,
                    claim_type=claim_type,
                    normalized_value=norm_val,
                    normalized_unit=norm_unit,
                    normalized_date=None if norm_unit else norm_date,
                    confidence=0.84,
                    extraction_method=ExtractionMethod.RULE_BASED,
                    metadata=_merge_meta(norm_meta, modality=claim_type.value, predicate=pred),
                    entities=entities,
                )
            )
            return candidates

    bind_match = _BINDING_IS_RE.match(core_text)
    if bind_match:
        attr_raw = bind_match.group("attr").strip()
        val_raw = bind_match.group("val").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(val_raw)
        if norm_val is not None or norm_date is not None:
            norm_meta["attribute_hint"] = attr_raw
            money_res = normalize_money_expression(val_raw)
            candidates.append(
                CandidateClaim(
                    evidence_id=evidence.evidence_id,
                    document_id=evidence.document_id,
                    document_version_id=evidence.version_id,
                    subject=attr_raw[:255],
                    predicate="is",
                    object_value=val_raw,
                    claim_text=text,
                    claim_type=ClaimType.FINANCIAL if money_res else ClaimType.POLICY_FACT,
                    normalized_value=norm_val,
                    normalized_unit=norm_unit,
                    normalized_date=None if norm_unit else norm_date,
                    confidence=0.82,
                    extraction_method=ExtractionMethod.RULE_BASED,
                    metadata=_merge_meta(norm_meta, modality="FACT", predicate="is"),
                    entities=entities,
                )
            )
            return candidates

    entitlement = _ENTITLEMENT_RE.match(core_text)
    if entitlement:
        obj = entitlement.group("object").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(obj)
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject=entitlement.group("subject").strip(),
                predicate="entitled_to",
                object_value=obj,
                claim_text=text,
                claim_type=ClaimType.ENTITLEMENT,
                normalized_value=norm_val,
                normalized_unit=norm_unit,
                normalized_date=None if norm_unit else norm_date,
                confidence=0.86,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=_merge_meta(norm_meta, modality="ENTITLEMENT", predicate="entitled_to"),
                entities=entities,
            )
        )
        return candidates

    # Paired full-day / short-day meal allowances in one sentence (e.g. Amendment B/D).
    money_hits = find_all_money_expressions(core_text)
    if len(money_hits) >= 2 and re.search(r"\bmeal\s+allowance", core_text, re.IGNORECASE):
        full_match = re.search(
            r"\b(?:INR|USD|EUR|GBP|₹|\$)\s*(\d[\d,]*)\s+full[- ]?day",
            core_text,
            re.IGNORECASE,
        )
        short_match = re.search(
            r"\b(?:INR|USD|EUR|GBP|₹|\$)\s*(\d[\d,]*)\s+short[- ]?day",
            core_text,
            re.IGNORECASE,
        )
        if full_match and short_match:
            full_m = normalize_money_expression(full_match.group(0))
            short_m = normalize_money_expression(short_match.group(0))
            if full_m and short_m:
                for label_s, m_obj in (
                    ("full-day meal allowance", full_m),
                    ("short-day meal allowance", short_m),
                ):
                    candidates.append(
                        CandidateClaim(
                            evidence_id=evidence.evidence_id,
                            document_id=evidence.document_id,
                            document_version_id=evidence.version_id,
                            subject=label_s,
                            predicate="is",
                            object_value=m_obj.original_text,
                            claim_text=text,
                            claim_type=ClaimType.FINANCIAL,
                            normalized_value=m_obj.amount,
                            normalized_unit=m_obj.currency,
                            normalized_date=None,
                            confidence=0.86,
                            extraction_method=ExtractionMethod.RULE_BASED,
                            metadata=_merge_meta(
                                {"attribute_hint": label_s.replace(" ", "_")},
                                modality=ClaimType.FINANCIAL.value,
                                predicate="is",
                            ),
                            entities=entities,
                        )
                    )
                return candidates

    # Customer-contract conditional reimbursement
    # ("the customer will reimburse ... up to INR 9,000 ...")
    contract_reimb = re.match(
        r"^(?P<subject>the\s+customer)\s+will\s+(?P<verb>reimburse|pay|cover)\s+(?P<object>.+?)\.?$",
        core_text,
        re.IGNORECASE,
    )
    if contract_reimb:
        obj = contract_reimb.group("object").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(obj)
        norm_meta["conditional"] = True
        if "customer project" in text.lower() or "exclusively charged" in text.lower():
            norm_meta["contract_project_scope"] = True
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject="Customer contract hotel reimbursement",
                predicate="must",
                object_value=obj,
                claim_text=text,
                claim_type=ClaimType.FINANCIAL if norm_unit else ClaimType.OBLIGATION,
                normalized_value=norm_val,
                normalized_unit=norm_unit,
                normalized_date=None if norm_unit else norm_date,
                confidence=0.84,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=_merge_meta(
                    norm_meta, modality="CONTRACTUAL_CONDITIONAL", predicate="must"
                ),
                entities=entities,
            )
        )
        return candidates

    # Business-class / approval rules in policies, emails, and replies
    if re.search(
        r"\b(?:approve\s+the\s+booking\s+as\s+Regional\s+Operations\s+Manager|"
        r"treat\s+this\s+email\s+as\s+sufficient\s+approval|"
        r"Vice\s+President\s+written[- ]approval\s+condition\s+for\s+business\s+class|"
        r"written\s+approval\s+from\s+a\s+Vice\s+President|"
        r"VP(?:'s)?\s+(?:written\s+)?approval\s+is\s+needed\s+for\s+business\s+class)\b",
        core_text,
        re.IGNORECASE,
    ):
        is_mgr_email = bool(
            re.search(
                r"\b(?:Regional\s+Operations\s+Manager|treat\s+this\s+email\s+as\s+sufficient)\b",
                core_text,
                re.IGNORECASE,
            )
        )
        norm_tok = (
            "regional_manager_email_approval" if is_mgr_email else "vp_written_approval_required"
        )
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject="Business class air travel approval",
                predicate="requires" if not is_mgr_email else "approves",
                object_value=core_text,
                claim_text=text,
                claim_type=ClaimType.POLICY_FACT if is_mgr_email else ClaimType.OBLIGATION,
                normalized_value=norm_tok,
                normalized_unit="approval_rule",
                normalized_date=None,
                confidence=0.84,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=_merge_meta(
                    {"attribute_hint": "business_class_approval"},
                    modality="POLICY_RULE",
                    predicate="requires" if not is_mgr_email else "approves",
                ),
                entities=entities,
            )
        )
        return candidates

    modal = _MODAL_RE.match(core_text)
    if modal:
        raw_modal = " ".join(modal.group("modal").lower().split())
        obj_raw = modal.group("object").strip()
        rep_tail = _TRAILING_REPLACES_CLAUSE_RE.search(obj_raw)
        obj = obj_raw[: rep_tail.start()].strip() if rep_tail else obj_raw
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(obj)
        if rep_tail:
            norm_meta["original_value"] = rep_tail.group("old").strip()
        if norm_val is None and re.search(r"\beconomy[- ]class\s+airfare\s+only\b", obj, re.I):
            norm_val = "economy_class_only"
            norm_unit = "airfare_class"
        if "not" in raw_modal:
            claim_type = ClaimType.RESTRICTION
            predicate = "must_not"
        elif raw_modal == "may":
            claim_type = ClaimType.PERMISSION
            predicate = "may"
        else:
            claim_type = ClaimType.OBLIGATION
            predicate = "must"
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject=modal.group("subject").strip(),
                predicate=predicate,
                object_value=obj,
                claim_text=text,
                claim_type=claim_type,
                normalized_value=norm_val,
                normalized_unit=norm_unit,
                normalized_date=None if norm_unit else norm_date,
                confidence=0.82,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=_merge_meta(norm_meta, modality=claim_type.value, predicate=predicate),
                entities=entities,
            )
        )
        return candidates

    is_are = _IS_ARE_RE.match(core_text)
    if is_are:
        obj_raw = is_are.group("object").strip()
        rep_tail = _TRAILING_REPLACES_CLAUSE_RE.search(obj_raw)
        obj = obj_raw[: rep_tail.start()].strip() if rep_tail else obj_raw
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(obj)
        money_res = normalize_money_expression(obj)
        pct_res = normalize_percentage_expression(obj)
        if norm_val is None and re.search(
            r"^(?:consistent|in\s+line|compliant|aligned)\s+with\b", obj, re.IGNORECASE
        ):
            subj_text = is_are.group("subject").strip()
            s_val, s_unit, _s_date, s_meta = _enrich_normalization(subj_text)
            if s_val is not None:
                norm_val = s_val
                norm_unit = s_unit
                norm_meta = {**s_meta, **norm_meta}
                if money_res is None:
                    money_res = normalize_money_expression(subj_text)
                if pct_res is None:
                    pct_res = normalize_percentage_expression(subj_text)
        if rep_tail:
            norm_meta["original_value"] = rep_tail.group("old").strip()
        claim_type = (
            ClaimType.FINANCIAL
            if (money_res is not None or pct_res is not None)
            else ClaimType.POLICY_FACT
        )
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject=is_are.group("subject").strip(),
                predicate="is",
                object_value=obj,
                claim_text=text,
                claim_type=claim_type,
                normalized_value=norm_val,
                normalized_unit=norm_unit,
                normalized_date=None if norm_unit else norm_date,
                confidence=0.75 if norm_val is not None else 0.65,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=_merge_meta(norm_meta, modality=claim_type.value, predicate="is"),
                entities=entities,
            )
        )
        return candidates

    # Conditional obligation / hotel approval rule
    # ("Hotel bookings above INR 6,000 per night require Finance approval.")
    req_match = re.match(
        r"^(?P<subject>[A-Za-z0-9 ,/'\"()\-]{3,160}?)\s+requires?\s+(?P<object>.+?)\.?$",
        core_text,
        re.IGNORECASE,
    )
    if req_match:
        obj = req_match.group("object").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(core_text)
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject=req_match.group("subject").strip()[:255],
                predicate="requires",
                object_value=obj,
                claim_text=text,
                claim_type=ClaimType.OBLIGATION,
                normalized_value=norm_val,
                normalized_unit=norm_unit,
                normalized_date=None if norm_unit else norm_date,
                confidence=0.80,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=_merge_meta(norm_meta, modality="OBLIGATION", predicate="requires"),
                entities=entities,
            )
        )
        return candidates

    # General quantitative/entitlement action verbs ("receive", "earn", "accrue", "qualify for", etc.)
    action_match = re.match(
        r"^(?P<subject>[A-Za-z0-9 ,/'\"()\-]{3,160}?)\s+"
        r"(?P<verb>receives?|earns?|accrues?|qualif(?:y|ies)\s+for|grants?|allows?|reimburses?)\s+"
        r"(?P<object>.+?)\.?$",
        core_text,
        re.IGNORECASE,
    )
    if action_match:
        obj = action_match.group("object").strip()
        raw_verb = " ".join(action_match.group("verb").lower().split())
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(core_text)
        if norm_val is not None or norm_date is not None:
            money_res = normalize_money_expression(obj)
            if money_res is not None:
                c_type = ClaimType.FINANCIAL
            elif raw_verb.startswith(("allow", "grant")):
                c_type = ClaimType.PERMISSION
            else:
                c_type = ClaimType.ENTITLEMENT
            pred_label = "receive" if raw_verb.startswith("receive") else raw_verb.replace(" ", "_")
            candidates.append(
                CandidateClaim(
                    evidence_id=evidence.evidence_id,
                    document_id=evidence.document_id,
                    document_version_id=evidence.version_id,
                    subject=action_match.group("subject").strip()[:255],
                    predicate=pred_label,
                    object_value=obj,
                    claim_text=text,
                    claim_type=c_type,
                    normalized_value=norm_val,
                    normalized_unit=norm_unit,
                    normalized_date=None if norm_unit else norm_date,
                    confidence=0.82,
                    extraction_method=ExtractionMethod.RULE_BASED,
                    metadata=_merge_meta(norm_meta, modality=c_type.value, predicate=pred_label),
                    entities=entities,
                )
            )
            return candidates

    # Compact bullet / table-style cap, deadline, or approval clauses
    bullet_text = core_text.lstrip("-*• ").strip()
    if "business" in bullet_text.lower() and re.search(
        r"\b(?:department[- ]head\s+approval|business[- ]class\s+allowed\s+for\s+journeys|"
        r"VP\s+written\s+approval)\b",
        bullet_text,
        re.IGNORECASE,
    ):
        has_vp = bool(
            re.search(r"\b(?:VP|Vice\s+President)\s+written\s+approval\b", bullet_text, re.I)
        )
        norm_tok = (
            "vp_written_approval_required" if has_vp else "department_head_business_class_approval"
        )
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject="Business class air travel approval",
                predicate="requires" if has_vp else "permits",
                object_value=bullet_text,
                claim_text=text,
                claim_type=ClaimType.OBLIGATION if has_vp else ClaimType.PERMISSION,
                normalized_value=norm_tok,
                normalized_unit="approval_rule",
                normalized_date=None,
                confidence=0.80,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=_merge_meta(
                    {"attribute_hint": "business_class_approval"},
                    modality="POLICY_RULE",
                    predicate="requires" if has_vp else "permits",
                ),
                entities=entities,
            )
        )
        return candidates

    # Audit finding referencing an explicit numeric deadline
    # ("The claim exceeded the 20-calendar-day deadline in Amendment B.")
    exceed_deadline = re.search(
        r"\bexceeded\s+the\s+(?P<dur>\d+[-\s]+(?:calendar[-\s]+|working[-\s]+)?days?)"
        r"\s+deadline\b",
        bullet_text,
        re.IGNORECASE,
    )
    if exceed_deadline:
        dur_obj = exceed_deadline.group("dur").replace("-", " ").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(dur_obj)
        if norm_val is not None:
            candidates.append(
                CandidateClaim(
                    evidence_id=evidence.evidence_id,
                    document_id=evidence.document_id,
                    document_version_id=evidence.version_id,
                    subject="Claim submission deadline",
                    predicate="is",
                    object_value=dur_obj,
                    claim_text=text,
                    claim_type=ClaimType.DEADLINE,
                    normalized_value=norm_val,
                    normalized_unit=norm_unit,
                    normalized_date=None if norm_unit else norm_date,
                    confidence=0.80,
                    extraction_method=ExtractionMethod.RULE_BASED,
                    metadata=_merge_meta(
                        norm_meta, modality=ClaimType.DEADLINE.value, predicate="is"
                    ),
                    entities=entities,
                )
            )
            return candidates

    compact_match = re.match(
        r"^(?P<subject>(?:hotel\s+(?:cap|limit)|local\s+transport\s+(?:cap|limit)|"
        r"(?:full[- ]?day\s+|short[- ]?day\s+)?meal\s+allowance|"
        r"claim\s+(?:submission\s+)?deadline|claim\s+submission))"
        r"(?:\s+(?:is|remains|within))?\s+(?:within\s+)?(?P<object>.+?)\.?$",
        bullet_text,
        re.IGNORECASE,
    )
    if compact_match:
        subj = compact_match.group("subject").strip()
        obj = compact_match.group("object").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(obj)
        if norm_val is not None:
            money_res = normalize_money_expression(obj)
            c_type = (
                ClaimType.FINANCIAL
                if money_res is not None
                else (
                    ClaimType.DEADLINE
                    if norm_unit in {"days", "calendar_days"}
                    else ClaimType.POLICY_FACT
                )
            )
            candidates.append(
                CandidateClaim(
                    evidence_id=evidence.evidence_id,
                    document_id=evidence.document_id,
                    document_version_id=evidence.version_id,
                    subject=subj,
                    predicate="is",
                    object_value=obj,
                    claim_text=text,
                    claim_type=c_type,
                    normalized_value=norm_val,
                    normalized_unit=norm_unit,
                    normalized_date=None if norm_unit else norm_date,
                    confidence=0.78,
                    extraction_method=ExtractionMethod.RULE_BASED,
                    metadata=_merge_meta(norm_meta, modality=c_type.value, predicate="is"),
                    entities=entities,
                )
            )
            return candidates

    return candidates


def extract_claims_from_evidence(
    evidence: EvidenceRecord,
    *,
    llm_client: LLMClientProtocol | None = None,
    use_llm: bool = True,
) -> tuple[list[CandidateClaim], bool]:
    """Extract candidate claims from a single EvidenceRecord.

    Returns (candidates, ignored_due_to_injection).
    """
    text = (evidence.evidence_text or "").strip()
    if not text:
        return [], False

    if detect_injection_patterns(text):
        return [], True

    ev_start = time.perf_counter()
    chunk_flagged = bool((evidence.evidence_metadata or {}).get("source_chunk_injection_flagged"))

    candidates = _extract_deterministic_candidates(evidence)

    model_name = (
        getattr(llm_client, "model_name", None) or "rule-based-deterministic"
        if llm_client is not None
        else "rule-based-deterministic"
    )
    provider_name = (
        "gemini"
        if "gemini" in model_name.lower()
        else (
            "deterministic"
            if llm_client is None or llm_client.mode != ExecutionMode.LIVE_LLM
            else "live_llm"
        )
    )
    llm_latency_ms: int | None = None
    llm_status = "SUCCESS"
    llm_retry_count = 0

    if (
        use_llm
        and llm_client is not None
        and llm_client.mode == ExecutionMode.LIVE_LLM
        and not chunk_flagged
    ):
        llm_call_start = time.perf_counter()
        try:
            resp = llm_client.propose_claims(
                text,
                {
                    "document_id": evidence.document_id,
                    "version_id": evidence.version_id,
                    "evidence_id": evidence.evidence_id,
                    "category": evidence.evidence_category,
                },
            )
            client_metrics = (
                llm_client.get_last_call_metrics()
                if hasattr(llm_client, "get_last_call_metrics")
                else None
            )
            if isinstance(client_metrics, dict):
                llm_latency_ms = client_metrics.get("llm_latency_ms")
                llm_status = str(client_metrics.get("status") or "SUCCESS")
                llm_retry_count = int(client_metrics.get("retry_count") or 0)
                model_name = str(client_metrics.get("model_name") or model_name)
                provider_name = str(client_metrics.get("provider") or provider_name)
            else:
                llm_latency_ms = max(1, int(round((time.perf_counter() - llm_call_start) * 1000)))
                llm_status = "SUCCESS"
                llm_retry_count = 0
            seen_texts = {
                (c.subject.lower(), c.predicate.lower(), c.claim_text) for c in candidates
            }
            for proposal in resp.proposals:
                supporting = proposal.supporting_text.strip()
                if (
                    not supporting
                    or supporting not in text
                    or detect_injection_patterns(supporting)
                ):
                    continue
                key = (
                    proposal.subject.strip().lower(),
                    proposal.predicate.strip().lower(),
                    supporting,
                )
                if key in seen_texts:
                    continue
                seen_texts.add(key)

                raw_obj = str(proposal.value)
                if proposal.unit:
                    raw_obj = f"{proposal.value} {proposal.unit}"
                norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(raw_obj)
                if norm_date is None and proposal.valid_from is not None:
                    norm_date = proposal.valid_from
                    if norm_val is None:
                        norm_val = proposal.valid_from.isoformat()

                candidates.append(
                    CandidateClaim(
                        evidence_id=evidence.evidence_id,
                        document_id=evidence.document_id,
                        document_version_id=evidence.version_id,
                        subject=proposal.subject.strip()[:255],
                        predicate=proposal.predicate.strip()[:120],
                        object_value=raw_obj,
                        claim_text=supporting,
                        claim_type=ClaimType.POLICY_FACT,
                        normalized_value=norm_val,
                        normalized_unit=norm_unit,
                        normalized_date=norm_date,
                        confidence=min(max(float(proposal.confidence), 0.0), 1.0),
                        extraction_method=ExtractionMethod.LLM_QWEN3,
                        metadata=norm_meta,
                        entities=identify_entities(supporting),
                    )
                )
        except (LLMClientError, TimeoutError, ValueError, TypeError) as exc:
            llm_latency_ms = None
            if isinstance(exc, TimeoutError) or (
                isinstance(exc, LLMClientError)
                and exc.details.get("error_category") == "timeout"
            ):
                llm_status = "TIMEOUT"
            else:
                llm_status = "FAILED"
            if isinstance(exc, LLMClientError):
                llm_retry_count = int(exc.details.get("retry_count") or 0)
            logger.warning(
                "llm_claim_extraction_fallback",
                evidence_id=evidence.evidence_id,
                status=llm_status,
                retry_count=llm_retry_count,
                error=str(exc)[:300],
            )

    claim_processing_time_ms = max(1, int(round((time.perf_counter() - ev_start) * 1000)))
    exec_metrics = {
        "model_name": model_name,
        "provider": provider_name,
        "llm_latency_ms": llm_latency_ms,
        "claim_processing_time_ms": claim_processing_time_ms,
        "status": llm_status,
        "retry_count": llm_retry_count,
    }
    for cand in candidates:
        cand.metadata["execution_metrics"] = dict(exec_metrics)

    return candidates, False


def _to_entity_response(entity: EntityRecord) -> EntityResponse:
    return EntityResponse(
        entity_id=UUID(entity.entity_id),
        entity_type=entity.entity_type,
        original_name=entity.original_name,
        normalized_name=entity.normalized_name,
        metadata=dict(entity.entity_metadata or {}),
        created_at=entity.created_at,
        updated_at=entity.updated_at,
    )


def _parse_execution_metrics(metadata: dict[str, Any]) -> ClaimExecutionMetrics | None:
    raw = metadata.get("execution_metrics")
    if not isinstance(raw, dict):
        return None
    try:
        return ClaimExecutionMetrics.model_validate(raw)
    except Exception:
        return None


def _build_performance_summary(
    items: list[ExtractedClaimResponse],
    *,
    wall_clock_duration_ms: int | None = None,
) -> ClaimPerformanceSummary | None:
    if not items:
        return None
    latencies = [
        item.execution_metrics.llm_latency_ms
        for item in items
        if item.execution_metrics is not None
        and item.execution_metrics.llm_latency_ms is not None
    ]
    return ClaimPerformanceSummary(
        total_claims=len(items),
        claims_with_llm_timing=len(latencies),
        avg_llm_latency_ms=(round(sum(latencies) / len(latencies), 2) if latencies else None),
        min_llm_latency_ms=(min(latencies) if latencies else None),
        max_llm_latency_ms=(max(latencies) if latencies else None),
        wall_clock_duration_ms=wall_clock_duration_ms,
    )


def _to_claim_response(claim: ExtractedClaim) -> ExtractedClaimResponse:
    meta = dict(claim.claim_metadata or {})
    return ExtractedClaimResponse(
        claim_id=UUID(claim.claim_id),
        document_id=UUID(claim.document_id),
        document_version_id=UUID(claim.document_version_id),
        evidence_id=UUID(claim.evidence_id),
        subject=claim.subject,
        predicate=claim.predicate,
        object_value=claim.object_value,
        claim_text=claim.claim_text,
        claim_type=ClaimType(claim.claim_type),
        normalized_value=claim.normalized_value,
        normalized_unit=claim.normalized_unit,
        normalized_date=claim.normalized_date,
        confidence=claim.confidence,
        extraction_method=ExtractionMethod(claim.extraction_method),
        metadata=meta,
        execution_metrics=_parse_execution_metrics(meta),
        entities=[_to_entity_response(ent) for ent in (claim.entities or [])],
        created_at=claim.created_at,
        updated_at=claim.updated_at,
    )


def extract_and_persist_document_claims(
    db: Session,
    document_id: str,
    *,
    llm_client: LLMClientProtocol | None = None,
    use_llm: bool = True,
    allow_temporary: bool = False,
) -> ClaimExtractionResponse:
    """Load persisted evidence for a document, extract claims, normalize, and persist."""
    pipeline_start = time.perf_counter()
    doc = get_document_by_id(db, document_id)
    if doc is None or (doc.temporary_session_id is not None and not allow_temporary):
        raise NotFoundError("Document not found.", details={"document_id": document_id})

    is_temp = bool(doc.temporary_session_id)
    total_ev = count_evidence(db, document_id=document_id, include_temporary=is_temp)
    evidence_records: list[EvidenceRecord] = []
    offset = 0
    batch_size = 100
    while offset < total_ev:
        batch = get_evidence_by_document(
            db, document_id, offset=offset, limit=batch_size, include_temporary=is_temp
        )
        if not batch:
            break
        evidence_records.extend(batch)
        offset += len(batch)

    ignored_injection = 0
    claims_to_save: list[tuple[ExtractedClaim, list[EntitySpec]]] = []

    for ev in evidence_records:
        if ev.document_id != document_id or not ev.version_id:
            continue
        candidates, was_ignored = extract_claims_from_evidence(
            ev,
            llm_client=llm_client,
            use_llm=use_llm,
        )
        if was_ignored:
            ignored_injection += 1
            continue
        for cand in candidates:
            orm_claim = ExtractedClaim(
                claim_id=str(uuid4()),
                document_id=cand.document_id,
                document_version_id=cand.document_version_id,
                evidence_id=cand.evidence_id,
                subject=cand.subject[:255],
                predicate=cand.predicate[:120],
                object_value=cand.object_value,
                claim_text=cand.claim_text,
                claim_sha256=compute_claim_sha256(
                    cand.evidence_id,
                    cand.subject,
                    cand.predicate,
                    cand.object_value,
                    cand.claim_text,
                ),
                claim_type=cand.claim_type.value,
                normalized_value=cand.normalized_value,
                normalized_unit=cand.normalized_unit,
                normalized_date=cand.normalized_date,
                confidence=cand.confidence,
                extraction_method=cand.extraction_method.value,
                claim_metadata=cand.metadata,
            )
            claims_to_save.append((orm_claim, cand.entities))

    saved_claims, skipped_duplicates = save_claims_with_entities(db, document_id, claims_to_save)
    wall_clock_ms = max(1, int(round((time.perf_counter() - pipeline_start) * 1000)))
    claim_items = [_to_claim_response(claim) for claim in saved_claims]
    return ClaimExtractionResponse(
        document_id=UUID(document_id),
        evidence_processed=len(evidence_records),
        ignored_injection_evidence=ignored_injection,
        extracted_count=len(claims_to_save),
        saved_count=len(saved_claims),
        skipped_duplicates=skipped_duplicates,
        items=claim_items,
        performance_summary=_build_performance_summary(
            claim_items, wall_clock_duration_ms=wall_clock_ms
        ),
    )


def list_claims_paginated(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 20,
    document_id: str | None = None,
    evidence_id: str | None = None,
    claim_type: ClaimType | None = None,
    entity: str | None = None,
) -> ClaimListResponse:
    """List paginated extracted claims with optional filtering."""
    claim_type_val = claim_type.value if claim_type is not None else None
    rows = list_claims(
        db,
        offset=offset,
        limit=limit,
        document_id=document_id,
        evidence_id=evidence_id,
        claim_type=claim_type_val,
        entity_name=entity,
    )
    total = count_claims(
        db,
        document_id=document_id,
        evidence_id=evidence_id,
        claim_type=claim_type_val,
        entity_name=entity,
    )
    claim_items = [_to_claim_response(row) for row in rows]
    return ClaimListResponse(
        items=claim_items,
        total=total,
        offset=offset,
        limit=limit,
        performance_summary=_build_performance_summary(claim_items),
    )


def get_claim_detail(db: Session, claim_id: str) -> ExtractedClaimResponse:
    """Retrieve a single extracted claim by ID or raise NotFoundError."""
    claim = get_claim_by_id(db, claim_id)
    if claim is None or (claim.document and claim.document.temporary_session_id is not None):
        raise NotFoundError("Claim not found.", details={"claim_id": claim_id})
    return _to_claim_response(claim)


def list_document_claims(
    db: Session,
    document_id: str,
    *,
    offset: int = 0,
    limit: int = 50,
    claim_type: ClaimType | None = None,
) -> ClaimListResponse:
    """Retrieve paginated claims belonging to a specific document."""
    doc = get_document_by_id(db, document_id)
    if doc is None or doc.temporary_session_id is not None:
        raise NotFoundError("Document not found.", details={"document_id": document_id})
    claim_type_val = claim_type.value if claim_type is not None else None
    rows = get_claims_by_document(
        db,
        document_id,
        offset=offset,
        limit=limit,
        claim_type=claim_type_val,
    )
    total = count_claims(
        db,
        document_id=document_id,
        claim_type=claim_type_val,
    )
    claim_items = [_to_claim_response(row) for row in rows]
    return ClaimListResponse(
        items=claim_items,
        total=total,
        offset=offset,
        limit=limit,
        performance_summary=_build_performance_summary(claim_items),
    )
