"""Deterministic document authority comparison under explicit documented policy."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

from app.database.models import Document, EvidenceRecord, ExtractedClaim
from app.repositories.documents import get_document_by_id
from app.repositories.evidence import get_evidence_by_id
from app.schemas.amendments import AuthorityComparisonOutcome, AuthorityComparisonResult
from app.schemas.enums import (
    ABSTENTION_PRECEDENCE,
    DOCUMENT_AUTHORITY_RANK,
    AbstentionReasonCode,
    DocumentType,
    EvidenceCategory,
)
from app.security.injection import detect_injection_patterns


@dataclass(frozen=True)
class AuthorityPolicy:
    """Explicit documented policy controlling how authority rank resolves conflicts."""

    policy_name: str = "default_truthguard_authority_policy"
    rank_map: Mapping[DocumentType, int] = field(
        default_factory=lambda: dict(DOCUMENT_AUTHORITY_RANK)
    )
    allow_higher_rank_override: bool = True
    allow_unknown_resolution: bool = False
    require_provenance: bool = True
    require_temporal_applicability: bool = True


DEFAULT_AUTHORITY_POLICY = AuthorityPolicy()


def order_abstention_reasons(
    reasons: Iterable[AbstentionReasonCode],
) -> tuple[list[AbstentionReasonCode], AbstentionReasonCode | None]:
    """Deduplicate and order triggered abstention codes according to ABSTENTION_PRECEDENCE."""
    unique = set(reasons)
    if not unique:
        return [], None
    precedence_index = {code: idx for idx, code in enumerate(ABSTENTION_PRECEDENCE)}
    ordered = sorted(
        unique, key=lambda code: precedence_index.get(code, len(ABSTENTION_PRECEDENCE))
    )
    return ordered, ordered[0]


def resolve_document_type_and_rank(
    document: Document,
    policy: AuthorityPolicy = DEFAULT_AUTHORITY_POLICY,
) -> tuple[DocumentType, int]:
    """Resolve a document's canonical DocumentType and numeric authority rank under policy."""
    try:
        doc_type = DocumentType(document.document_type)
    except ValueError:
        doc_type = DocumentType.UNKNOWN

    rank = policy.rank_map.get(doc_type, 0)
    if rank <= 0 and doc_type != DocumentType.UNKNOWN and document.authority_rank > 0:
        rank = document.authority_rank

    meta = document.document_metadata or {}
    approval_status = str(meta.get("approval_status") or "").strip().upper()
    if approval_status in {"DRAFT", "UNAPPROVED"} or bool(meta.get("is_draft")):
        # An unapproved draft never outranks approved policy, amendment, or contract authority.
        rank = min(rank, 10)
    return doc_type, max(0, int(rank))


def _evidence_has_injection(evidence: EvidenceRecord, db: Session | None = None) -> bool:
    metadata = evidence.evidence_metadata or {}
    if bool(metadata.get("source_chunk_injection_flagged", False)):
        return True
    chunk = evidence.chunk
    if chunk is None and db is not None and evidence.chunk_id:
        from app.database.models.document import DocumentChunk

        chunk = db.get(DocumentChunk, evidence.chunk_id)
    if chunk is not None and bool(chunk.injection_flagged):
        return True
    return bool(detect_injection_patterns(evidence.evidence_text))


def verify_evidence_provenance(
    db: Session | None,
    *,
    document_id: str,
    evidence_id: str | None = None,
    evidence: EvidenceRecord | None = None,
    version_id: str | None = None,
    document: Document | None = None,
) -> tuple[bool, list[AbstentionReasonCode]]:
    """Validate that a statement or claim has non-empty, non-injected evidence provenance."""
    reasons: list[AbstentionReasonCode] = []

    doc = document
    if doc is None and db is not None:
        doc = get_document_by_id(db, document_id)
    if doc is not None and bool(doc.injection_flagged):
        reasons.append(AbstentionReasonCode.INJECTION_SUSPECTED)

    ev = evidence
    if ev is None and evidence_id is not None and db is not None:
        ev = get_evidence_by_id(db, evidence_id)

    if ev is None:
        reasons.append(AbstentionReasonCode.NO_EVIDENCE)
        ordered, _ = order_abstention_reasons(reasons)
        return False, ordered

    if ev.document_id != document_id:
        reasons.append(AbstentionReasonCode.INVALID_CITATION)
    if version_id is not None and ev.version_id != version_id:
        reasons.append(AbstentionReasonCode.INVALID_CITATION)
    if not ev.evidence_text or not ev.evidence_text.strip():
        reasons.append(AbstentionReasonCode.NO_EVIDENCE)
    if _evidence_has_injection(ev, db=db):
        reasons.append(AbstentionReasonCode.INJECTION_SUSPECTED)

    ordered, _ = order_abstention_reasons(reasons)
    return len(ordered) == 0, ordered


def compare_document_authority(
    left_doc: Document,
    right_doc: Document,
    *,
    policy: AuthorityPolicy = DEFAULT_AUTHORITY_POLICY,
    left_provenance_verified: bool = True,
    right_provenance_verified: bool = True,
    left_temporal_applicable: bool = True,
    right_temporal_applicable: bool = True,
    left_injection_flagged: bool = False,
    right_injection_flagged: bool = False,
    extra_reasons: Iterable[AbstentionReasonCode] = (),
) -> AuthorityComparisonResult:
    """Compare authority of two documents without mutating or inferring AMENDS/SUPERSEDES links.

    Higher authority prevails only when an explicit documented policy enables override,
    both sides have valid provenance, both sides are temporally applicable, neither side
    is injection-flagged, and neither document has UNKNOWN authority.
    """
    left_type, left_rank = resolve_document_type_and_rank(left_doc, policy)
    right_type, right_rank = resolve_document_type_and_rank(right_doc, policy)

    provenance_verified = left_provenance_verified and right_provenance_verified
    temporal_applicable = left_temporal_applicable and right_temporal_applicable

    reasons: list[AbstentionReasonCode] = list(extra_reasons)

    if (
        left_injection_flagged
        or right_injection_flagged
        or left_doc.injection_flagged
        or right_doc.injection_flagged
    ):
        reasons.append(AbstentionReasonCode.INJECTION_SUSPECTED)

    if (
        policy.require_provenance
        and not provenance_verified
        and not any(
            code
            in {
                AbstentionReasonCode.NO_EVIDENCE,
                AbstentionReasonCode.INVALID_CITATION,
                AbstentionReasonCode.INJECTION_SUSPECTED,
            }
            for code in reasons
        )
    ):
        reasons.append(AbstentionReasonCode.NO_EVIDENCE)

    if policy.require_temporal_applicability and not temporal_applicable:
        reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)

    if not policy.allow_unknown_resolution and (
        left_type == DocumentType.UNKNOWN
        or right_type == DocumentType.UNKNOWN
        or left_rank <= 0
        or right_rank <= 0
    ):
        reasons.append(AbstentionReasonCode.AUTHORITY_UNKNOWN)

    if reasons:
        ordered, primary = order_abstention_reasons(reasons)
        return AuthorityComparisonResult(
            left_document_id=left_doc.document_id,
            right_document_id=right_doc.document_id,
            left_document_type=left_type,
            right_document_type=right_type,
            left_rank=left_rank,
            right_rank=right_rank,
            outcome=AuthorityComparisonOutcome.UNRESOLVED,
            winning_document_id=None,
            is_resolved=False,
            provenance_verified=provenance_verified,
            temporal_applicable=temporal_applicable,
            policy_name=policy.policy_name,
            abstention_reasons=ordered,
            primary_abstention_reason=primary,
            rationale=(
                f"Authority comparison between {left_doc.filename} ({left_type.value}, "
                f"rank={left_rank}) and {right_doc.filename} ({right_type.value}, "
                f"rank={right_rank}) remains unresolved: "
                f"{', '.join(code.value for code in ordered)}."
            ),
        )

    if left_rank == right_rank:
        reasons.append(AbstentionReasonCode.MULTI_AUTHORITY_CONFLICT)
        ordered, primary = order_abstention_reasons(reasons)
        return AuthorityComparisonResult(
            left_document_id=left_doc.document_id,
            right_document_id=right_doc.document_id,
            left_document_type=left_type,
            right_document_type=right_type,
            left_rank=left_rank,
            right_rank=right_rank,
            outcome=AuthorityComparisonOutcome.EQUAL_RANK,
            winning_document_id=None,
            is_resolved=False,
            provenance_verified=provenance_verified,
            temporal_applicable=temporal_applicable,
            policy_name=policy.policy_name,
            abstention_reasons=ordered,
            primary_abstention_reason=primary,
            rationale=(
                f"Equal authority rank ({left_rank}) between {left_doc.filename} "
                f"({left_type.value}) and {right_doc.filename} ({right_type.value}); "
                "preserving conflict without rank override."
            ),
        )

    if not policy.allow_higher_rank_override:
        reasons.append(AbstentionReasonCode.CRITICAL_CONFLICT_UNRESOLVED)
        ordered, primary = order_abstention_reasons(reasons)
        return AuthorityComparisonResult(
            left_document_id=left_doc.document_id,
            right_document_id=right_doc.document_id,
            left_document_type=left_type,
            right_document_type=right_type,
            left_rank=left_rank,
            right_rank=right_rank,
            outcome=AuthorityComparisonOutcome.UNRESOLVED,
            winning_document_id=None,
            is_resolved=False,
            provenance_verified=provenance_verified,
            temporal_applicable=temporal_applicable,
            policy_name=policy.policy_name,
            abstention_reasons=ordered,
            primary_abstention_reason=primary,
            rationale=(
                f"Policy {policy.policy_name!r} disables automatic higher-rank override between "
                f"{left_doc.filename} and {right_doc.filename}."
            ),
        )

    if left_rank > right_rank:
        return AuthorityComparisonResult(
            left_document_id=left_doc.document_id,
            right_document_id=right_doc.document_id,
            left_document_type=left_type,
            right_document_type=right_type,
            left_rank=left_rank,
            right_rank=right_rank,
            outcome=AuthorityComparisonOutcome.LEFT_PREVAILS,
            winning_document_id=left_doc.document_id,
            is_resolved=True,
            provenance_verified=provenance_verified,
            temporal_applicable=temporal_applicable,
            policy_name=policy.policy_name,
            abstention_reasons=[],
            primary_abstention_reason=None,
            rationale=(
                f"{left_doc.filename} ({left_type.value}, rank={left_rank}) prevails over "
                f"{right_doc.filename} ({right_type.value}, rank={right_rank}) under explicit "
                f"policy {policy.policy_name!r}; no AMENDS/SUPERSEDES edge is inferred from rank."
            ),
        )

    return AuthorityComparisonResult(
        left_document_id=left_doc.document_id,
        right_document_id=right_doc.document_id,
        left_document_type=left_type,
        right_document_type=right_type,
        left_rank=left_rank,
        right_rank=right_rank,
        outcome=AuthorityComparisonOutcome.RIGHT_PREVAILS,
        winning_document_id=right_doc.document_id,
        is_resolved=True,
        provenance_verified=provenance_verified,
        temporal_applicable=temporal_applicable,
        policy_name=policy.policy_name,
        abstention_reasons=[],
        primary_abstention_reason=None,
        rationale=(
            f"{right_doc.filename} ({right_type.value}, rank={right_rank}) prevails over "
            f"{left_doc.filename} ({left_type.value}, rank={left_rank}) under explicit "
            f"policy {policy.policy_name!r}; no AMENDS/SUPERSEDES edge is inferred from rank."
        ),
    )


def _explicit_document_effective_date(db: Session, document: Document) -> date | None:
    """Resolve an explicit document effective date without using generic DEADLINE claims."""
    if document.effective_date is not None:
        return document.effective_date

    # Fall back only to DocumentVersion.effective_date or validated EFFECTIVE_DATE evidence.
    for version in sorted(
        document.versions or [],
        key=lambda ver: (ver.effective_date is None, ver.created_at, ver.version_id),
    ):
        if version.effective_date is not None:
            return version.effective_date

    from app.repositories.evidence import get_evidence_by_document
    from app.services.normalization import normalize_date_expression

    evidences = get_evidence_by_document(
        db,
        document.document_id,
        limit=100,
        category=EvidenceCategory.EFFECTIVE_DATE.value,
        include_temporary=bool(document.temporary_session_id),
    )
    valid_dates: set[date] = set()
    for ev in evidences:
        ok, _ = verify_evidence_provenance(
            db,
            document_id=document.document_id,
            evidence=ev,
            document=document,
        )
        if not ok:
            continue
        parsed = normalize_date_expression(ev.evidence_text)
        if parsed is not None and not parsed.ambiguous and parsed.normalized_date is not None:
            valid_dates.add(parsed.normalized_date)

    if len(valid_dates) == 1:
        return next(iter(valid_dates))
    return None


def _is_claim_temporally_applicable(
    db: Session,
    claim: ExtractedClaim,
    document: Document,
    as_of_date: date | None,
) -> tuple[bool, list[AbstentionReasonCode]]:
    """Determine temporal applicability for authority comparison on an optional as_of_date."""
    if as_of_date is None:
        return True, []

    meta = claim.claim_metadata or {}
    # Never inspect claim.normalized_date when claim_type is DEADLINE;
    # use explicit effective metadata or document effective date instead.
    raw_from = meta.get("effective_from")
    raw_to = meta.get("effective_to") or meta.get("expiry_date")

    effective_from: date | None = None
    if isinstance(raw_from, str) and raw_from.strip():
        try:
            effective_from = date.fromisoformat(raw_from.strip())
        except ValueError:
            return False, [AbstentionReasonCode.DATE_UNRESOLVED]
    else:
        effective_from = _explicit_document_effective_date(db, document)

    if effective_from is None:
        return False, [AbstentionReasonCode.DATE_UNRESOLVED]
    if as_of_date < effective_from:
        return False, [AbstentionReasonCode.DATE_UNRESOLVED]

    if isinstance(raw_to, str) and raw_to.strip():
        try:
            effective_to = date.fromisoformat(raw_to.strip())
        except ValueError:
            return False, [AbstentionReasonCode.DATE_UNRESOLVED]
        if as_of_date > effective_to:
            return False, [AbstentionReasonCode.DATE_UNRESOLVED]

    return True, []


def resolve_claim_authority(
    db: Session,
    left_claim: ExtractedClaim,
    right_claim: ExtractedClaim,
    *,
    as_of_date: date | None = None,
    policy: AuthorityPolicy = DEFAULT_AUTHORITY_POLICY,
) -> AuthorityComparisonResult:
    """Compare authority for two claims after verifying provenance and temporal applicability."""
    left_doc = get_document_by_id(db, left_claim.document_id)
    right_doc = get_document_by_id(db, right_claim.document_id)
    if left_doc is None or right_doc is None:
        raise ValueError("Both claims must reference existing documents")

    left_ev = get_evidence_by_id(db, left_claim.evidence_id)
    right_ev = get_evidence_by_id(db, right_claim.evidence_id)

    left_prov_ok, left_prov_reasons = verify_evidence_provenance(
        db,
        document_id=left_doc.document_id,
        evidence_id=left_claim.evidence_id,
        evidence=left_ev,
        version_id=left_claim.document_version_id,
        document=left_doc,
    )
    right_prov_ok, right_prov_reasons = verify_evidence_provenance(
        db,
        document_id=right_doc.document_id,
        evidence_id=right_claim.evidence_id,
        evidence=right_ev,
        version_id=right_claim.document_version_id,
        document=right_doc,
    )

    left_temp_ok, left_temp_reasons = _is_claim_temporally_applicable(
        db, left_claim, left_doc, as_of_date
    )
    right_temp_ok, right_temp_reasons = _is_claim_temporally_applicable(
        db, right_claim, right_doc, as_of_date
    )

    extra_reasons = [
        *left_prov_reasons,
        *right_prov_reasons,
        *left_temp_reasons,
        *right_temp_reasons,
    ]

    return compare_document_authority(
        left_doc,
        right_doc,
        policy=policy,
        left_provenance_verified=left_prov_ok,
        right_provenance_verified=right_prov_ok,
        left_temporal_applicable=left_temp_ok,
        right_temporal_applicable=right_temp_ok,
        left_injection_flagged=AbstentionReasonCode.INJECTION_SUSPECTED in left_prov_reasons,
        right_injection_flagged=AbstentionReasonCode.INJECTION_SUSPECTED in right_prov_reasons,
        extra_reasons=extra_reasons,
    )
