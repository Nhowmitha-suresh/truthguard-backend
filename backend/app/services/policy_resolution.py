"""General evidence-based policy applicability, precedence, and conflict resolution."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from app.database.models.document import Document
from app.schemas.enums import DocumentType, GraphEdgeType

ProvisionRole = Literal[
    "ORIGINAL_POLICY",
    "AMENDMENT",
    "OVERRIDE",
    "EXCEPTION",
    "INACTIVE_DRAFT",
]

ConflictSemantics = Literal[
    "ACTIVE_CONFLICT",
    "SUPERSEDED",
    "EXCEPTION",
    "INACTIVE_DRAFT",
    "NOT_APPLICABLE",
    "UNRESOLVED",
]

_DIST_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:km|kilometers?|kilometres?)\b", re.IGNORECASE)
_WITHIN_DIST_RE = re.compile(
    r"within\s+(?:a\s+)?(\d+(?:\.\d+)?)\s*(?:km|kilometers?|kilometres?)",
    re.IGNORECASE,
)
_BAND_RE = re.compile(r"\bband\s*(\d+)\b", re.IGNORECASE)
_BAND_MIN_RE = re.compile(r"\bband\s*(\d+)\s*\+", re.IGNORECASE)
_FULLTIME_RE = re.compile(r"\bfull[\s-]?time\b|\bfulltime\b|\bfte\b", re.IGNORECASE)
_PARTTIME_RE = re.compile(r"\bpart[\s-]?time\b", re.IGNORECASE)
_CONTRACTOR_RE = re.compile(r"\b(?:contractor|freelance|consultant|intern)\b", re.IGNORECASE)
_CTO_APPROVAL_RE = re.compile(
    r"(?:"
    r"written\s+(?:approval\s+by\s+(?:the\s+)?cto|cto\s+approval)"
    r"|approved\s+by\s+(?:the\s+)?cto"
    r"|cto\s+written\s+approval"
    r"|with\s+(?:documented\s+)?cto\s+approval"
    r"|have\s+written\s+cto\s+approval"
    r")",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class QueryPolicyContext:
    """Structured policy applicability signals extracted from a user question."""

    topic: str | None = None
    distance_km: float | None = None
    band: int | None = None
    roles: frozenset[str] = field(default_factory=frozenset)
    division: str | None = None
    employment_category: str | None = None
    has_cto_approval: bool = False


@dataclass(frozen=True)
class ProvisionApplicability:
    """Outcome of evaluating a policy provision against query and temporal context."""

    applicable: bool
    role: ProvisionRole
    conflict_semantics: ConflictSemantics | None = None
    reason: str = ""
    requires_full_time: bool = False
    missing_employment_category: bool = False
    requires_cto_approval: bool = False
    cto_approval_missing: bool = False
    prerequisite_statuses: dict[str, str] = field(default_factory=dict)
    include_as_exception_context: bool = False
    satisfied_conditions: list[str] = field(default_factory=list)
    not_satisfied_conditions: list[str] = field(default_factory=list)
    exception_status: Literal["APPLICABLE", "NOT_APPLICABLE", "UNRESOLVED"] | None = None


_TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "in_office_attendance": (
        "in-office",
        "in office",
        "on-site",
        "onsite",
        "work from the office",
        "come into the office",
        "days per week",
        "days/week",
        "rto",
        "work from home",
        "work remotely",
        "wfh",
        "carve-out exception",
        "office hub",
    ),
    "travel_class": ("business class", "premium economy", "flight", "airfare", "overseas"),
    "referral_bonus": ("referral", "refer a friend", "refer a candidate"),
    "parental_leave": ("parental leave", "caregiver", "maternity", "paternity"),
    "pto_carryover": (
        "pto",
        "privilege leave",
        "carry over",
        "carryover",
        "roll over",
        "rollover",
    ),
    "notice_period": ("notice period", "calendar days", "weeks (", "resignation"),
    "security": ("sso password", "mfa", "multi-factor", "authenticator"),
    "expense_policy": ("alcohol", "client-facing dinner", "expense"),
    "equipment_stipend": ("stipend", "home office setup"),
    "recruitment": ("bar raiser", "external hire", "cooling-off", "interview loop"),
    "sick_leave": ("sick days", "sick leave", "bereavement"),
    "ai_tools": ("external ai tools", "enterprise gemini", "github copilot"),
}


_BOILERPLATE_RE = re.compile(
    r"(?:"
    r"^\s*section\s+\d+\s*:"
    r"|^\s*document\s+id\s*:"
    r"|^\s*policy\s+domain\b"
    r"|\bpage\s+\d+\s+of\s+\d+\s*$"
    r")",
    re.IGNORECASE,
)


def is_boilerplate_or_header(text: str) -> bool:
    """Return True if text is a page footer, section heading, or document banner."""
    stripped = (text or "").strip()
    if not stripped or len(stripped) < 12:
        return True
    lines = [line.strip() for line in stripped.splitlines() if line.strip()]
    if len(lines) > 1:
        return all(_BOILERPLATE_RE.search(line) or len(line) < 12 for line in lines)
    return bool(_BOILERPLATE_RE.search(stripped))


def is_exception_provision_text(text: str) -> bool:
    """Return True if text describes a narrow role/division conditional exception."""
    low = (text or "").lower()
    return (
        "carve-out" in low
        or "carve out" in low
        or ("exception" in low and ("may retain" in low or "written approval" in low))
        or ("may retain" in low and ("approval" in low or "band " in low))
    )


def text_matches_topic(text: str, topic: str) -> bool:
    """Return True if text contains keywords associated with the given policy topic."""
    low = (text or "").lower()
    kws = _TOPIC_KEYWORDS.get(topic)
    if not kws:
        return False
    return any(k in low for k in kws)


def classify_provision_topic(text: str, explicit_topic: str | None = None) -> str | None:
    """Classify a policy question, claim, or evidence text into a general policy topic."""
    if explicit_topic:
        norm = explicit_topic.strip().lower()
        if any(k in norm for k in ("attendance", "remote", "rto", "office", "wfh", "commute")):
            return "in_office_attendance"
        if any(k in norm for k in ("flight", "business_class", "travel")):
            return "travel_class"
        if "referral" in norm:
            return "referral_bonus"
        if "parental" in norm or "caregiver" in norm:
            return "parental_leave"
        if "notice" in norm:
            return "notice_period"
        if "pto" in norm or "carryover" in norm or "privilege_leave" in norm:
            return "pto_carryover"

    low = (text or "").lower()
    if any(k in low for k in ("stipend", "home office setup")):
        return "equipment_stipend"
    if (
        any(k in low for k in ("$", "₹", "usd", "inr"))
        and "office" not in low
        and "days per week" not in low
    ):
        return "compensation_bonus"
    if any(
        k in low
        for k in (
            "in-office",
            "in office",
            "on-site",
            "onsite",
            "work from the office",
            "come into the office",
            "days per week",
            "days/week",
            "rto",
            "work from home",
            "work remotely",
            "wfh",
            "carve-out exception",
            "office hub",
        )
    ):
        return "in_office_attendance"
    if any(
        k in low
        for k in ("business class", "premium economy", "flight", "airfare", "overseas")
    ):
        return "travel_class"
    if any(k in low for k in ("referral", "refer a friend", "refer a candidate")):
        return "referral_bonus"
    if any(k in low for k in ("parental leave", "caregiver", "maternity", "paternity")):
        return "parental_leave"
    if any(
        k in low
        for k in ("pto", "privilege leave", "carry over", "carryover", "roll over", "rollover")
    ):
        return "pto_carryover"
    if any(k in low for k in ("notice period", "calendar days", "weeks (", "resignation")):
        return "notice_period"
    if any(k in low for k in ("sso password", "mfa", "multi-factor", "authenticator")):
        return "security"
    if any(k in low for k in ("alcohol", "client-facing dinner", "expense")):
        return "expense_policy"
    if any(k in low for k in ("bar raiser", "external hire", "cooling-off", "interview loop")):
        return "recruitment"
    if any(k in low for k in ("sick days", "sick leave", "bereavement")):
        return "sick_leave"
    if any(k in low for k in ("external ai tools", "enterprise gemini", "github copilot")):
        return "ai_tools"
    if "wfa relocation" in low:
        return "wfa_relocation"
    return None


_DIVISION_RE = re.compile(
    r"\b(?:in\s+the\s+|division[:\s]+)([a-z0-9 &/\-]+?)\s+division\b",
    re.IGNORECASE,
)


def extract_query_policy_context(query: str) -> QueryPolicyContext:
    """Extract general subject, distance, band/role, division, employment type, and approval."""
    q = query or ""
    low = q.lower()
    topic = classify_provision_topic(q)

    dist_match = _DIST_RE.search(q)
    distance_km = float(dist_match.group(1)) if dist_match else None

    band_match = _BAND_RE.search(q)
    band = int(band_match.group(1)) if band_match else None

    div_match = _DIVISION_RE.search(q)
    division = re.sub(r"\s+", " ", div_match.group(1)).strip().lower() if div_match else None

    roles: set[str] = set()
    role_tokens = (
        "principal",
        "staff",
        "executive",
        "director",
        "senior",
        "engineer",
        "researcher",
    )
    for token in role_tokens:
        if re.search(rf"\b{token}\b", low):
            roles.add(token)

    employment_category: str | None = None
    if _FULLTIME_RE.search(q):
        employment_category = "full-time"
    elif _PARTTIME_RE.search(q):
        employment_category = "part-time"
    elif _CONTRACTOR_RE.search(q):
        employment_category = "contractor"

    has_cto_approval = bool(_CTO_APPROVAL_RE.search(q))
    return QueryPolicyContext(
        topic=topic,
        distance_km=distance_km,
        band=band,
        roles=frozenset(roles),
        division=division,
        employment_category=employment_category,
        has_cto_approval=has_cto_approval,
    )


def is_inactive_draft_document(
    doc: Document | None,
    eff_date: date | None,
    as_of_date: date,
) -> bool:
    """Return True if a document is an unratified draft or not yet effective on as_of_date."""
    if doc is None:
        return False
    meta = doc.document_metadata or {}
    if bool(meta.get("is_draft")):
        return True
    fname_low = (doc.filename or "").lower()
    span_low = (doc.classification_evidence_span or "").lower()
    if "draft" in fname_low and ("not ratified" in span_low or eff_date is None):
        return True
    if eff_date is not None and eff_date > as_of_date:
        return True
    return False


def is_override_directive_document(
    doc: Document | None,
    eff_date: date | None,
    as_of_date: date,
) -> bool:
    """Return True if doc is an approved, active higher-authority override directive."""
    if doc is None or is_inactive_draft_document(doc, eff_date, as_of_date):
        return False
    if int(doc.authority_rank or 0) < 70:
        return False
    if eff_date is None or eff_date > as_of_date:
        return False
    span_low = (doc.classification_evidence_span or "").lower()
    return (
        doc.document_type == DocumentType.REGULATORY.value
        or "override" in span_low
        or "directive" in span_low
        or "supreme" in span_low
    )


def evaluate_provision_applicability(
    text: str,
    *,
    doc: Document | None,
    eff_date: date | None,
    as_of_date: date,
    query_ctx: QueryPolicyContext,
    superseded_doc_ids: set[str] | None = None,
    active_override_ranks: list[tuple[str, int, date]] | None = None,
) -> ProvisionApplicability:
    """Evaluate approval, effective date, topic, distance, role/exception, and employment match."""
    if is_inactive_draft_document(doc, eff_date, as_of_date):
        return ProvisionApplicability(
            applicable=False,
            role="INACTIVE_DRAFT",
            conflict_semantics="INACTIVE_DRAFT",
            reason="Document is an unratified draft or not yet effective on the requested date.",
        )

    if is_boilerplate_or_header(text):
        return ProvisionApplicability(
            applicable=False,
            role="ORIGINAL_POLICY",
            conflict_semantics="NOT_APPLICABLE",
            reason="Text is a document header, section title, or page footer.",
        )

    prov_topic = classify_provision_topic(text)
    if query_ctx.topic is not None:
        if prov_topic is not None and prov_topic != query_ctx.topic:
            return ProvisionApplicability(
                applicable=False,
                role="ORIGINAL_POLICY",
                conflict_semantics="NOT_APPLICABLE",
                reason=(
                    f"Provision topic '{prov_topic}' does not match "
                    f"query topic '{query_ctx.topic}'."
                ),
            )
        if (
            prov_topic is None
            and not text_matches_topic(text, query_ctx.topic)
            and not is_exception_provision_text(text)
        ):
            return ProvisionApplicability(
                applicable=False,
                role="ORIGINAL_POLICY",
                conflict_semantics="NOT_APPLICABLE",
                reason="Provision has no matching policy topic for the query.",
            )

    doc_id = doc.document_id if doc else ""
    doc_rank = int(doc.authority_rank or 0) if doc else 0
    if superseded_doc_ids and doc_id in superseded_doc_ids:
        return ProvisionApplicability(
            applicable=False,
            role="ORIGINAL_POLICY",
            conflict_semantics="SUPERSEDED",
            reason="Document has been superseded.",
        )

    if active_override_ranks:
        for ov_doc_id, ov_rank, ov_eff in active_override_ranks:
            if (
                doc_id != ov_doc_id
                and doc_rank < ov_rank
                and (eff_date is None or ov_eff > eff_date)
                and (query_ctx.topic is None or prov_topic == query_ctx.topic)
            ):
                return ProvisionApplicability(
                    applicable=False,
                    role="ORIGINAL_POLICY",
                    conflict_semantics="SUPERSEDED",
                    reason=(
                        f"Superseded on topic '{prov_topic or query_ctx.topic}' by "
                        f"higher-authority active override (rank {ov_rank}, "
                        f"effective {ov_eff.isoformat()})."
                    ),
                )

    low = (text or "").lower()

    # Carve-out / narrow role-based exception evaluation with independent prerequisites
    if is_exception_provision_text(text):
        prereqs: dict[str, str] = {}
        min_band_m = _BAND_MIN_RE.search(text or "")
        min_band = int(min_band_m.group(1)) if min_band_m else None
        needs_principal_or_staff = "principal" in low or "staff" in low or "executive" in low

        not_sat_reasons: list[str] = []
        sat_reasons: list[str] = []
        if min_band is not None:
            if query_ctx.band is not None:
                band_ok = query_ctx.band >= min_band
                prereqs[f"band_{min_band}_plus"] = "SATISFIED" if band_ok else "NOT_SATISFIED"
                if band_ok:
                    sat_reasons.append(
                        f"Band {query_ctx.band} satisfies the Band {min_band}+ prerequisite"
                    )
                else:
                    not_sat_reasons.append(
                        f"Band {query_ctx.band} does not qualify for the Band {min_band}+ exception"
                    )
            elif needs_principal_or_staff and (query_ctx.roles & {"principal", "staff"}):
                # Do not infer executive band from a senior-sounding title; keep UNKNOWN
                prereqs[f"band_{min_band}_plus"] = "UNKNOWN"
            else:
                prereqs[f"band_{min_band}_plus"] = "UNKNOWN"
        elif needs_principal_or_staff:
            role_ok = bool(query_ctx.roles & {"principal", "staff", "executive"})
            prereqs["qualifying_role"] = "SATISFIED" if role_ok else "NOT_SATISFIED"
            if not role_ok:
                not_sat_reasons.append("Stated role does not match the exception scope")

        if "core rag" in low or "truth guard" in low:
            if query_ctx.division:
                div_ok = "core rag" in query_ctx.division or "truth guard" in query_ctx.division
                prereqs["division_match"] = "SATISFIED" if div_ok else "NOT_SATISFIED"
                if div_ok:
                    sat_reasons.append("Division matches the exception scope")
                else:
                    not_sat_reasons.append(
                        f"Division '{query_ctx.division.title()}' is outside the exception scope"
                    )
            else:
                prereqs["division_match"] = "UNKNOWN"

        requires_cto = "cto" in low and ("approval" in low or "approved" in low)
        # Do not ask for CTO approval when the employee is already outside the exception scope
        if requires_cto and not any(s == "NOT_SATISFIED" for s in prereqs.values()):
            prereqs["written_cto_approval"] = (
                "SATISFIED" if query_ctx.has_cto_approval else "UNKNOWN"
            )
            if query_ctx.has_cto_approval:
                sat_reasons.append("Written CTO approval confirmed")

        if any(status == "NOT_SATISFIED" for status in prereqs.values()):
            return ProvisionApplicability(
                applicable=False,
                role="EXCEPTION",
                conflict_semantics="NOT_APPLICABLE",
                reason="Narrow carve-out exception prerequisites are not satisfied.",
                requires_cto_approval=requires_cto,
                prerequisite_statuses=prereqs,
                satisfied_conditions=sat_reasons,
                not_satisfied_conditions=not_sat_reasons,
                exception_status="NOT_APPLICABLE",
            )

        if all(status == "SATISFIED" for status in prereqs.values()) and prereqs:
            return ProvisionApplicability(
                applicable=True,
                role="EXCEPTION",
                conflict_semantics="EXCEPTION",
                reason="Narrow exception conditions and CTO approval are satisfied.",
                requires_cto_approval=requires_cto,
                cto_approval_missing=False,
                prerequisite_statuses=prereqs,
                satisfied_conditions=sat_reasons,
                exception_status="APPLICABLE",
            )

        return ProvisionApplicability(
            applicable=False,
            role="EXCEPTION",
            conflict_semantics="EXCEPTION",
            reason=(
                "Potential exception requires confirmation of unverified prerequisites "
                "(such as Band 6+ eligibility or written CTO approval)."
            ),
            requires_cto_approval=requires_cto,
            cto_approval_missing=requires_cto and not query_ctx.has_cto_approval,
            prerequisite_statuses=prereqs,
            include_as_exception_context=True,
            satisfied_conditions=sat_reasons,
            exception_status="UNRESOLVED",
        )

    # Distance radius check (e.g. "within 50 km" vs employee at 55 km)
    general_sat_conditions: list[str] = []
    general_prereqs: dict[str, str] = {}
    within_m = _WITHIN_DIST_RE.search(text or "")
    if within_m and query_ctx.distance_km is not None:
        radius_km = float(within_m.group(1))
        if query_ctx.distance_km > radius_km:
            return ProvisionApplicability(
                applicable=False,
                role="AMENDMENT"
                if doc and doc.document_type == DocumentType.AMENDMENT.value
                else "ORIGINAL_POLICY",
                conflict_semantics="NOT_APPLICABLE",
                reason=(
                    f"Distance {query_ctx.distance_km:g} km exceeds rule threshold "
                    f"of {radius_km:g} km."
                ),
                not_satisfied_conditions=[
                    f"Distance {query_ctx.distance_km:g} km exceeds the {radius_km:g} km threshold"
                ],
            )
        general_sat_conditions.append(
            f"Distance {query_ctx.distance_km:g} km is within the {radius_km:g} km threshold"
        )
        general_prereqs[f"distance_within_{radius_km:g}km"] = "SATISFIED"

    requires_full_time = bool(_FULLTIME_RE.search(text or ""))
    missing_emp_cat = requires_full_time and query_ctx.employment_category is None
    if requires_full_time and query_ctx.employment_category in {"part-time", "contractor"}:
        return ProvisionApplicability(
            applicable=False,
            role="OVERRIDE"
            if is_override_directive_document(doc, eff_date, as_of_date)
            else "ORIGINAL_POLICY",
            conflict_semantics="NOT_APPLICABLE",
            reason=(
                f"Provision applies to full-time employees, not "
                f"{query_ctx.employment_category}."
            ),
            requires_full_time=True,
            satisfied_conditions=general_sat_conditions,
            not_satisfied_conditions=[
                f"Rule requires full-time employment (stated: {query_ctx.employment_category})"
            ],
            prerequisite_statuses=general_prereqs,
        )

    role: ProvisionRole = "ORIGINAL_POLICY"
    if is_override_directive_document(doc, eff_date, as_of_date):
        role = "OVERRIDE"
    elif doc and doc.document_type == DocumentType.AMENDMENT.value:
        role = "AMENDMENT"

    return ProvisionApplicability(
        applicable=True,
        role=role,
        reason="Document is approved, effective on evaluation date, and applicable.",
        requires_full_time=requires_full_time,
        missing_employment_category=missing_emp_cat,
        satisfied_conditions=general_sat_conditions,
        prerequisite_statuses=general_prereqs,
    )


def active_override_docs_for_date(
    docs: list[Document],
    doc_eff_map: dict[str, date | None],
    as_of_date: date,
) -> list[tuple[str, int, date]]:
    """Return (document_id, authority_rank, effective_date) for active override directives."""
    overrides: list[tuple[str, int, date]] = []
    for d in docs:
        eff = doc_eff_map.get(d.document_id)
        if is_override_directive_document(d, eff, as_of_date) and eff is not None:
            overrides.append((d.document_id, int(d.authority_rank or 0), eff))
    return overrides


_CONFLICT_STOPWORDS = frozenset(
    {
        "about",
        "across",
        "active",
        "after",
        "approved",
        "based",
        "before",
        "between",
        "carry",
        "claim",
        "claims",
        "conflict",
        "conflicting",
        "conflicts",
        "current",
        "date",
        "dates",
        "different",
        "distinct",
        "document",
        "documents",
        "draft",
        "effective",
        "employee",
        "employees",
        "explicit",
        "from",
        "have",
        "override",
        "policy",
        "policies",
        "proposes",
        "requires",
        "rule",
        "rules",
        "supersession",
        "that",
        "their",
        "this",
        "value",
        "values",
        "with",
        "without",
    }
)


def _content_tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]{4,}", (text or "").lower())
        if tok not in _CONFLICT_STOPWORDS and not tok.isdigit()
    }


def is_active_relevant_conflict(
    *,
    rel_type: str,
    rel_meta: dict[str, Any] | None,
    explanation: str,
    src_doc: Document | None,
    tgt_doc: Document | None,
    src_eff: date | None,
    tgt_eff: date | None,
    as_of_date: date,
    query_ctx: QueryPolicyContext,
    superseded_doc_ids: set[str],
    active_overrides: list[tuple[str, int, date]],
    query_text: str = "",
    evidence_quotes: list[str] | None = None,
) -> bool:
    """Return True only for an unresolved ACTIVE_CONFLICT relevant to the query."""
    if rel_type not in {
        GraphEdgeType.CONTRADICTS.value,
        GraphEdgeType.TEMPORALLY_CONFLICTS.value,
    }:
        return False

    meta = rel_meta or {}
    if bool(meta.get("draft_not_authoritative")):
        return False
    if is_inactive_draft_document(src_doc, src_eff, as_of_date) or is_inactive_draft_document(
        tgt_doc, tgt_eff, as_of_date
    ):
        return False

    if src_doc and src_doc.document_id in superseded_doc_ids:
        return False
    if tgt_doc and tgt_doc.document_id in superseded_doc_ids:
        return False

    rel_topic = classify_provision_topic(
        explanation,
        explicit_topic=meta.get("topic") if isinstance(meta.get("topic"), str) else None,
    )
    if query_ctx.topic is not None and rel_topic is not None and rel_topic != query_ctx.topic:
        return False

    # If one approved document has strictly higher authority and newer-or-equal effective date,
    # it supersedes the lower-authority document rather than creating an unresolved conflict.
    if src_doc is not None and tgt_doc is not None:
        src_rank = int(src_doc.authority_rank or 0)
        tgt_rank = int(tgt_doc.authority_rank or 0)
        if src_rank > tgt_rank and (src_eff is None or tgt_eff is None or src_eff >= tgt_eff):
            return False
        if tgt_rank > src_rank and (src_eff is None or tgt_eff is None or tgt_eff >= src_eff):
            return False

    # If an active higher-rank override directive supersedes one of the two documents on this topic,
    # the lower-rank document is SUPERSEDED, not an active unresolved conflict.
    for d, eff in ((src_doc, src_eff), (tgt_doc, tgt_eff)):
        if d is None:
            continue
        d_rank = int(d.authority_rank or 0)
        for ov_id, ov_rank, ov_eff in active_overrides:
            if d.document_id != ov_id and d_rank < ov_rank and (eff is None or ov_eff > eff):
                return False

    # For custom/unseen topics or untagged conflicts, require lexical overlap with the query
    # or retrieved active evidence so unrelated document conflicts are not surfaced.
    if query_text or evidence_quotes:
        rel_tokens = _content_tokens(f"{explanation} {meta.get('topic', '')}")
        ref_tokens = _content_tokens(f"{query_text} {' '.join(evidence_quotes or [])}")
        if rel_tokens and ref_tokens and not (rel_tokens & ref_tokens):
            return False

    return True


_HOURS_QUERY_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*[- ]?hours?\b", re.IGNORECASE)
_GT_HOURS_RULE_RE = re.compile(
    r"(?:>|exceeding|more\s+than|over)\s*(\d+(?:\.\d+)?)\s*hours?\b",
    re.IGNORECASE,
)
_LT_HOURS_RULE_RE = re.compile(
    r"(?:under|less\s+than|below|<)\s*(\d+(?:\.\d+)?)\s*hours?\b",
    re.IGNORECASE,
)
_DAYS_PER_WEEK_RE = re.compile(r"\b(\d+)\s*days?\s*(?:per|/)\s*week\b", re.IGNORECASE)
_CLAUSE_PREFIX_RE = re.compile(r"^\[[A-Za-z0-9._-]+\]\s*")


def _clean_short_sentence(text: str) -> str:
    cleaned = _CLAUSE_PREFIX_RE.sub("", (text or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if "|" in cleaned:
        cleaned = " ".join(part.strip() for part in cleaned.split("|") if part.strip())
    if not cleaned:
        return ""
    if len(cleaned) > 180:
        first_sent = re.split(r"(?<=[.!?])\s+", cleaned)[0]
        cleaned = first_sent[:177].rstrip() + ("..." if len(first_sent) > 180 else "")
    if cleaned[-1] not in ".!?":
        cleaned += "."
    return cleaned


def deduplicate_evidence_items(items: list) -> list:
    """Deduplicate evidence items by (document_id, normalized quote) and table token overlap."""
    seen: dict[tuple[str, str], int] = {}
    result: list = []
    result_tokens: list[tuple[str, int | None, frozenset[str]]] = []
    for item in items:
        doc_id = str(getattr(item, "document_id", "") or "")
        page_num = getattr(item, "page_number", None)
        quote = str(getattr(item, "quote", "") or "")
        norm = _CLAUSE_PREFIX_RE.sub("", quote.strip())
        norm = re.sub(r"\s*\|\s*", " ", norm)
        norm = re.sub(r"\s+", " ", norm).strip().lower()
        key = (doc_id, norm[:180])
        toks = _content_tokens(norm)

        # Collapse wrapped PDF table duplicates on the same document & page
        dup_idx: int | None = seen.get(key)
        if dup_idx is None and toks:
            for idx, (r_doc, r_page, r_toks) in enumerate(result_tokens):
                if r_doc != doc_id or r_page != page_num or not r_toks:
                    continue
                smaller = min(len(toks), len(r_toks))
                if smaller >= 5 and len(toks & r_toks) / smaller >= 0.85:
                    dup_idx = idx
                    break

        if dup_idx is None:
            idx = len(result)
            seen[key] = idx
            result.append(item)
            result_tokens.append((doc_id, page_num, toks))
        else:
            existing_quote = str(getattr(result[dup_idx], "quote", "") or "")
            # Prefer clean pipe-delimited or prose row over wrapped multi-space table text
            is_existing_wrapped = "   " in existing_quote
            is_new_wrapped = "   " in quote
            if (is_existing_wrapped and not is_new_wrapped) or (
                "|" in existing_quote and "|" not in quote and not is_new_wrapped
            ):
                result[dup_idx] = item
                result_tokens[dup_idx] = (doc_id, page_num, toks)
    return result


def build_structured_policy_analysis(
    *,
    query_ctx: QueryPolicyContext,
    general_rule_quote: str | None = None,
    exception_quote: str | None = None,
    exception_prereqs: dict[str, str] | None = None,
    missing_emp_cat: bool = False,
    satisfied_conditions: list[str] | None = None,
    not_satisfied_conditions: list[str] | None = None,
    exception_status: str | None = None,
    classification: str = "SUPPORTED",
) -> dict[str, Any]:
    """Build structured analysis separating confirmed, satisfied, not-satisfied, and unknown."""
    confirmed: list[str] = []
    if query_ctx.distance_km is not None:
        dist = (
            int(query_ctx.distance_km)
            if float(query_ctx.distance_km).is_integer()
            else query_ctx.distance_km
        )
        confirmed.append(f"Office distance: {dist} km")
    if query_ctx.division:
        confirmed.append(f"Division: {query_ctx.division.title()}")
    if query_ctx.employment_category:
        confirmed.append(f"Employment category: {query_ctx.employment_category}")
    if query_ctx.band is not None:
        confirmed.append(f"Band level: Band {query_ctx.band}")
    if query_ctx.has_cto_approval:
        confirmed.append("Written CTO approval: Confirmed")

    sat_list = list(dict.fromkeys(satisfied_conditions or []))
    not_sat_list = list(dict.fromkeys(not_satisfied_conditions or []))

    unknown: list[str] = []
    if missing_emp_cat and query_ctx.employment_category is None:
        unknown.append("Employment category (full-time vs. part-time/contractor)")
    prereqs = dict(exception_prereqs or {})
    prereq_labels = {
        "full_time": "Full-time employment status",
        "band_6_plus": "Band 6+ eligibility (not inferred from job title)",
        "cto_approval": "Written CTO approval",
        "written_cto_approval": "Written CTO approval",
        "division_match": "Division eligibility",
        "distance_60km": "Office distance",
    }
    if exception_status != "NOT_APPLICABLE":
        for key, status in prereqs.items():
            if status == "UNKNOWN":
                label = prereq_labels.get(key, key)
                if key == "full_time" and any("Employment category" in u for u in unknown):
                    continue
                if label not in unknown:
                    unknown.append(label)

    clean_general = _clean_short_sentence(general_rule_quote or "") or None
    clean_exc = _clean_short_sentence(exception_quote or "") or None

    if classification == "CONTRADICTED":
        completeness = "CONTRADICTED"
    elif classification == "SUPPORTED" and not unknown:
        completeness = "VERIFIED"
    elif clean_general and (sat_list or confirmed or not_sat_list):
        completeness = "PARTIALLY_VERIFIED"
    else:
        completeness = "UNRESOLVED"

    return {
        "confirmed_attributes": confirmed,
        "satisfied_conditions": sat_list,
        "not_satisfied_conditions": not_sat_list,
        "unknown_attributes": unknown,
        "general_rule": clean_general,
        "potential_exception": clean_exc,
        "exception_status": exception_status,
        "exception_prerequisites": prereqs,
        "answer_completeness": completeness,
    }


def derive_answer_first_response(
    *,
    question: str,
    classification: str,
    abstention_reason: str | None,
    lead_quote: str | None,
    conflict_count: int = 0,
    exception_quote: str | None = None,
    has_unresolved_exception: bool = False,
    structured_analysis: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Derive a concise employee-facing (decision, short_answer) from verified policy evidence."""
    if classification == "CONTRADICTED" or conflict_count > 0:
        return (
            "CONTRADICTED",
            "Active policies contain genuinely conflicting requirements on this rule; "
            "review the conflicting provisions below.",
        )

    sa = structured_analysis or {}
    clean_lead = _clean_short_sentence(lead_quote or "")
    clean_exc = _clean_short_sentence(exception_quote or "")
    sat_conds: list[str] = list(sa.get("satisfied_conditions") or [])
    not_sat_conds: list[str] = list(sa.get("not_satisfied_conditions") or [])
    unknown_attrs: list[str] = list(sa.get("unknown_attributes") or [])
    exc_status = sa.get("exception_status")

    if (
        classification in {"UNRESOLVED", "INSUFFICIENT_EVIDENCE", "TEMPORALLY_INVALID"}
        or abstention_reason
    ):
        if abstention_reason == "DATE_UNRESOLVED":
            return (
                "UNRESOLVED",
                "No approved policy provision is effective on the requested date.",
            )
        if abstention_reason == "MISSING_EMPLOYMENT_CATEGORY" and clean_lead:
            parts: list[str] = []
            if sat_conds:
                parts.append(" ".join(f"{c}." if not c.endswith(".") else c for c in sat_conds))
            if exc_status == "NOT_APPLICABLE" and not_sat_conds:
                parts.append(
                    " ".join(f"{c}." if not c.endswith(".") else c for c in not_sat_conds)
                )
            parts.append(f"General rule: {clean_lead}")
            if has_unresolved_exception and clean_exc and exc_status != "NOT_APPLICABLE":
                parts.append(f"Potential exception: {clean_exc}")
            if unknown_attrs:
                missing_str = "; ".join(unknown_attrs)
                parts.append(
                    f"Individual applicability requires confirming: {missing_str}."
                )
            elif has_unresolved_exception and clean_exc:
                parts.append(
                    "Individual applicability is unresolved until full-time status and "
                    "exception prerequisites (such as written CTO approval) are confirmed."
                )
            else:
                parts.append(
                    "Please confirm whether you are a full-time employee so the applicable "
                    "rule can be confirmed."
                )
            return ("UNRESOLVED", " ".join(parts))
        if abstention_reason == "MISSING_EMPLOYMENT_CATEGORY":
            return (
                "UNRESOLVED",
                "Please confirm whether you are a full-time employee so the applicable "
                "rule can be confirmed.",
            )
        if clean_lead and has_unresolved_exception and clean_exc:
            return (
                "UNRESOLVED",
                f"General rule: {clean_lead} Potential exception: {clean_exc} "
                "Confirm missing eligibility prerequisites to finalize.",
            )
        return (
            "UNRESOLVED",
            "Available policy evidence is insufficient to confirm a definitive answer.",
        )

    quote = clean_lead
    if not quote:
        return ("UNRESOLVED", "No verified policy provision matched this question.")

    q_low = (question or "").lower()
    r_low = quote.lower()

    # Numeric duration threshold check (e.g. 7-hour flight vs > 10 hours / under 10 hours rule)
    q_hrs = _HOURS_QUERY_RE.search(q_low)
    r_gt_hrs = _GT_HOURS_RULE_RE.search(r_low)
    r_lt_hrs = _LT_HOURS_RULE_RE.search(r_low)
    if q_hrs and r_gt_hrs:
        q_val = float(q_hrs.group(1))
        r_val = float(r_gt_hrs.group(1))
        if q_val <= r_val:
            return (
                "NO",
                f"No. Your {q_hrs.group(1)}-hour duration does not exceed the "
                f"{r_gt_hrs.group(1)}-hour threshold; standard class applies.",
            )
    if q_hrs and r_lt_hrs:
        q_val = float(q_hrs.group(1))
        r_val = float(r_lt_hrs.group(1))
        if q_val < r_val:
            if "economy class" in r_low:
                return (
                    "NO",
                    f"You must book Economy Class for flights under {r_lt_hrs.group(1)} hours.",
                )
            return (
                "NO",
                f"Standard class is required for durations under {r_lt_hrs.group(1)} hours.",
            )

    # Frequency answer when user asks "how many days"
    days_matches = _DAYS_PER_WEEK_RE.findall(quote)
    if days_matches and ("how many days" in q_low or "days per week" in q_low):
        return (f"{days_matches[-1]} DAYS PER WEEK", quote)

    # General modality / permission classification grounded in the verified quote
    if any(k in r_low for k in ("discontinued", "prohibited", "not permitted", "cannot")):
        return ("NO", quote)
    if any(k in r_low for k in ("upon written approval", "requires both", "provided they receive")):
        if any(k in q_low for k in ("can i", "am i", "may i", "is ", "does ")):
            return ("PARTIALLY ALLOWED", quote)
        return ("REQUIRED", quote)
    if any(k in r_low for k in ("must", "mandatory", "required")):
        return ("REQUIRED", quote)
    if any(k in r_low for k in ("may ", "permitted", "allowed", "eligible", "entitled")):
        return ("YES", quote)

    return ("SUPPORTED", quote)
