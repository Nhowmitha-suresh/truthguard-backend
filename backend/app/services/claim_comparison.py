"""Deterministic, provenance-backed cross-document claim comparison engine."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy.orm import Session

from app.database.models.claim import ExtractedClaim
from app.database.models.document import Document, DocumentVersion
from app.database.models.evidence import EvidenceRecord
from app.exceptions import NotFoundError, ValidationError
from app.repositories.claims import get_claim_by_id
from app.repositories.documents import get_document_by_id
from app.repositories.evidence import get_evidence_by_id
from app.schemas.claims import (
    ClaimCompareResponse,
    ComparisonEligibilityChecks,
    CrossDocumentClaimComparison,
)
from app.schemas.enums import ClaimType, ComparisonType, EvidenceCategory
from app.security.injection import detect_injection_patterns
from app.services.normalization import normalize_name

_TOPIC_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("hotel_booking_approval", re.compile(r"\bhotel\s+bookings?\s+above\b", re.IGNORECASE)),
    (
        "hotel_limit",
        re.compile(
            r"\bhotel\s+(?:limit|cap|reimbursement|accommodation|room\s+rate)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "local_transport",
        re.compile(r"\b(?:app[- ]based\s+)?local\s+transport(?:\s+cap)?\b", re.IGNORECASE),
    ),
    (
        "meal_allowance_short_day",
        re.compile(
            r"(?:\bshorter\s+than\s+8\s+hours\b|\bshort[- ]?day\b.*?\b(?:meal|allowance)\b|"
            r"\b(?:INR|USD|EUR|GBP|₹|\$)\s*\d[\d,]*\s+short[- ]?day\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "meal_allowance_full_day",
        re.compile(
            r"(?:\bfull[- ]?(?:travel\s+)?day\b|"
            r"\b(?:INR|USD|EUR|GBP|₹|\$)\s*\d[\d,]*\s+full[- ]?day\b|"
            r"\b(?:daily\s+)?meal\s+allowance\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "claim_submission_deadline",
        re.compile(
            r"\b(?:(?:expense\s+)?claims?\s+(?:must|shall|should)\s+be\s+submitted|"
            r"submit\s+(?:expense\s+)?claims?\s+within|"
            r"(?:submission|claim)\s+deadline)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "business_class_approval",
        re.compile(
            r"\bbusiness[- ]class\b|\bvice\s+president\s+(?:written[- ]?)?approval\b|"
            r"\bVP'?s?\s+(?:written\s+)?approval\b",
            re.IGNORECASE,
        ),
    ),
    (
        "economy_airfare_policy",
        re.compile(r"\beconomy[- ]class\s+airfare\b", re.IGNORECASE),
    ),
    (
        "domestic_air_approval",
        re.compile(
            r"\bdomestic\s+air\s+travel\s+requires\s+approval\b|"
            r"\ball\s+business\s+travel\s+must\s+be\s+approved\b",
            re.IGNORECASE,
        ),
    ),
    ("annual_leave", re.compile(r"\b(?:annual\s+leave|vacation\s+days?|pto)\b", re.IGNORECASE)),
    ("sick_leave", re.compile(r"\bsick\s+leave\b", re.IGNORECASE)),
    ("maternity_leave", re.compile(r"\bmaternity\s+leave\b", re.IGNORECASE)),
    ("parental_leave", re.compile(r"\bparental\s+leave\b", re.IGNORECASE)),
    (
        "remote_work",
        re.compile(
            r"\b(?:remote\s+work(?:\s+days?)?|work(?:ing)?\s+remotely|work\s+from\s+home|wfh|"
            r"in[- ]office(?:\s+attendance|\s+schedule)?|on[- ]site|onsite|"
            r"work\s+from\s+(?:the\s+)?office|come\s+into\s+(?:the\s+)?office|"
            r"return[- ]to[- ]office|rto)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "expense_claim",
        re.compile(r"\bexpense\s+(?:claims?|limit|cap|reimbursement)\b", re.IGNORECASE),
    ),
    (
        "travel_reimbursement",
        re.compile(
            r"\b(?:travel\s+reimbursement|daily\s+meal\s+cap|meal\s+cap|per\s+diem)\b",
            re.IGNORECASE,
        ),
    ),
    ("notice_period", re.compile(r"\b(?:termination\s+)?notice(?:\s+period)?\b", re.IGNORECASE)),
    ("payment_period", re.compile(r"\bpayment\s+(?:period|terms?)\b", re.IGNORECASE)),
    ("security_training", re.compile(r"\bsecurity\s+training(?:\s+window)?\b", re.IGNORECASE)),
    (
        "data_retention",
        re.compile(r"\b(?:data\s+)?retention\s+(?:duration|period)\b", re.IGNORECASE),
    ),
    ("probation_period", re.compile(r"\bprobation(?:\s+period)?\b", re.IGNORECASE)),
    (
        "audit_requirement",
        re.compile(r"\bcompliance\s+audit\b|\baudit\s+(?:requirement|frequency)\b", re.IGNORECASE),
    ),
)

_ACTOR_GROUPS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "employees",
        re.compile(
            r"\b(?:employees?|(?<!contract\s)staff|(?<!contract\s)personnel|(?<!contract\s)workers?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "contractors",
        re.compile(
            r"\b(?:contractors?|contract\s+(?:staff|personnel|workers?)|external\s+contractors?)\b",
            re.IGNORECASE,
        ),
    ),
    ("managers", re.compile(r"\bmanagers?\b", re.IGNORECASE)),
    ("executives", re.compile(r"\bexecutive\s+officers?\b", re.IGNORECASE)),
    ("vendor", re.compile(r"\bvendor\b", re.IGNORECASE)),
    ("client", re.compile(r"\bclient\b", re.IGNORECASE)),
)

_NEGATION_MARKER_RE = re.compile(
    r"\b(?:not|never|no|neither|nor|prohibited|forbidden|exempt|without)\b",
    re.IGNORECASE,
)

_CONDITIONAL_QUALIFIER_RE = re.compile(
    r"\b(?:except|unless|excluding|notwithstanding|during\s+probation|temporary|"
    r"senior\s+staff|for\s+managers|only\s+for|subject\s+to)\b",
    re.IGNORECASE,
)

_FACT_PREDICATES = frozenset(
    {"entitled_to", "is", "are", "changes_to", "has", "receive", "receives", "get", "gets"}
)
_OBLIGATION_PREDICATES = frozenset(
    {"must", "shall", "required_to", "is_required_to", "are_required_to", "requires"}
)
_PERMISSION_PREDICATES = frozenset(
    {"may", "permitted_to", "allowed_to", "approves", "approve", "approved"}
)
_RESTRICTION_PREDICATES = frozenset({"must_not", "shall_not", "may_not", "prohibited_from"})
_AMENDMENT_ACTION_PREDICATES = frozenset(
    {"amends", "amend", "modifies", "modify", "replaces", "replace", "supersedes"}
)

_STOPWORDS = frozenset(
    {
        "the",
        "a",
        "an",
        "to",
        "of",
        "in",
        "on",
        "for",
        "with",
        "be",
        "is",
        "are",
        "by",
        "within",
        "per",
        "week",
        "calendar",
        "year",
        "submitted",
        "submit",
        "days",
        "day",
        "thirty",
    }
)


@dataclass(frozen=True)
class ClaimContext:
    """Loaded claim paired with its verified provenance records."""

    claim: ExtractedClaim
    evidence: EvidenceRecord | None = None
    document: Document | None = None
    version: DocumentVersion | None = None


def _comparison_id(claim_a_id: str, claim_b_id: str, as_of_date: date | None) -> str:
    ordered = sorted([claim_a_id, claim_b_id])
    raw = f"{ordered[0]}:{ordered[1]}:{as_of_date.isoformat() if as_of_date else 'none'}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _extract_topic(claim: ExtractedClaim) -> str | None:
    attr_hint = str((claim.claim_metadata or {}).get("attribute_hint") or "")
    combined = f"{claim.subject} {attr_hint} {claim.object_value} {claim.claim_text}"
    for topic, pattern in _TOPIC_PATTERNS:
        if pattern.search(combined):
            return topic
    return None


def _extract_actors(claim: ExtractedClaim) -> set[str]:
    combined = f"{claim.subject} {claim.claim_text}"
    return {actor for actor, pattern in _ACTOR_GROUPS if pattern.search(combined)}


def _has_valid_provenance(ctx: ClaimContext) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    claim = ctx.claim
    if not claim.evidence_id or not claim.document_id or not claim.document_version_id:
        reasons.append(f"Claim {claim.claim_id} is missing required provenance IDs.")
        return False, reasons
    if ctx.evidence is None:
        reasons.append(f"Evidence record {claim.evidence_id} for claim {claim.claim_id} not found.")
        return False, reasons
    if ctx.evidence.document_id != claim.document_id:
        reasons.append(f"Evidence {ctx.evidence.evidence_id} does not belong to claim document.")
        return False, reasons
    if ctx.evidence.version_id != claim.document_version_id:
        reasons.append(f"Evidence {ctx.evidence.evidence_id} does not match claim version.")
        return False, reasons
    if not claim.claim_text or claim.claim_text.strip() not in ctx.evidence.evidence_text:
        reasons.append(f"Claim {claim.claim_id} text is not verbatim in source evidence.")
        return False, reasons
    return True, reasons


def _is_injection_free(ctx: ClaimContext) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if detect_injection_patterns(ctx.claim.claim_text):
        reasons.append(f"Claim {ctx.claim.claim_id} contains prompt-injection patterns.")
    if ctx.evidence is not None:
        if detect_injection_patterns(ctx.evidence.evidence_text):
            reasons.append(f"Source evidence {ctx.evidence.evidence_id} is injection-flagged.")
        if bool((ctx.evidence.evidence_metadata or {}).get("source_chunk_injection_flagged")):
            reasons.append(
                f"Source chunk for evidence {ctx.evidence.evidence_id} is injection-flagged."
            )
    return len(reasons) == 0, reasons


def _extract_claim_scope_qualifiers(ctx: ClaimContext) -> dict[str, set[str]]:
    """Extract non-overlapping geographic, contractual, or conditional scope tags."""
    text = f"{ctx.claim.subject} {ctx.claim.object_value} {ctx.claim.claim_text}"
    meta = ctx.claim.claim_metadata or {}
    regions: set[str] = set()
    contracts: set[str] = set()

    # Detect explicit regional carve-outs ("Zurich Switzerland", "in Tokyo",
    # "Zurich city", or "regional office") without matching job titles or travel routes.
    scope_markers = (
        "regional office",
        "regional exception",
        "regional policy",
        "regional branch",
        "office in",
        "applicable in",
        "city",
        "exclusively",
        "metropolitan",
        "jurisdiction",
    )
    excluded_region_tokens = {
        "section",
        "clause",
        "article",
        "version",
        "policy",
        "amendment",
        "full",
        "tier",
        "usd",
        "eur",
        "gbp",
        "inr",
        "chf",
        "days",
        "hours",
        "corporate",
        "company",
        "standard",
        "global",
        "daily",
        "annual",
        "regional",
        "finance",
        "travel",
        "customer",
        "project",
        "customer project",
    }
    # Ignore travel route phrases like "Chennai to Delhi" (itineraries are not regional scopes).
    text_no_routes = re.sub(r"\b[A-Z][A-Za-z]{2,25}\s+to\s+[A-Z][A-Za-z]{2,25}\b", "", text)
    for m in re.finditer(
        r"\b(?:in|for|to)\s+([A-Z][A-Za-z]{2,30}(?:\s+[A-Z][A-Za-z]{2,20})?)\b",
        text_no_routes,
    ):
        cand = m.group(1).strip().lower()
        if cand not in excluded_region_tokens and any(
            marker in text.lower() for marker in scope_markers
        ):
            regions.add(cand)
    for m in re.finditer(
        r"\b([A-Z][A-Za-z]{2,25})\s+(?:city|office|region|jurisdiction|branch)\b",
        text,
    ):
        cand = m.group(1).strip().lower()
        if cand not in excluded_region_tokens:
            regions.add(cand)
    if bool(meta.get("contract_project_scope")) or (
        ctx.document is not None
        and ctx.document.document_type == "CONTRACT"
        and any(
            marker in text.lower()
            for marker in (
                "contract",
                "msa-",
                "agreement",
                "client",
                "customer",
                "exclusively charged",
            )
        )
    ):
        doc_ref = (
            str((ctx.document.document_metadata or {}).get("document_ref") or "").strip().lower()
            if ctx.document
            else ""
        )
        contracts.add(doc_ref or (ctx.document.document_id if ctx.document else "contract_scope"))
    return {"regions": regions, "contracts": contracts}


def _scopes_overlap(ctx_a: ClaimContext, ctx_b: ClaimContext) -> tuple[bool, str | None]:
    """Return False when two rules target mutually exclusive regional or contractual carve-outs."""
    sa = _extract_claim_scope_qualifiers(ctx_a)
    sb = _extract_claim_scope_qualifiers(ctx_b)
    if sa["regions"] != sb["regions"] and (sa["regions"] or sb["regions"]):
        return (
            False,
            f"Non-overlapping regional scopes ({sorted(sa['regions']) or ['global']} vs "
            f"{sorted(sb['regions']) or ['global']}).",
        )
    if sa["contracts"] != sb["contracts"] and (sa["contracts"] or sb["contracts"]):
        return (
            False,
            "Contractual carve-out applies strictly within its customer agreement scope.",
        )
    return True, None


def _structured_subject_tokens(claim: ExtractedClaim) -> set[str]:
    """Extract normalized domain tokens from claim subject/attribute excluding generic actors."""
    attr_hint = str((claim.claim_metadata or {}).get("attribute_hint") or "")
    raw = f"{claim.subject} {attr_hint}"
    cleaned = re.sub(r"[^a-z0-9\s]", " ", raw.lower())
    generic = _STOPWORDS | {
        "standard",
        "general",
        "corporate",
        "company",
        "policy",
        "rule",
        "employees",
        "employee",
        "staff",
        "personnel",
        "workers",
        "full",
        "time",
        "threshold",
        "limit",
        "cap",
    }
    return {t for t in cleaned.split() if len(t) >= 3 and t not in generic and not t.isdigit()}


def _structured_attribute_key(claim: ExtractedClaim) -> str | None:
    """Build a canonical subject+unit grouping key when no fixed topic regex matches."""
    unit = (claim.normalized_unit or "").strip().lower()
    if not unit and claim.normalized_value is None:
        return None
    tokens = sorted(_structured_subject_tokens(claim))
    if not tokens:
        return None
    return f"struct:{'_'.join(tokens[:4])}:{unit or 'val'}"


def _subjects_compatible(
    claim_a: ExtractedClaim, claim_b: ExtractedClaim
) -> tuple[bool, str, list[str]]:
    subj_a = normalize_name(claim_a.subject)
    subj_b = normalize_name(claim_b.subject)
    actors_a = _extract_actors(claim_a)
    actors_b = _extract_actors(claim_b)

    topic_a = _extract_topic(claim_a)
    topic_b = _extract_topic(claim_b)
    if topic_a and topic_b and topic_a != topic_b:
        return (
            False,
            topic_a,
            [f"Different claim topics: {topic_a} vs {topic_b}."],
        )

    if actors_a and actors_b and actors_a != actors_b:
        return (
            False,
            subj_a or "unknown",
            [f"Different actor scopes: {sorted(actors_a)} vs {sorted(actors_b)}."],
        )

    if subj_a == subj_b and subj_a:
        return True, topic_a or subj_a, []

    if topic_a and topic_b and topic_a == topic_b:
        return True, topic_a, []

    # General structured comparison when subjects share concrete domain concepts & unit
    toks_a = _structured_subject_tokens(claim_a)
    toks_b = _structured_subject_tokens(claim_b)
    unit_a = (claim_a.normalized_unit or "").strip().lower()
    unit_b = (claim_b.normalized_unit or "").strip().lower()
    if toks_a and toks_b:
        overlap = toks_a & toks_b
        min_req = max(1, min(len(toks_a), len(toks_b)))
        if (
            overlap
            and len(overlap) / float(min_req) >= 0.5
            and (unit_a == unit_b or not unit_a or not unit_b)
        ):
            return True, topic_a or "_".join(sorted(overlap)), []

    # Active/passive voice equivalence: e.g. "Employees must submit expense claims..." vs
    # "Expense claims shall be submitted..." when one subject is a generic actor and the other's
    # concrete subject tokens appear in the object/claim text with matching unit.
    if unit_a == unit_b or not unit_a or not unit_b:
        if not toks_a and toks_b:
            body_a = set(
                re.findall(r"[a-z]{3,}", f"{claim_a.object_value} {claim_a.claim_text}".lower())
            )
            if toks_b <= body_a:
                return True, topic_a or "_".join(sorted(toks_b)), []
        if not toks_b and toks_a:
            body_b = set(
                re.findall(r"[a-z]{3,}", f"{claim_b.object_value} {claim_b.claim_text}".lower())
            )
            if toks_a <= body_b:
                return True, topic_a or "_".join(sorted(toks_a)), []

    return (
        False,
        subj_a or "unknown",
        [f"Incompatible subjects: '{claim_a.subject}' vs '{claim_b.subject}'."],
    )


def _predicate_family(predicate: str) -> str:
    norm = predicate.strip().lower()
    if norm in _FACT_PREDICATES:
        return "fact"
    if norm in _OBLIGATION_PREDICATES:
        return "obligation"
    if norm in _PERMISSION_PREDICATES:
        return "permission"
    if norm in _RESTRICTION_PREDICATES:
        return "restriction"
    if norm in _AMENDMENT_ACTION_PREDICATES:
        return "amendment_action"
    if norm == "effective_date":
        return "effective_date"
    return norm


def _predicates_compatible(
    claim_a: ExtractedClaim, claim_b: ExtractedClaim
) -> tuple[bool, str, str, list[str]]:
    """Evaluate predicate compatibility.

    Returns (compatible, normalized_predicate_label, deontic_relation, reasons)
    where deontic_relation is 'aligned', 'deontic_conflict', or 'incompatible'.
    """
    fam_a = _predicate_family(claim_a.predicate)
    fam_b = _predicate_family(claim_b.predicate)

    if fam_a == fam_b:
        if fam_a == "fact" and (
            (claim_a.claim_type == ClaimType.FINANCIAL.value)
            != (claim_b.claim_type == ClaimType.FINANCIAL.value)
        ):
            # Financial facts vs non-financial facts on generic subject shouldn't collide
            if _extract_topic(claim_a) != _extract_topic(claim_b):
                return (
                    False,
                    fam_a,
                    "incompatible",
                    ["Incompatible claim types for factual comparison."],
                )
        return True, fam_a, "aligned", []

    # Obligation and factual/entitlement assertions on the same subject/topic are compatible
    if {fam_a, fam_b} == {"fact", "obligation"}:
        if (claim_a.claim_type == ClaimType.FINANCIAL.value) != (
            claim_b.claim_type == ClaimType.FINANCIAL.value
        ) and _extract_topic(claim_a) != _extract_topic(claim_b):
            return (
                False,
                "fact_vs_obligation",
                "incompatible",
                ["Incompatible claim types for obligation/factual comparison."],
            )
        return True, "positive_assertion", "aligned", []

    # Substantive amendment actions (e.g., standardizing a specific policy topic) compare cleanly
    # against substantive facts/obligations when both resolve to the same policy topic.
    if {fam_a, fam_b} in ({"fact", "amendment_action"}, {"obligation", "amendment_action"}):
        topic_a = _extract_topic(claim_a)
        topic_b = _extract_topic(claim_b)
        if topic_a is not None and topic_a == topic_b:
            return True, "positive_assertion", "aligned", []

    # Quantitative cap restrictions ("must not exceed INR X") vs cap facts ("is limited to INR Y")
    # on a shared numeric topic must be compared by normalized values rather than rejected.
    if {fam_a, fam_b} in ({"fact", "restriction"}, {"obligation", "restriction"}) and (
        claim_a.normalized_value is not None
        and claim_b.normalized_value is not None
        and _extract_topic(claim_a) is not None
        and _extract_topic(claim_a) == _extract_topic(claim_b)
    ):
        return True, "cap_comparison", "aligned", []

    # Obligation vs restriction on the same subject/action is a deontic conflict
    if {fam_a, fam_b} in ({"obligation", "restriction"}, {"permission", "restriction"}):
        return True, f"{fam_a}_vs_{fam_b}", "deontic_conflict", []

    # Mandatory approval obligation vs informal/asserted approval on same policy topic
    if {fam_a, fam_b} == {"obligation", "permission"}:
        topic_a = _extract_topic(claim_a)
        topic_b = _extract_topic(claim_b)
        if topic_a is not None and topic_a == topic_b:
            obl_claim = claim_a if fam_a == "obligation" else claim_b
            perm_claim = claim_b if fam_a == "obligation" else claim_a
            perm_txt = (
                f"{perm_claim.predicate} {perm_claim.object_value} {perm_claim.claim_text}".lower()
            )
            obl_txt = (
                f"{obl_claim.predicate} {obl_claim.object_value} {obl_claim.claim_text}".lower()
            )
            if any(k in perm_txt for k in ("approves", "sufficient approval", "not a ")) and any(
                k in obl_txt for k in ("requires", "written approval", "written-approval")
            ):
                return True, "obligation_vs_permission", "deontic_conflict", []

    return (
        False,
        f"{fam_a}_vs_{fam_b}",
        "incompatible",
        [f"Incompatible predicates: '{claim_a.predicate}' vs '{claim_b.predicate}'."],
    )


def _resolve_validity_window(ctx: ClaimContext) -> tuple[date | None, date | None, bool]:
    meta = ctx.claim.claim_metadata or {}
    if meta.get("ambiguous_date"):
        return None, None, True

    valid_from: date | None = None
    valid_to: date | None = None

    raw_from = meta.get("valid_from") or meta.get("effective_from")
    raw_to = meta.get("valid_to") or meta.get("effective_to") or meta.get("expiry_date")
    if isinstance(raw_from, str):
        valid_from = date.fromisoformat(raw_from)
    elif isinstance(raw_from, date):
        valid_from = raw_from

    if isinstance(raw_to, str):
        valid_to = date.fromisoformat(raw_to)
    elif isinstance(raw_to, date):
        valid_to = raw_to

    if valid_from is None and ctx.version is not None and ctx.version.effective_date is not None:
        valid_from = ctx.version.effective_date
    if valid_from is None and ctx.document is not None and ctx.document.effective_date is not None:
        valid_from = ctx.document.effective_date

    return valid_from, valid_to, False


def _validity_overlaps(
    ctx_a: ClaimContext, ctx_b: ClaimContext, as_of_date: date | None
) -> tuple[bool, bool, list[str]]:
    """Return (overlapping, date_ambiguous, reasons)."""
    a_from, a_to, a_ambig = _resolve_validity_window(ctx_a)
    b_from, b_to, b_ambig = _resolve_validity_window(ctx_b)
    if a_ambig or b_ambig:
        return False, True, ["Claim carries an ambiguous validity date."]

    if as_of_date is not None:
        reasons: list[str] = []
        if a_from is not None and as_of_date < a_from:
            reasons.append(f"Claim {ctx_a.claim.claim_id} not yet effective on {as_of_date}.")
        if a_to is not None and as_of_date > a_to:
            reasons.append(f"Claim {ctx_a.claim.claim_id} expired before {as_of_date}.")
        if b_from is not None and as_of_date < b_from:
            reasons.append(f"Claim {ctx_b.claim.claim_id} not yet effective on {as_of_date}.")
        if b_to is not None and as_of_date > b_to:
            reasons.append(f"Claim {ctx_b.claim.claim_id} expired before {as_of_date}.")
        if reasons:
            return False, False, reasons
        return True, False, []

    if a_to is not None and b_from is not None and a_to < b_from:
        return False, False, [f"Validity windows are disjoint ({a_to} < {b_from})."]
    if b_to is not None and a_from is not None and b_to < a_from:
        return False, False, [f"Validity windows are disjoint ({b_to} < {a_from})."]
    return True, False, []


def _parse_decimal(value: str | None) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(value.strip())
    except (InvalidOperation, ValueError):
        return None


def _convert_exact_unit_pair(
    dec_a: Decimal,
    unit_a: str | None,
    dec_b: Decimal,
    unit_b: str | None,
) -> tuple[bool, Decimal, Decimal, str | None]:
    """Convert exact fixed-ratio units (weeks<->days, years<->months, hours<->workdays)."""
    ua = (unit_a or "").strip().lower()
    ub = (unit_b or "").strip().lower()
    if ua == ub:
        return True, dec_a, dec_b, unit_a

    pair = {ua, ub}
    if pair == {"calendar_days", "days"}:
        return True, dec_a, dec_b, "days"
    if pair == {"weeks", "days"}:
        va = dec_a * Decimal("7") if ua == "weeks" else dec_a
        vb = dec_b * Decimal("7") if ub == "weeks" else dec_b
        return True, va, vb, "days"
    if pair == {"years", "months"}:
        va = dec_a * Decimal("12") if ua == "years" else dec_a
        vb = dec_b * Decimal("12") if ub == "years" else dec_b
        return True, va, vb, "months"
    if pair == {"hours", "days"}:
        va = dec_a / Decimal("8") if ua == "hours" else dec_a
        vb = dec_b / Decimal("8") if ub == "hours" else dec_b
        return True, va, vb, "days"
    return False, dec_a, dec_b, None


def _within_tolerance(a: Decimal, b: Decimal) -> bool:
    if a == b:
        return True
    diff = abs(a - b)
    scale = max(abs(a), abs(b), Decimal("1"))
    return diff <= (scale * Decimal("0.01"))


def _has_conditional_scope(ctx: ClaimContext) -> bool:
    if ctx.evidence is not None and (
        ctx.evidence.evidence_category == EvidenceCategory.EXCEPTION_EXCLUSION.value
    ):
        return True
    if bool((ctx.claim.claim_metadata or {}).get("conditional")):
        return True
    return bool(_CONDITIONAL_QUALIFIER_RE.search(ctx.claim.claim_text))


def _action_core_tokens(text: str) -> set[str]:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", text.lower())
    tokens = {tok for tok in cleaned.split() if tok and tok not in _STOPWORDS and not tok.isdigit()}
    return tokens


def compare_claim_contexts(
    ctx_a: ClaimContext,
    ctx_b: ClaimContext,
    *,
    as_of_date: date | None = None,
) -> CrossDocumentClaimComparison:
    """Deterministically compare two claims while enforcing provenance and compatibility gates."""
    claim_a = ctx_a.claim
    claim_b = ctx_b.claim
    comp_id = _comparison_id(claim_a.claim_id, claim_b.claim_id, as_of_date)

    prov_a_ok, prov_a_reasons = _has_valid_provenance(ctx_a)
    prov_b_ok, prov_b_reasons = _has_valid_provenance(ctx_b)
    provenance_valid = prov_a_ok and prov_b_ok

    inj_a_ok, inj_a_reasons = _is_injection_free(ctx_a)
    inj_b_ok, inj_b_reasons = _is_injection_free(ctx_b)
    injection_free = inj_a_ok and inj_b_ok

    subj_ok, norm_subj, subj_reasons = _subjects_compatible(claim_a, claim_b)
    pred_ok, norm_pred, deontic_rel, pred_reasons = _predicates_compatible(claim_a, claim_b)
    validity_ok, date_ambig, validity_reasons = _validity_overlaps(ctx_a, ctx_b, as_of_date)

    unit_a = (claim_a.normalized_unit or "").strip() or None
    unit_b = (claim_b.normalized_unit or "").strip() or None
    dec_a_pre = _parse_decimal(claim_a.normalized_value)
    dec_b_pre = _parse_decimal(claim_b.normalized_value)
    units_compatible = True
    unit_reasons: list[str] = []
    conv_a = dec_a_pre
    conv_b = dec_b_pre
    canonical_unit = unit_a

    if unit_a != unit_b:
        if dec_a_pre is not None and dec_b_pre is not None:
            ok_conv, ca, cb, canon_u = _convert_exact_unit_pair(
                dec_a_pre, unit_a, dec_b_pre, unit_b
            )
            if ok_conv:
                conv_a, conv_b, canonical_unit = ca, cb, canon_u
            else:
                units_compatible = False
                unit_reasons.append(
                    f"Incompatible units or currencies: "
                    f"'{unit_a or 'none'}' vs '{unit_b or 'none'}'."
                )
        else:
            units_compatible = False
            unit_reasons.append(
                f"Incompatible units or currencies: '{unit_a or 'none'}' vs '{unit_b or 'none'}'."
            )

    all_reasons = (
        prov_a_reasons
        + prov_b_reasons
        + inj_a_reasons
        + inj_b_reasons
        + subj_reasons
        + pred_reasons
        + validity_reasons
        + unit_reasons
    )

    def _build_result(
        comp_type: ComparisonType,
        rationale: str,
        *,
        is_dup: bool = False,
        eligible: bool = False,
    ) -> CrossDocumentClaimComparison:
        return CrossDocumentClaimComparison(
            comparison_id=comp_id,
            claim_a_id=claim_a.claim_id,
            claim_b_id=claim_b.claim_id,
            evidence_a_id=claim_a.evidence_id if prov_a_ok else None,
            evidence_b_id=claim_b.evidence_id if prov_b_ok else None,
            document_a_id=claim_a.document_id,
            document_b_id=claim_b.document_id,
            version_a_id=claim_a.document_version_id,
            version_b_id=claim_b.document_version_id,
            comparison_type=comp_type,
            is_duplicate_claim=is_dup,
            normalized_subject=norm_subj,
            normalized_predicate=norm_pred,
            rationale=rationale,
            eligibility=ComparisonEligibilityChecks(
                provenance_valid=provenance_valid,
                injection_free=injection_free,
                subjects_compatible=subj_ok,
                predicates_compatible=pred_ok,
                units_compatible=units_compatible,
                validity_overlapping=validity_ok,
                eligible_for_contradiction=eligible,
                reasons=all_reasons,
            ),
            as_of_date=as_of_date,
        )

    # Gate 1: Missing or invalid provenance -> MISSING_INFORMATION
    if not provenance_valid:
        return _build_result(
            ComparisonType.MISSING_INFORMATION,
            "Cannot compare claims without valid verbatim evidence provenance: "
            + " ".join(prov_a_reasons + prov_b_reasons),
        )

    # Gate 2: Injection-flagged content -> UNRESOLVED_AMBIGUITY
    if not injection_free:
        return _build_result(
            ComparisonType.UNRESOLVED_AMBIGUITY,
            "Comparison blocked due to prompt-injection flags in source evidence: "
            + " ".join(inj_a_reasons + inj_b_reasons),
        )

    # Gate 3: Incompatible subjects/actors/scopes or predicates -> CONTEXTUAL_DIFFERENCE
    if not subj_ok or not pred_ok:
        return _build_result(
            ComparisonType.CONTEXTUAL_DIFFERENCE,
            "Claims address different contexts and are not comparable for contradiction: "
            + " ".join(subj_reasons + pred_reasons),
        )
    scopes_ok, scope_msg = _scopes_overlap(ctx_a, ctx_b)
    if not scopes_ok:
        return _build_result(
            ComparisonType.CONTEXTUAL_DIFFERENCE,
            scope_msg or "Claims govern non-overlapping regional or contractual scopes.",
        )

    # Gate 4: Ambiguous date or non-overlapping validity window
    if date_ambig:
        return _build_result(
            ComparisonType.UNRESOLVED_AMBIGUITY,
            " ".join(validity_reasons),
        )
    if not validity_ok:
        return _build_result(
            ComparisonType.CONTEXTUAL_DIFFERENCE,
            "Claims apply to non-overlapping validity periods: " + " ".join(validity_reasons),
        )

    # Gate 5: Check missing normalization (after exact duplicates and deontic conflicts)
    missing_norm_a = claim_a.normalized_value is None and claim_a.normalized_date is None
    missing_norm_b = claim_b.normalized_value is None and claim_b.normalized_date is None

    # Gate 5a: Exact duplicate claim text
    norm_text_a = " ".join(claim_a.claim_text.strip().lower().split())
    norm_text_b = " ".join(claim_b.claim_text.strip().lower().split())
    if norm_text_a == norm_text_b:
        return _build_result(
            ComparisonType.EXACT_AGREEMENT,
            "Claims express the exact same statement with verified evidence provenance.",
            is_dup=True,
            eligible=True,
        )

    # Gate 5b: Incompatible currencies or units when both carry units or values
    if not units_compatible and not (
        (missing_norm_a and unit_a is None) or (missing_norm_b and unit_b is None)
    ):
        return _build_result(
            ComparisonType.UNRESOLVED_AMBIGUITY,
            " ".join(unit_reasons),
        )

    # Gate 6: Deontic conflict (e.g. must vs must_not on overlapping action tokens)
    if deontic_rel == "deontic_conflict":
        tokens_a = _action_core_tokens(claim_a.object_value)
        tokens_b = _action_core_tokens(claim_b.object_value)
        if tokens_a & tokens_b:
            cond_a = _has_conditional_scope(ctx_a)
            cond_b = _has_conditional_scope(ctx_b)
            if cond_a != cond_b or (cond_a and cond_b):
                return _build_result(
                    ComparisonType.PARTIAL_CONTRADICTION,
                    "Conditional deontic conflict between obligation/permission and restriction.",
                    eligible=True,
                )
            return _build_result(
                ComparisonType.DIRECT_CONTRADICTION,
                "Direct deontic contradiction between obligation/permission and restriction.",
                eligible=True,
            )
        return _build_result(
            ComparisonType.CONTEXTUAL_DIFFERENCE,
            "Deontic predicates govern distinct actions.",
        )

    # Gate 7: Missing normalization prevents deterministic value comparison
    if missing_norm_a or missing_norm_b:
        return _build_result(
            ComparisonType.MISSING_INFORMATION,
            "One or both claims lack normalized values required for deterministic comparison.",
        )

    # Gate 8: Numeric / Value / Date deterministic comparison
    if (
        claim_a.normalized_date is not None
        and claim_b.normalized_date is not None
        and unit_a is None
        and unit_b is None
    ):
        if claim_a.normalized_date == claim_b.normalized_date:
            return _build_result(
                ComparisonType.SEMANTIC_AGREEMENT,
                f"Both claims resolve to the same ISO date {claim_a.normalized_date.isoformat()}.",
                eligible=True,
            )
        return _build_result(
            ComparisonType.DIRECT_CONTRADICTION,
            f"Conflicting dates: {claim_a.normalized_date.isoformat()} vs "
            f"{claim_b.normalized_date.isoformat()}.",
            eligible=True,
        )

    neg_a = bool(_NEGATION_MARKER_RE.search(claim_a.object_value or claim_a.claim_text))
    neg_b = bool(_NEGATION_MARKER_RE.search(claim_b.object_value or claim_b.claim_text))

    dec_a = conv_a if conv_a is not None else _parse_decimal(claim_a.normalized_value)
    dec_b = conv_b if conv_b is not None else _parse_decimal(claim_b.normalized_value)
    if dec_a is not None and dec_b is not None:
        unit_suffix = f" {canonical_unit}" if canonical_unit else ""
        if _within_tolerance(dec_a, dec_b) and neg_a == neg_b:
            return _build_result(
                ComparisonType.SEMANTIC_AGREEMENT,
                f"Claims agree on normalized value {dec_a}{unit_suffix}.",
                eligible=True,
            )
        op_a = (claim_a.claim_metadata or {}).get("operator")
        op_b = (claim_b.claim_metadata or {}).get("operator")
        has_same_sided_threshold = (
            op_a is not None
            and op_b is not None
            and (
                (op_a in {"gt", "gte"} and op_b in {"gt", "gte"})
                or (op_a in {"lt", "lte"} and op_b in {"lt", "lte"})
            )
        )
        if has_same_sided_threshold:
            return _build_result(
                ComparisonType.PARTIAL_CONTRADICTION,
                f"Partial threshold conflict ({op_a} {dec_a}{unit_suffix} vs "
                f"{op_b} {dec_b}{unit_suffix}): rules agree on part of the range and conflict "
                "across the intermediate interval.",
                eligible=True,
            )
        if _has_conditional_scope(ctx_a) or _has_conditional_scope(ctx_b):
            return _build_result(
                ComparisonType.PARTIAL_CONTRADICTION,
                f"Partial value conflict ({dec_a}{unit_suffix} vs {dec_b}{unit_suffix}) "
                "with conditional or exception qualifier.",
                eligible=True,
            )
        return _build_result(
            ComparisonType.DIRECT_CONTRADICTION,
            f"Direct numeric conflict: {dec_a}{unit_suffix} vs {dec_b}{unit_suffix}.",
            eligible=True,
        )

    if claim_a.normalized_value is not None and claim_b.normalized_value is not None:
        if claim_a.normalized_value == claim_b.normalized_value:
            return _build_result(
                ComparisonType.SEMANTIC_AGREEMENT,
                f"Claims agree on normalized value '{claim_a.normalized_value}'.",
                eligible=True,
            )
        return _build_result(
            ComparisonType.DIRECT_CONTRADICTION,
            f"Conflicting normalized values: '{claim_a.normalized_value}' vs "
            f"'{claim_b.normalized_value}'.",
            eligible=True,
        )

    return _build_result(
        ComparisonType.UNRESOLVED_AMBIGUITY,
        "Claims could not be deterministically equated or contradicted.",
    )


def _load_claim_context(db: Session, claim_id: str) -> ClaimContext:
    claim = get_claim_by_id(db, claim_id)
    if claim is None:
        raise NotFoundError("Claim not found.", details={"claim_id": claim_id})
    evidence = get_evidence_by_id(db, claim.evidence_id) if claim.evidence_id else None
    document = get_document_by_id(db, claim.document_id) if claim.document_id else None
    version = db.get(DocumentVersion, claim.document_version_id)
    return ClaimContext(claim=claim, evidence=evidence, document=document, version=version)


def compare_claims_by_ids(
    db: Session,
    claim_ids: list[str],
    *,
    as_of_date: date | None = None,
) -> list[CrossDocumentClaimComparison]:
    """Load claims and provenance from SQLite and run deterministic pairwise comparisons."""
    contexts = [_load_claim_context(db, cid) for cid in claim_ids]
    results: list[CrossDocumentClaimComparison] = []
    for idx in range(len(contexts)):
        for jdx in range(idx + 1, len(contexts)):
            results.append(
                compare_claim_contexts(contexts[idx], contexts[jdx], as_of_date=as_of_date)
            )
    return results


def compare_claims_request(
    db: Session,
    claim_ids: list[str],
    *,
    as_of_date: date | None = None,
) -> ClaimCompareResponse:
    """Validate claim comparison request and return deterministic pairwise comparisons."""
    if len(claim_ids) != len(set(claim_ids)):
        raise ValidationError(
            "claim_ids must not contain duplicates.",
            details={"claim_ids": claim_ids},
        )
    comparisons = compare_claims_by_ids(db, claim_ids, as_of_date=as_of_date)
    return ClaimCompareResponse(
        as_of_date=as_of_date,
        total_pairs=len(comparisons),
        comparisons=comparisons,
    )
