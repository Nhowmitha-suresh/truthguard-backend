"""Deterministic Abstention Precedence Gate and historical verification persistence."""

from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.database.models import (
    AmendmentRecord,
    Document,
    DocumentChunk,
    EvidenceRecord,
    ExtractedClaim,
    VerificationClaimLink,
    VerificationDocumentLink,
    VerificationEvidenceLink,
    VerificationRecord,
)
from app.exceptions import NotFoundError
from app.repositories.claims import get_claim_by_id
from app.repositories.documents import get_document_by_id
from app.repositories.evidence import get_evidence_by_id
from app.repositories.verification import (
    count_verifications,
    create_verification_record,
    get_verification_by_id,
    list_verifications,
    to_verification_record_response,
)
from app.schemas.amendments import AuthorityComparisonOutcome, TemporalResolutionRequest
from app.schemas.enums import (
    ABSTENTION_PRECEDENCE,
    AbstentionReasonCode,
    AmendmentFlag,
    ComparisonType,
    DocumentType,
    ExecutionMode,
    ProcessingStatus,
    QualityLevel,
    VerificationDecision,
)
from app.schemas.verification import (
    AbstentionGateInput,
    AbstentionGateResult,
    VerificationClaimRef,
    VerificationDocumentRef,
    VerificationEvaluateRequest,
    VerificationEvidenceRef,
    VerificationHistoryListResponse,
    VerificationRecordResponse,
)
from app.services.authority import (
    compare_document_authority,
    order_abstention_reasons,
    resolve_claim_authority,
    resolve_document_type_and_rank,
    verify_evidence_provenance,
)

# Total deterministic mapping covering every one of the 14 existing AbstentionReasonCode values.
ABSTENTION_DECISION_MAP: dict[AbstentionReasonCode, tuple[VerificationDecision, bool]] = {
    AbstentionReasonCode.NO_EVIDENCE: (VerificationDecision.ABSTAINED, False),
    AbstentionReasonCode.INVALID_CITATION: (VerificationDecision.ABSTAINED, False),
    AbstentionReasonCode.UNCOVERED_MATERIAL_CLAIM: (VerificationDecision.ABSTAINED, False),
    AbstentionReasonCode.INJECTION_SUSPECTED: (VerificationDecision.HUMAN_REVIEW_REQUIRED, True),
    AbstentionReasonCode.MAX_ITERATIONS_REACHED: (VerificationDecision.HUMAN_REVIEW_REQUIRED, True),
    AbstentionReasonCode.CRITICAL_CONFLICT_UNRESOLVED: (
        VerificationDecision.HUMAN_REVIEW_REQUIRED,
        True,
    ),
    AbstentionReasonCode.MULTI_AUTHORITY_CONFLICT: (
        VerificationDecision.HUMAN_REVIEW_REQUIRED,
        True,
    ),
    AbstentionReasonCode.AUTHORITY_UNKNOWN: (VerificationDecision.HUMAN_REVIEW_REQUIRED, True),
    AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS: (
        VerificationDecision.HUMAN_REVIEW_REQUIRED,
        True,
    ),
    AbstentionReasonCode.DATE_UNRESOLVED: (VerificationDecision.UNRESOLVED, True),
    AbstentionReasonCode.LINEAGE_UNKNOWN: (VerificationDecision.UNRESOLVED, True),
    AbstentionReasonCode.INCOMPLETE_REFERENCE: (VerificationDecision.ABSTAINED, False),
    AbstentionReasonCode.UNSUPPORTED_INFERENCE: (VerificationDecision.ABSTAINED, False),
    AbstentionReasonCode.LOW_EXTRACTION_QUALITY: (VerificationDecision.ABSTAINED, True),
}

_AMENDMENT_FLAG_MAP: dict[AmendmentFlag, AbstentionReasonCode] = {
    AmendmentFlag.TARGET_UNRESOLVED: AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS,
    AmendmentFlag.SCOPE_VAGUE: AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS,
    AmendmentFlag.DATE_MISSING: AbstentionReasonCode.DATE_UNRESOLVED,
    AmendmentFlag.AUTHORITY_UNLINKED: AbstentionReasonCode.AUTHORITY_UNKNOWN,
    AmendmentFlag.CONFLICTING_SAME_DATE: AbstentionReasonCode.CRITICAL_CONFLICT_UNRESOLVED,
}


def _collect_amendment_flags(
    flags: list[AmendmentFlag], reasons: list[AbstentionReasonCode]
) -> None:
    for flag in flags:
        mapped = _AMENDMENT_FLAG_MAP.get(flag)
        if mapped is not None:
            reasons.append(mapped)


def _evaluate_citations(
    db: Session,
    gate_input: AbstentionGateInput,
    requested_doc_ids: set[str],
    reasons: list[AbstentionReasonCode],
) -> tuple[bool, int]:
    """Validate CitationCheck objects against bundle scope and DB chunks."""
    all_valid = True
    valid_count = 0
    for cit in gate_input.citations:
        bundle_match = not requested_doc_ids or cit.document_id in requested_doc_ids
        chunk_match = True
        if cit.chunk_exists and cit.document_exists:
            chunk = db.get(DocumentChunk, cit.chunk_id)
            if chunk is not None and chunk.document_id != cit.document_id:
                chunk_match = False

        if (
            bundle_match
            and chunk_match
            and cit.is_valid
            and cit.document_exists
            and cit.chunk_exists
            and cit.page_exists
        ):
            if (
                cit.is_verbatim_substring
                and cit.matches_entity_attribute
                and cit.supports_stated_value
                and cit.temporally_valid
            ):
                valid_count += 1
                continue

        all_valid = False
        if not bundle_match or not chunk_match or not cit.document_exists or not cit.chunk_exists:
            reasons.append(AbstentionReasonCode.INVALID_CITATION)
        if (
            not cit.page_exists
            or not cit.is_verbatim_substring
            or not cit.matches_entity_attribute
            or not cit.supports_stated_value
            or not cit.is_valid
        ):
            reasons.append(AbstentionReasonCode.INVALID_CITATION)
        if not cit.temporally_valid:
            reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
        if "incomplete_reference" in {r.strip().lower() for r in cit.failure_reasons}:
            reasons.append(AbstentionReasonCode.INCOMPLETE_REFERENCE)
    return all_valid, valid_count


def _is_same_topic_subgroup_contextual_diff(
    comp: Any,
    loaded_claims: dict[str, ExtractedClaim],
) -> bool:
    """Allow clean same-topic subgroup divergence across distinct actor scopes."""
    from app.services.claim_comparison import _extract_actors, _extract_topic

    if comp.comparison_type != ComparisonType.CONTEXTUAL_DIFFERENCE:
        return False
    elig = comp.eligibility
    if not (
        elig.provenance_valid
        and elig.injection_free
        and elig.predicates_compatible
        and elig.units_compatible
        and elig.validity_overlapping
        and not elig.subjects_compatible
    ):
        return False
    claim_a = loaded_claims.get(comp.claim_a_id)
    claim_b = loaded_claims.get(comp.claim_b_id)
    if claim_a is None or claim_b is None:
        return False
    topic_a = _extract_topic(claim_a)
    topic_b = _extract_topic(claim_b)
    if not topic_a or topic_a != topic_b:
        return False
    actors_a = _extract_actors(claim_a)
    actors_b = _extract_actors(claim_b)
    return bool(actors_a and actors_b and actors_a != actors_b)


def evaluate_abstention_gate(
    db: Session,
    gate_input: AbstentionGateInput,
) -> AbstentionGateResult:
    """Evaluate provenance, injection, comparison, authority, and temporal gates deterministically.

    Never allows VERIFIED if any abstention reason is triggered, any injection flag is present,
    or required authority/temporal/provenance gates fail or are missing.
    """
    reasons: list[AbstentionReasonCode] = []

    doc_refs_map: dict[tuple[str, str], VerificationDocumentRef] = {}
    claim_refs_map: dict[tuple[str, str], VerificationClaimRef] = {}
    ev_refs_map: dict[tuple[str, str], VerificationEvidenceRef] = {}

    loaded_docs: dict[str, Document] = {}
    loaded_claims: dict[str, ExtractedClaim] = {}
    loaded_evidence: dict[str, EvidenceRecord] = {}

    def _register_doc(doc_id: str, role: str = "evaluated", version_id: str | None = None) -> None:
        doc = loaded_docs.get(doc_id)
        if doc is None:
            doc = get_document_by_id(db, doc_id)
            if doc is not None:
                loaded_docs[doc_id] = doc
        if doc is None:
            reasons.append(AbstentionReasonCode.NO_EVIDENCE)
            return
        if bool(doc.injection_flagged):
            reasons.append(AbstentionReasonCode.INJECTION_SUSPECTED)
        existing_ref = doc_refs_map.get((doc_id, role))
        if existing_ref is None or (existing_ref.version_id is None and version_id is not None):
            doc_refs_map[(doc_id, role)] = VerificationDocumentRef(
                document_id=UUID(doc_id),
                version_id=UUID(version_id) if version_id else None,
                role=role,
            )

    requested_doc_ids: set[str] = {str(raw_doc_id) for raw_doc_id in gate_input.document_ids}
    for raw_doc_id in gate_input.document_ids:
        _register_doc(str(raw_doc_id), "evaluated")

    evaluated_claim_doc_ids: set[str] = set()
    invalid_bundle_claim_ids: set[str] = set()

    for raw_claim_id in gate_input.claim_ids:
        cid = str(raw_claim_id)
        claim = get_claim_by_id(db, cid)
        if claim is None:
            reasons.append(AbstentionReasonCode.NO_EVIDENCE)
            continue
        loaded_claims[cid] = claim
        evaluated_claim_doc_ids.add(claim.document_id)
        if requested_doc_ids and claim.document_id not in requested_doc_ids:
            invalid_bundle_claim_ids.add(cid)
            reasons.append(AbstentionReasonCode.INVALID_CITATION)
        _register_doc(claim.document_id, "evaluated", claim.document_version_id)
        claim_refs_map.setdefault(
            (cid, "evaluated"),
            VerificationClaimRef(
                claim_id=UUID(cid),
                evidence_id=UUID(claim.evidence_id) if claim.evidence_id else None,
                role="evaluated",
            ),
        )
        if (
            gate_input.minimum_confidence is not None
            and claim.confidence < gate_input.minimum_confidence
        ):
            reasons.append(AbstentionReasonCode.LOW_EXTRACTION_QUALITY)

    # Also register documents/claims referenced in Phase 4B comparisons and validate consistency.
    compared_doc_ids: set[str] = set()
    invalid_compared_ev_ids: set[str] = set()
    for comp in gate_input.comparisons:
        compared_doc_ids.update((comp.document_a_id, comp.document_b_id))
        if (
            requested_doc_ids
            and comp.document_a_id not in requested_doc_ids
            and comp.document_b_id not in requested_doc_ids
        ):
            reasons.append(AbstentionReasonCode.INVALID_CITATION)
            if comp.evidence_a_id:
                invalid_compared_ev_ids.add(comp.evidence_a_id)
            if comp.evidence_b_id:
                invalid_compared_ev_ids.add(comp.evidence_b_id)

        for cid, doc_id, ver_id, ev_id in (
            (comp.claim_a_id, comp.document_a_id, comp.version_a_id, comp.evidence_a_id),
            (comp.claim_b_id, comp.document_b_id, comp.version_b_id, comp.evidence_b_id),
        ):
            _register_doc(doc_id, "compared", ver_id)
            claim = loaded_claims.get(cid) or get_claim_by_id(db, cid)
            if claim is not None:
                loaded_claims[cid] = claim
                if (
                    claim.document_id != doc_id
                    or claim.document_version_id != ver_id
                    or (ev_id is not None and claim.evidence_id != ev_id)
                ):
                    reasons.append(AbstentionReasonCode.INVALID_CITATION)
                    if ev_id is not None:
                        invalid_compared_ev_ids.add(ev_id)
                claim_refs_map.setdefault(
                    (cid, "compared"),
                    VerificationClaimRef(
                        claim_id=UUID(cid),
                        evidence_id=UUID(claim.evidence_id) if claim.evidence_id else None,
                        role="compared",
                    ),
                )
            elif ev_id is None:
                reasons.append(AbstentionReasonCode.NO_EVIDENCE)

    # Phase 4C amendment extraction inspection & validated DB AmendmentRecord linking
    amendment_by_ev_id: dict[str, str] = {}
    candidate_ev_ids: list[tuple[str, str]] = [
        (str(eid), "supporting") for eid in gate_input.evidence_ids
    ]
    for claim in loaded_claims.values():
        if claim.evidence_id:
            candidate_ev_ids.append((claim.evidence_id, "claim_evidence"))
    for comp in gate_input.comparisons:
        if comp.evidence_a_id:
            candidate_ev_ids.append((comp.evidence_a_id, "compared"))
        if comp.evidence_b_id:
            candidate_ev_ids.append((comp.evidence_b_id, "compared"))

    injection_flagged_any = any(bool(doc.injection_flagged) for doc in loaded_docs.values())

    for am_ext in gate_input.amendment_extractions:
        _register_doc(am_ext.document_id, "amendment_source")
        if am_ext.injection_rejected_count > 0:
            injection_flagged_any = True
            reasons.append(AbstentionReasonCode.INJECTION_SUSPECTED)
        reasons.extend(am_ext.abstention_reasons)
        _collect_amendment_flags(am_ext.flags, reasons)
        for am_schema in am_ext.amendments:
            am_rec = db.get(AmendmentRecord, am_schema.amendment_id)
            if (
                am_rec is not None
                and am_rec.amendment_document_id == am_ext.document_id
                and am_rec.evidence_id
            ):
                amendment_by_ev_id.setdefault(am_rec.evidence_id, am_rec.amendment_id)
                candidate_ev_ids.append((am_rec.evidence_id, "amendment_evidence"))

    clean_evidence_ids: set[str] = set()
    allowed_supporting_docs = requested_doc_ids or (evaluated_claim_doc_ids | compared_doc_ids)

    for ev_id, role in candidate_ev_ids:
        ev = loaded_evidence.get(ev_id) or get_evidence_by_id(db, ev_id)
        if ev is None:
            reasons.append(AbstentionReasonCode.NO_EVIDENCE)
            continue
        loaded_evidence[ev_id] = ev
        _register_doc(ev.document_id, "evidence_source", ev.version_id)
        doc = loaded_docs.get(ev.document_id)
        prov_ok, prov_reasons = verify_evidence_provenance(
            db,
            document_id=ev.document_id,
            evidence_id=ev.evidence_id,
            evidence=ev,
            version_id=ev.version_id,
            document=doc,
        )

        # Validate bundle consistency against requested document/version/claim scope
        bundle_consistent = True
        if role == "supporting" and allowed_supporting_docs:
            if ev.document_id not in allowed_supporting_docs:
                bundle_consistent = False
                reasons.append(AbstentionReasonCode.INVALID_CITATION)
        elif role == "claim_evidence":
            if requested_doc_ids and ev.document_id not in requested_doc_ids:
                # Allow cross-doc claim evidence only if part of an explicit comparison
                if ev.document_id not in compared_doc_ids:
                    bundle_consistent = False
                    reasons.append(AbstentionReasonCode.INVALID_CITATION)
        elif role == "compared" and ev_id in invalid_compared_ev_ids:
            bundle_consistent = False

        ev_injected = AbstentionReasonCode.INJECTION_SUSPECTED in prov_reasons
        if ev_injected:
            injection_flagged_any = True
        reasons.extend(prov_reasons)

        effective_prov_valid = prov_ok and bundle_consistent
        if effective_prov_valid:
            clean_evidence_ids.add(ev_id)

        if (
            gate_input.minimum_confidence is not None
            and ev.confidence_score is not None
            and ev.confidence_score < gate_input.minimum_confidence
        ):
            reasons.append(AbstentionReasonCode.LOW_EXTRACTION_QUALITY)

        effective_role = "rejected_injection" if ev_injected else role
        linked_amendment_id = (
            UUID(amendment_by_ev_id[ev_id]) if ev_id in amendment_by_ev_id else None
        )
        existing_ev_ref = ev_refs_map.get((ev_id, effective_role))
        if existing_ev_ref is None:
            ev_refs_map[(ev_id, effective_role)] = VerificationEvidenceRef(
                evidence_id=UUID(ev_id),
                document_id=UUID(ev.document_id),
                amendment_id=linked_amendment_id,
                provenance_valid=effective_prov_valid,
                injection_flagged=ev_injected,
                role=effective_role,
            )
        else:
            ev_refs_map[(ev_id, effective_role)] = VerificationEvidenceRef(
                evidence_id=existing_ev_ref.evidence_id,
                document_id=existing_ev_ref.document_id,
                amendment_id=existing_ev_ref.amendment_id or linked_amendment_id,
                provenance_valid=existing_ev_ref.provenance_valid and effective_prov_valid,
                injection_flagged=existing_ev_ref.injection_flagged or ev_injected,
                role=existing_ev_ref.role,
            )

    # Check CitationChecks and require at least one verified non-injected EvidenceRecord in DB.
    citations_valid, _valid_citation_count = _evaluate_citations(
        db, gate_input, requested_doc_ids, reasons
    )
    if not clean_evidence_ids:
        reasons.append(AbstentionReasonCode.NO_EVIDENCE)
    provenance_verified = (
        citations_valid and len(clean_evidence_ids) > 0 and len(invalid_bundle_claim_ids) == 0
    )

    # Explicit deterministic quality / completeness / inference / iteration triggers
    if gate_input.uncovered_material_claim:
        reasons.append(AbstentionReasonCode.UNCOVERED_MATERIAL_CLAIM)
        if (
            not gate_input.claim_ids
            and not gate_input.amendment_extractions
            and not gate_input.temporal_results
            and not any(tv.abstention_reasons for tv in gate_input.temporal_validities)
        ):
            reasons.append(AbstentionReasonCode.NO_EVIDENCE)
    if gate_input.incomplete_reference:
        reasons.append(AbstentionReasonCode.INCOMPLETE_REFERENCE)
    if gate_input.unsupported_inference:
        reasons.append(AbstentionReasonCode.UNSUPPORTED_INFERENCE)
    if gate_input.critical_conflict_unresolved:
        reasons.append(AbstentionReasonCode.CRITICAL_CONFLICT_UNRESOLVED)
    if gate_input.low_extraction_quality:
        reasons.append(AbstentionReasonCode.LOW_EXTRACTION_QUALITY)
    if gate_input.max_iterations_reached or gate_input.iterations > gate_input.max_iterations:
        reasons.append(AbstentionReasonCode.MAX_ITERATIONS_REACHED)

    if gate_input.evidence_quality is not None:
        eq = gate_input.evidence_quality
        if eq.extraction_quality.level == QualityLevel.LOW:
            reasons.append(AbstentionReasonCode.LOW_EXTRACTION_QUALITY)
        if eq.citation_validity.level == QualityLevel.LOW:
            reasons.append(AbstentionReasonCode.INVALID_CITATION)
        if eq.temporal_validity.level == QualityLevel.LOW:
            reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
        if eq.source_authority.level == QualityLevel.LOW:
            reasons.append(AbstentionReasonCode.AUTHORITY_UNKNOWN)

    # Phase 4C Authority gate (fail-closed when required, unresolved, or UNKNOWN doc present)
    authority_resolved = True
    if gate_input.authority_results:
        for auth in gate_input.authority_results:
            _register_doc(auth.left_document_id, "authority_left")
            _register_doc(auth.right_document_id, "authority_right")
            if AbstentionReasonCode.INJECTION_SUSPECTED in auth.abstention_reasons:
                injection_flagged_any = True
            if not auth.is_resolved:
                authority_resolved = False
                if auth.abstention_reasons:
                    reasons.extend(auth.abstention_reasons)
                elif auth.outcome == AuthorityComparisonOutcome.EQUAL_RANK:
                    reasons.append(AbstentionReasonCode.MULTI_AUTHORITY_CONFLICT)
                else:
                    reasons.append(AbstentionReasonCode.AUTHORITY_UNKNOWN)
    elif gate_input.require_authority_gate:
        authority_resolved = False
        reasons.append(AbstentionReasonCode.AUTHORITY_UNKNOWN)

    # Always check every loaded document for UNKNOWN or invalid/non-positive authority rank.
    for doc in loaded_docs.values():
        doc_type, doc_rank = resolve_document_type_and_rank(doc)
        if doc_type == DocumentType.UNKNOWN or doc_rank <= 0:
            authority_resolved = False
            reasons.append(AbstentionReasonCode.AUTHORITY_UNKNOWN)

    # Phase 4C Temporal gate (fail-closed when required and missing or unresolved)
    temporal_resolved = True
    if gate_input.temporal_results or gate_input.temporal_validities:
        for t_res in gate_input.temporal_results:
            if not t_res.resolved:
                temporal_resolved = False
                _collect_amendment_flags(t_res.flags, reasons)
                if any(step.operation == "EXPIRE" for step in t_res.lineage):
                    reasons.append(AbstentionReasonCode.LINEAGE_UNKNOWN)
                    reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
                elif not t_res.flags:
                    reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
        for t_val in gate_input.temporal_validities:
            _register_doc(t_val.document_id, "evaluated")
            if AbstentionReasonCode.INJECTION_SUSPECTED in t_val.abstention_reasons:
                injection_flagged_any = True
            if not t_val.provenance_verified or not t_val.is_active:
                temporal_resolved = False
                if t_val.abstention_reasons:
                    reasons.extend(t_val.abstention_reasons)
                elif t_val.is_superseded:
                    reasons.append(AbstentionReasonCode.LINEAGE_UNKNOWN)
                else:
                    reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
    elif gate_input.require_temporal_gate:
        temporal_resolved = False
        reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)

    # Phase 4B Comparison integration (never convert unresolved comparisons to VERIFIED)
    contradictions_seen = False
    has_agreeing_comparison = any(
        comp.comparison_type in {ComparisonType.EXACT_AGREEMENT, ComparisonType.SEMANTIC_AGREEMENT}
        and comp.eligibility.subjects_compatible
        and comp.eligibility.predicates_compatible
        and comp.eligibility.units_compatible
        and comp.eligibility.validity_overlapping
        for comp in gate_input.comparisons
    )
    has_conflict_or_ambiguity = any(
        comp.comparison_type
        in {
            ComparisonType.DIRECT_CONTRADICTION,
            ComparisonType.PARTIAL_CONTRADICTION,
            ComparisonType.UNRESOLVED_AMBIGUITY,
            ComparisonType.MISSING_INFORMATION,
        }
        for comp in gate_input.comparisons
    )
    for comp in gate_input.comparisons:
        if not comp.eligibility.provenance_valid:
            reasons.append(AbstentionReasonCode.NO_EVIDENCE)
        if not comp.eligibility.injection_free:
            injection_flagged_any = True
            reasons.append(AbstentionReasonCode.INJECTION_SUSPECTED)

        if comp.comparison_type in {
            ComparisonType.EXACT_AGREEMENT,
            ComparisonType.SEMANTIC_AGREEMENT,
        }:
            if (
                not comp.eligibility.subjects_compatible
                or not comp.eligibility.predicates_compatible
                or not comp.eligibility.units_compatible
            ):
                reasons.append(AbstentionReasonCode.UNSUPPORTED_INFERENCE)
            if not comp.eligibility.validity_overlapping:
                reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
        elif comp.comparison_type == ComparisonType.MISSING_INFORMATION:
            if comp.eligibility.provenance_valid:
                reasons.append(AbstentionReasonCode.UNSUPPORTED_INFERENCE)
        elif comp.comparison_type == ComparisonType.UNRESOLVED_AMBIGUITY:
            if not comp.eligibility.validity_overlapping:
                reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
            elif comp.eligibility.injection_free:
                reasons.append(AbstentionReasonCode.UNSUPPORTED_INFERENCE)
        elif comp.comparison_type == ComparisonType.CONTEXTUAL_DIFFERENCE:
            if not comp.eligibility.validity_overlapping:
                reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
            elif not (
                (
                    has_agreeing_comparison
                    or _is_same_topic_subgroup_contextual_diff(comp, loaded_claims)
                )
                and not has_conflict_or_ambiguity
            ):
                reasons.append(AbstentionReasonCode.UNSUPPORTED_INFERENCE)
        elif comp.comparison_type in {
            ComparisonType.DIRECT_CONTRADICTION,
            ComparisonType.PARTIAL_CONTRADICTION,
        }:
            contradictions_seen = True
            if not comp.eligibility.validity_overlapping:
                reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)

    contradiction_confirmed = False
    if contradictions_seen or gate_input.confirmed_contradiction:
        # Clean confirmed contradiction only when authoritative resolution holds
        # and no uncertainty/abstention triggers occurred.
        has_authoritative_resolution = gate_input.confirmed_contradiction or (
            authority_resolved and len(gate_input.authority_results) > 0
        )
        if (
            has_authoritative_resolution
            and temporal_resolved
            and provenance_verified
            and not reasons
        ):
            contradiction_confirmed = True
        else:
            reasons.append(AbstentionReasonCode.CRITICAL_CONFLICT_UNRESOLVED)

    ordered_reasons, primary_reason = order_abstention_reasons(reasons)

    if ordered_reasons:
        decision, base_review = ABSTENTION_DECISION_MAP[ordered_reasons[0]]
        review_required = base_review or any(
            ABSTENTION_DECISION_MAP[code][1] for code in ordered_reasons
        )
        resolved_val = None
        resolved_unit = None
        explanation = (
            f"Gate blocked VERIFIED outcome ({decision.value}) with primary reason "
            f"{ordered_reasons[0].value}; all triggered codes: "
            f"{', '.join(code.value for code in ordered_reasons)}."
        )
    elif contradiction_confirmed:
        decision = VerificationDecision.CONTRADICTED
        review_required = False
        resolved_val = (
            str(gate_input.resolved_value) if gate_input.resolved_value is not None else None
        )
        resolved_unit = gate_input.resolved_unit
        explanation = "Clean confirmed contradiction verified against authoritative provenance."
    else:
        decision = VerificationDecision.VERIFIED
        review_required = False
        resolved_val = (
            str(gate_input.resolved_value) if gate_input.resolved_value is not None else None
        )
        resolved_unit = gate_input.resolved_unit
        explanation = "All provenance, injection, comparison, temporal, and authority gates passed."

    gate_summary = {
        "provenance_verified": provenance_verified,
        "temporal_resolved": temporal_resolved,
        "authority_resolved": authority_resolved,
        "contradiction_confirmed": contradiction_confirmed,
        "clean_evidence_count": len(clean_evidence_ids),
        "comparison_types": [c.comparison_type.value for c in gate_input.comparisons],
        "precedence_policy": [c.value for c in ABSTENTION_PRECEDENCE],
    }

    return AbstentionGateResult(
        decision=decision,
        primary_abstention_reason=primary_reason,
        reason_codes=ordered_reasons,
        review_required=review_required,
        injection_flagged=injection_flagged_any,
        provenance_verified=provenance_verified,
        temporal_resolved=temporal_resolved,
        authority_resolved=authority_resolved,
        contradiction_confirmed=contradiction_confirmed,
        resolved_value=resolved_val,
        resolved_unit=resolved_unit,
        explanation=explanation,
        gate_summary=gate_summary,
        document_links=sorted(
            doc_refs_map.values(),
            key=lambda ref: (ref.role, str(ref.document_id)),
        ),
        claim_links=sorted(
            claim_refs_map.values(),
            key=lambda ref: (ref.role, str(ref.claim_id)),
        ),
        evidence_links=sorted(
            ev_refs_map.values(),
            key=lambda ref: (ref.role, str(ref.evidence_id)),
        ),
    )


def evaluate_and_persist_verification(
    db: Session,
    gate_input: AbstentionGateInput,
    *,
    extra_gate_summary: dict[str, Any] | None = None,
) -> VerificationRecordResponse:
    """Evaluate the deterministic abstention gate and persist an immutable historical run."""
    gate_result = evaluate_abstention_gate(db, gate_input)
    summary_payload = dict(gate_result.gate_summary or {})
    if extra_gate_summary:
        summary_payload.update(extra_gate_summary)

    now = datetime.now(UTC)
    verification_id = str(uuid4())
    record = VerificationRecord(
        verification_id=verification_id,
        query=gate_input.query,
        as_of_date=gate_input.as_of_date,
        execution_mode=gate_input.execution_mode.value,
        status=ProcessingStatus.COMPLETED.value,
        decision=gate_result.decision.value,
        primary_abstention_reason=(
            gate_result.primary_abstention_reason.value
            if gate_result.primary_abstention_reason is not None
            else None
        ),
        reason_codes=[code.value for code in gate_result.reason_codes],
        review_required=gate_result.review_required,
        injection_flagged=gate_result.injection_flagged,
        resolved_value=(
            str(gate_result.resolved_value) if gate_result.resolved_value is not None else None
        ),
        resolved_unit=gate_result.resolved_unit,
        explanation=gate_result.explanation,
        gate_summary=summary_payload,
        iterations=gate_input.iterations,
        created_at=now,
        completed_at=now,
    )

    doc_links = [
        VerificationDocumentLink(
            link_id=str(uuid4()),
            verification_id=verification_id,
            document_id=str(ref.document_id),
            version_id=str(ref.version_id) if ref.version_id else None,
            role=ref.role,
        )
        for ref in gate_result.document_links
    ]
    claim_links = [
        VerificationClaimLink(
            link_id=str(uuid4()),
            verification_id=verification_id,
            claim_id=str(ref.claim_id),
            evidence_id=str(ref.evidence_id) if ref.evidence_id else None,
            role=ref.role,
        )
        for ref in gate_result.claim_links
    ]
    evidence_links = [
        VerificationEvidenceLink(
            link_id=str(uuid4()),
            verification_id=verification_id,
            evidence_id=str(ref.evidence_id),
            document_id=str(ref.document_id),
            amendment_id=str(ref.amendment_id) if ref.amendment_id else None,
            provenance_valid=ref.provenance_valid,
            injection_flagged=ref.injection_flagged,
            role=ref.role,
        )
        for ref in gate_result.evidence_links
    ]

    persisted = create_verification_record(
        db,
        record,
        document_links=doc_links,
        claim_links=claim_links,
        evidence_links=evidence_links,
    )
    if persisted.review_required:
        from sqlalchemy import inspect

        if inspect(db.connection()).has_table("human_review_cases"):
            from app.services.human_review import ensure_review_case_for_verification

            ensure_review_case_for_verification(db, persisted.verification_id)
    return to_verification_record_response(persisted)


def get_verification_detail(db: Session, verification_id: str) -> VerificationRecordResponse:
    """Retrieve a single persisted historical verification run."""
    record = get_verification_by_id(db, verification_id)
    if record is None:
        raise NotFoundError(
            "Verification record not found.",
            details={"verification_id": verification_id},
        )
    return to_verification_record_response(record)


def list_verification_history(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 50,
    document_id: str | None = None,
    claim_id: str | None = None,
    decision: VerificationDecision | None = None,
) -> VerificationHistoryListResponse:
    """List persisted historical verification runs without mutating prior records."""
    dec_val = decision.value if decision is not None else None
    rows = list_verifications(
        db,
        offset=offset,
        limit=limit,
        document_id=document_id,
        claim_id=claim_id,
        decision=dec_val,
    )
    total = count_verifications(
        db,
        document_id=document_id,
        claim_id=claim_id,
        decision=dec_val,
    )
    return VerificationHistoryListResponse(
        items=[to_verification_record_response(row) for row in rows],
        total=total,
        offset=offset,
        limit=limit,
    )


_METADATA_PREDICATES = frozenset(
    {"effective_date", "execution_date", "publication_date", "expiry_date"}
)


def _is_document_metadata_claim(claim: ExtractedClaim) -> bool:
    """Return True for synthetic DEADLINE or header-date metadata claims."""
    if (
        claim.claim_type == "DEADLINE"
        and (claim.subject or "").strip().lower() == "document"
        and (claim.predicate or "").strip().lower() in _METADATA_PREDICATES
    ):
        return True
    obj = (claim.object_value or "").strip()
    if re.match(
        r"^(?:effective|issued|approved|sent|captured|published|board\s+resolution)\s*:",
        obj,
        re.IGNORECASE,
    ):
        return True
    return False


_CLAIM_WORD_RE = re.compile(r"[a-z0-9]+")

_SWEEP_META_TOKENS = frozenset(
    {
        "verify",
        "check",
        "compare",
        "audit",
        "evaluate",
        "validate",
        "compliance",
        "temporal",
        "status",
        "claim",
        "claims",
        "consistency",
        "bundle",
        "valid",
        "cross",
        "document",
        "documents",
        "policy",
        "policies",
        "large",
        "beyond",
        "offset",
        "equal",
        "rank",
        "conflict",
        "multi",
        "reason",
        "precedence",
        "tampered",
        "attempt",
        "mismatched",
        "evidence",
        "employee",
        "employees",
    }
)
_GENERIC_QUERY_TOKENS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "what",
        "when",
        "where",
        "which",
        "who",
        "whom",
        "how",
        "does",
        "did",
        "are",
        "is",
        "was",
        "were",
        "be",
        "been",
        "can",
        "could",
        "would",
        "should",
        "will",
        "shall",
        "must",
        "may",
        "might",
        "have",
        "has",
        "had",
        "that",
        "this",
        "these",
        "those",
        "from",
        "into",
        "per",
        "all",
        "any",
        "free",
        "new",
        "full",
        "time",
        "employees",
        "employee",
        "staff",
        "workers",
        "worker",
        "personnel",
        "people",
        "company",
        "corporate",
        "organization",
        "policy",
        "policies",
        "rule",
        "rules",
        "standard",
        "document",
        "documents",
        "doc",
        "claim",
        "claims",
        "verify",
        "check",
        "receive",
        "receives",
        "received",
        "get",
        "gets",
        "earn",
        "earns",
        "entitled",
        "qualify",
        "qualifies",
        "allow",
        "allows",
        "allowed",
        "approved",
        "approval",
        "rate",
        "limit",
        "cap",
        "amount",
        "usd",
        "eur",
        "gbp",
        "inr",
        "chf",
        "day",
        "days",
        "week",
        "weeks",
        "month",
        "months",
        "year",
        "years",
    }
)


def _is_compliance_sweep_query(query: str) -> bool:
    """Return True strictly for generic document-sweep checks without domain propositions."""
    norm = " ".join((query or "").strip().lower().split())
    if not norm or norm == "verify compliance, temporal status, and claim consistency":
        return True
    toks = [t for t in _CLAIM_WORD_RE.findall(norm) if len(t) >= 3 and not t.isdigit()]
    if not toks:
        return True
    return all(t in _SWEEP_META_TOKENS for t in toks)


def _query_substantive_domain_terms(query: str) -> set[str]:
    norm = " ".join((query or "").strip().lower().split())
    return {
        t
        for t in _CLAIM_WORD_RE.findall(norm)
        if len(t) >= 3 and not t.isdigit() and t not in _GENERIC_QUERY_TOKENS
    }


def _filter_claims_by_query_relevance(
    query: str,
    scoped_claims: list[ExtractedClaim],
    doc_evidences_cache: dict[str, list[EvidenceRecord]],
    explicit_docs: list[Document],
) -> tuple[list[ExtractedClaim], bool]:
    """Require demonstrable query-to-evidence/claim relevance when query_topic is None.

    Returns (relevant_claims, uncovered_material_claim).
    """
    if _is_compliance_sweep_query(query):
        return scoped_claims, False

    domain_terms = _query_substantive_domain_terms(query)
    if not domain_terms:
        return scoped_claims, False

    ev_by_id = {
        ev.evidence_id: ev
        for doc in explicit_docs
        for ev in doc_evidences_cache.get(doc.document_id, [])
    }

    relevant_claims: list[ExtractedClaim] = []
    for claim in scoped_claims:
        ev_obj = ev_by_id.get(claim.evidence_id) if claim.evidence_id else None
        ev_text = ev_obj.evidence_text if ev_obj is not None else ""
        haystack = " ".join(
            [
                claim.subject or "",
                claim.predicate or "",
                claim.object_value or "",
                claim.claim_text or "",
                ev_text,
            ]
        ).lower()
        cand_tokens = set(_CLAIM_WORD_RE.findall(haystack))
        overlap = domain_terms & cand_tokens
        ratio = len(overlap) / float(len(domain_terms))
        if overlap and ratio >= 0.34:
            relevant_claims.append(claim)

    if relevant_claims:
        return relevant_claims, False

    # Fallback check: clean evidence mentions majority of substantive query terms
    # even without an extracted claim.
    from app.llm.protocol import detect_injection_patterns

    clean_ev_tokens: set[str] = set()
    for doc in explicit_docs:
        if doc.injection_flagged:
            continue
        for ev in doc_evidences_cache.get(doc.document_id, []):
            if bool((ev.evidence_metadata or {}).get("source_chunk_injection_flagged")):
                continue
            if detect_injection_patterns(ev.evidence_text or ""):
                continue
            clean_ev_tokens.update(_CLAIM_WORD_RE.findall((ev.evidence_text or "").lower()))

    ev_overlap = domain_terms & clean_ev_tokens
    if ev_overlap and (len(ev_overlap) / float(len(domain_terms))) >= 0.5:
        return scoped_claims, False

    return [], True


def _extract_query_topic(query: str) -> str | None:
    """Match a verification query string to a canonical policy topic when identifiable."""
    from app.services.claim_comparison import _TOPIC_PATTERNS

    norm = " ".join((query or "").lower().split())
    for topic, pattern in _TOPIC_PATTERNS:
        if pattern.search(norm):
            return topic
    return None


def _amendment_topic(am: AmendmentRecord) -> str | None:
    """Infer canonical topic for an AmendmentRecord using entity, attribute, and source text."""
    from app.services.claim_comparison import _TOPIC_PATTERNS

    text = " ".join(
        " ".join(part for part in (am.entity, am.attribute, am.source_reference) if part)
        .lower()
        .split()
    )
    for topic, pattern in _TOPIC_PATTERNS:
        if pattern.search(text):
            return topic
    return None


_IDEMPOTENCY_LOCK_GUARD = threading.Lock()
_VERIFICATION_IDEMPOTENCY_LOCKS: dict[str, threading.Lock] = {}


def _get_verification_idempotency_lock(idempotency_key: str) -> threading.Lock:
    """Return a per-key threading lock to serialize concurrent identical verifications."""
    with _IDEMPOTENCY_LOCK_GUARD:
        lock = _VERIFICATION_IDEMPOTENCY_LOCKS.get(idempotency_key)
        if lock is None:
            if len(_VERIFICATION_IDEMPOTENCY_LOCKS) > 512:
                stale_keys = [
                    k for k, item in _VERIFICATION_IDEMPOTENCY_LOCKS.items() if not item.locked()
                ]
                for k in stale_keys[:256]:
                    _VERIFICATION_IDEMPOTENCY_LOCKS.pop(k, None)
            lock = threading.Lock()
            _VERIFICATION_IDEMPOTENCY_LOCKS[idempotency_key] = lock
        return lock


def _compute_verification_idempotency_key(
    db: Session,
    request: VerificationEvaluateRequest,
    *,
    execution_mode: ExecutionMode,
) -> str:
    """Build a canonical fingerprint covering query, scope, versions, amendments, and config."""
    from sqlalchemy import select

    from app.database.models.relationship import DocumentRelationship

    scope_docs = sorted(str(x) for x in request.document_ids)
    scope_claims = sorted(str(x) for x in request.claim_ids)
    scope_evidence = sorted(str(x) for x in request.evidence_ids)

    doc_stmt = select(
        Document.document_id,
        Document.sha256,
        Document.document_type,
        Document.status,
        Document.effective_date,
        Document.chunk_count,
        Document.claim_count,
        Document.injection_flagged,
        Document.is_archived,
    )
    if scope_docs:
        doc_stmt = doc_stmt.where(Document.document_id.in_(scope_docs))
    doc_state = sorted(
        (
            row[0],
            row[1],
            row[2],
            row[3],
            row[4].isoformat() if row[4] is not None else None,
            int(row[5] or 0),
            int(row[6] or 0),
            bool(row[7]),
            bool(row[8]),
        )
        for row in db.execute(doc_stmt).all()
    )

    claim_stmt = select(ExtractedClaim.claim_id, ExtractedClaim.claim_sha256)
    if scope_claims:
        claim_stmt = claim_stmt.where(ExtractedClaim.claim_id.in_(scope_claims))
    elif scope_docs:
        claim_stmt = claim_stmt.where(ExtractedClaim.document_id.in_(scope_docs))
    claim_state = sorted((row[0], row[1]) for row in db.execute(claim_stmt).all())

    ev_stmt = select(EvidenceRecord.evidence_id, EvidenceRecord.evidence_sha256)
    if scope_evidence:
        ev_stmt = ev_stmt.where(EvidenceRecord.evidence_id.in_(scope_evidence))
    elif scope_docs:
        ev_stmt = ev_stmt.where(EvidenceRecord.document_id.in_(scope_docs))
    ev_state = sorted((row[0], row[1]) for row in db.execute(ev_stmt).all())

    am_stmt = select(
        AmendmentRecord.amendment_id,
        AmendmentRecord.amendment_sha256,
        AmendmentRecord.target_document_id,
        AmendmentRecord.effective_date,
        AmendmentRecord.flags,
    )
    if scope_docs:
        am_stmt = am_stmt.where(
            (AmendmentRecord.amendment_document_id.in_(scope_docs))
            | (AmendmentRecord.target_document_id.in_(scope_docs))
        )
    am_state = sorted(
        (
            row[0],
            row[1],
            row[2],
            row[3].isoformat() if row[3] is not None else None,
            list(row[4] or []),
        )
        for row in db.execute(am_stmt).all()
    )

    rel_stmt = select(
        DocumentRelationship.relationship_id,
        DocumentRelationship.relationship_type,
        DocumentRelationship.source_document_id,
        DocumentRelationship.target_document_id,
    )
    if scope_docs:
        rel_stmt = rel_stmt.where(
            (DocumentRelationship.source_document_id.in_(scope_docs))
            | (DocumentRelationship.target_document_id.in_(scope_docs))
        )
    rel_state = sorted((row[0], row[1], row[2], row[3]) for row in db.execute(rel_stmt).all())

    canonical_payload = {
        "query": " ".join((request.query or "").strip().lower().split()),
        "as_of_date": request.as_of_date.isoformat() if request.as_of_date else None,
        "execution_mode": execution_mode.value,
        "entity": " ".join((request.entity or "").strip().lower().split()) or None,
        "attribute": " ".join((request.attribute or "").strip().lower().split()) or None,
        "clause_id": (request.clause_id or "").strip().lower() or None,
        "requested_document_ids": scope_docs,
        "requested_claim_ids": scope_claims,
        "requested_evidence_ids": scope_evidence,
        "doc_state": doc_state,
        "claim_state": claim_state,
        "ev_state": ev_state,
        "am_state": am_state,
        "rel_state": rel_state,
    }
    encoded = json.dumps(canonical_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _find_existing_verification_by_idempotency_key(
    db: Session,
    *,
    idempotency_key: str,
    execution_mode: ExecutionMode,
    as_of_date: Any,
) -> VerificationRecord | None:
    """Return a persisted VerificationRecord matching the canonical idempotency key."""
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    batch_size = 100
    offset = 0
    while True:
        stmt = (
            select(VerificationRecord)
            .options(
                selectinload(VerificationRecord.document_links),
                selectinload(VerificationRecord.claim_links),
                selectinload(VerificationRecord.evidence_links),
            )
            .where(VerificationRecord.execution_mode == execution_mode.value)
        )
        if as_of_date is not None:
            stmt = stmt.where(VerificationRecord.as_of_date == as_of_date)
        else:
            stmt = stmt.where(VerificationRecord.as_of_date.is_(None))
        stmt = (
            stmt.order_by(
                VerificationRecord.created_at.desc(),
                VerificationRecord.verification_id.asc(),
            )
            .offset(offset)
            .limit(batch_size)
        )
        rows = list(db.scalars(stmt).all())
        if not rows:
            return None
        for rec in rows:
            summary = rec.gate_summary or {}
            if isinstance(summary, dict) and summary.get("idempotency_key") == idempotency_key:
                return rec
        if len(rows) < batch_size:
            return None
        offset += len(rows)


def run_verification_evaluation(
    db: Session,
    request: VerificationEvaluateRequest,
    *,
    execution_mode: ExecutionMode = ExecutionMode.DETERMINISTIC,
) -> VerificationRecordResponse:
    """Server-side orchestration executing provenance, comparison, authority, temporal, and gate."""
    # Validate every explicitly supplied UUID exists before idempotency lookup or orchestration.
    explicit_docs_check: list[Document] = []
    for doc_uuid in request.document_ids:
        doc = get_document_by_id(db, str(doc_uuid))
        if doc is None:
            raise NotFoundError(
                "Referenced document not found.",
                details={"document_id": str(doc_uuid)},
            )
        explicit_docs_check.append(doc)
    for claim_uuid in request.claim_ids:
        if get_claim_by_id(db, str(claim_uuid)) is None:
            raise NotFoundError(
                "Referenced claim not found.",
                details={"claim_id": str(claim_uuid)},
            )
    for ev_uuid in request.evidence_ids:
        if get_evidence_by_id(db, str(ev_uuid)) is None:
            raise NotFoundError(
                "Referenced evidence record not found.",
                details={"evidence_id": str(ev_uuid)},
            )

    idempotency_key = _compute_verification_idempotency_key(
        db,
        request,
        execution_mode=execution_mode,
    )
    key_lock = _get_verification_idempotency_lock(idempotency_key)
    with key_lock:
        if not db.new and not db.dirty and not db.deleted:
            db.expire_all()
        existing = _find_existing_verification_by_idempotency_key(
            db,
            idempotency_key=idempotency_key,
            execution_mode=execution_mode,
            as_of_date=request.as_of_date,
        )
        if existing is not None:
            return to_verification_record_response(existing)
        return _execute_verification_orchestration(
            db,
            request,
            execution_mode=execution_mode,
            idempotency_key=idempotency_key,
        )


def _execute_verification_orchestration(
    db: Session,
    request: VerificationEvaluateRequest,
    *,
    execution_mode: ExecutionMode = ExecutionMode.DETERMINISTIC,
    idempotency_key: str | None = None,
) -> VerificationRecordResponse:
    from datetime import date as date_type

    from sqlalchemy import select

    from app.database.models.relationship import DocumentRelationship
    from app.schemas.amendments import TemporalValidityAssessment
    from app.services.claim_comparison import (
        _TOPIC_PATTERNS,
        _extract_topic,
        compare_claims_by_ids,
    )
    from app.services.temporal_reasoning import (
        _attributes_compatible,
        _claim_clause_id,
        _claim_matches_query,
        _entities_compatible,
        _extract_amendment_flags,
        _load_all_document_claims,
        _load_all_document_evidence,
        evaluate_claim_temporal_validity,
        resolve_document_effective_date,
        resolve_temporal_policy,
    )

    # 1. Validate every explicitly supplied UUID exists before orchestration.
    explicit_docs: list[Document] = []
    for doc_uuid in request.document_ids:
        doc = get_document_by_id(db, str(doc_uuid))
        if doc is None:
            raise NotFoundError(
                "Document not found.",
                details={"document_id": str(doc_uuid)},
            )
        explicit_docs.append(doc)

    explicit_claims: list[ExtractedClaim] = []
    for claim_uuid in request.claim_ids:
        claim = get_claim_by_id(db, str(claim_uuid))
        if claim is None:
            raise NotFoundError(
                "Claim not found.",
                details={"claim_id": str(claim_uuid)},
            )
        explicit_claims.append(claim)

    explicit_evidences: list[EvidenceRecord] = []
    for ev_uuid in request.evidence_ids:
        ev = get_evidence_by_id(db, str(ev_uuid))
        if ev is None:
            raise NotFoundError(
                "Evidence record not found.",
                details={"evidence_id": str(ev_uuid)},
            )
        explicit_evidences.append(ev)

    # Cache document-level evidence up front for provenance checks and uncovered-topic detection.
    doc_evidences_cache: dict[str, list[EvidenceRecord]] = {}
    for doc in explicit_docs:
        if doc.document_id not in doc_evidences_cache:
            doc_evidences_cache[doc.document_id] = _load_all_document_evidence(db, doc.document_id)

    # 2. Gather ALL claims deterministically via full pagination (never silent truncation).
    eval_claims: list[ExtractedClaim] = []
    seen_claim_ids: set[str] = set()
    for claim in explicit_claims:
        if claim.claim_id not in seen_claim_ids:
            seen_claim_ids.add(claim.claim_id)
            eval_claims.append(claim)

    uncovered_material_claim = False
    query_topic = _extract_query_topic(request.query)
    raw_doc_claims: list[ExtractedClaim] = []
    if explicit_docs:
        seen_raw_ids: set[str] = set()
        for doc in explicit_docs:
            for claim in _load_all_document_claims(db, doc.document_id):
                if claim.claim_id not in seen_raw_ids:
                    seen_raw_ids.add(claim.claim_id)
                    raw_doc_claims.append(claim)

    raw_doc_claim_id_set = {c.claim_id for c in raw_doc_claims}
    explicit_claim_id_set = {c.claim_id for c in explicit_claims}
    is_doc_wide_scope = (not explicit_claims and bool(explicit_docs)) or (
        bool(explicit_docs)
        and bool(raw_doc_claim_id_set)
        and explicit_claim_id_set >= raw_doc_claim_id_set
        and (len(explicit_claims) >= 2 or query_topic is not None)
    )

    explicit_date_query = (request.entity or "").strip().lower() == "document" or (
        request.attribute or ""
    ).strip().lower() in _METADATA_PREDICATES

    if is_doc_wide_scope:
        base_pool = list(eval_claims) if eval_claims else list(raw_doc_claims)
        non_metadata_claims = [c for c in base_pool if not _is_document_metadata_claim(c)]
        candidate_claims = (
            non_metadata_claims if non_metadata_claims and not explicit_date_query else base_pool
        )

        if request.entity and request.attribute:
            eval_claims = [
                claim
                for claim in candidate_claims
                if _claim_matches_query(
                    claim,
                    entity=request.entity,
                    attribute=request.attribute,
                    clause_id=request.clause_id,
                )
            ]
        else:
            scoped_claims = [
                claim
                for claim in candidate_claims
                if not request.clause_id or _claim_clause_id(claim) == request.clause_id
            ]
            if query_topic is not None:
                topic_claims = [c for c in scoped_claims if _extract_topic(c) == query_topic]
                if topic_claims:
                    eval_claims = topic_claims
                else:
                    topic_pattern = dict(_TOPIC_PATTERNS).get(query_topic)
                    from app.llm.protocol import detect_injection_patterns

                    has_ev_topic_mention = bool(
                        topic_pattern
                        and any(
                            not doc.injection_flagged
                            and not (ev.evidence_metadata or {}).get(
                                "source_chunk_injection_flagged"
                            )
                            and not detect_injection_patterns(ev.evidence_text or "")
                            and topic_pattern.search((ev.evidence_text or "").lower())
                            for doc in explicit_docs
                            for ev in doc_evidences_cache.get(doc.document_id, [])
                        )
                    )
                    if has_ev_topic_mention:
                        eval_claims = scoped_claims
                    else:
                        uncovered_material_claim = True
                        eval_claims = []
            elif not explicit_claims:
                relevant_claims, rel_uncovered = _filter_claims_by_query_relevance(
                    request.query,
                    scoped_claims,
                    doc_evidences_cache,
                    explicit_docs,
                )
                if rel_uncovered:
                    uncovered_material_claim = True
                    eval_claims = []
                else:
                    eval_claims = relevant_claims
    elif eval_claims and not explicit_date_query:
        non_meta_explicit = [c for c in eval_claims if not _is_document_metadata_claim(c)]
        if non_meta_explicit:
            eval_claims = non_meta_explicit

    eval_ev_ids_list: list[str] = [ev.evidence_id for ev in explicit_evidences]
    eval_ev_ids_list.extend(c.evidence_id for c in eval_claims if c.evidence_id)
    for doc in explicit_docs:
        eval_ev_ids_list.extend(ev.evidence_id for ev in doc_evidences_cache[doc.document_id])
    eval_ev_ids: list[str] = list(dict.fromkeys(eval_ev_ids_list))

    scope_doc_ids = list(dict.fromkeys(doc.document_id for doc in explicit_docs))
    if not scope_doc_ids:
        scope_doc_ids = list(
            dict.fromkeys(
                [c.document_id for c in eval_claims] + [ev.document_id for ev in explicit_evidences]
            )
        )

    distinct_doc_ids = list(dict.fromkeys(scope_doc_ids + [c.document_id for c in eval_claims]))

    # Load Document records and compute per-document provenance + temporal readiness.
    docs_map: dict[str, Document] = {doc.document_id: doc for doc in explicit_docs}
    for doc_id in distinct_doc_ids:
        if doc_id not in docs_map:
            loaded = get_document_by_id(db, doc_id)
            if loaded is not None:
                docs_map[doc_id] = loaded
        if doc_id not in doc_evidences_cache:
            doc_evidences_cache[doc_id] = _load_all_document_evidence(db, doc_id)

    doc_readiness: dict[
        str, tuple[bool, bool, bool, date_type | None, list[AbstentionReasonCode]]
    ] = {}
    for doc_id in distinct_doc_ids:
        doc_obj = docs_map.get(doc_id)
        if doc_obj is None:
            doc_readiness[doc_id] = (
                False,
                False,
                False,
                None,
                [AbstentionReasonCode.NO_EVIDENCE],
            )
            continue

        ev_list = doc_evidences_cache.get(doc_id, [])
        doc_reasons: list[AbstentionReasonCode] = []
        if bool(doc_obj.injection_flagged):
            doc_reasons.append(AbstentionReasonCode.INJECTION_SUSPECTED)

        ev_prov_ok = bool(ev_list)
        if not ev_list:
            doc_reasons.append(AbstentionReasonCode.NO_EVIDENCE)
        for ev in ev_list:
            ok_ev, ev_reasons = verify_evidence_provenance(
                db,
                document_id=doc_obj.document_id,
                evidence_id=ev.evidence_id,
                evidence=ev,
                version_id=ev.version_id,
                document=doc_obj,
            )
            if not ok_ev:
                ev_prov_ok = False
                doc_reasons.extend(ev_reasons)

        doc_inj = AbstentionReasonCode.INJECTION_SUSPECTED in doc_reasons
        doc_eff_date, date_reasons = resolve_document_effective_date(db, doc_obj)
        if AbstentionReasonCode.INJECTION_SUSPECTED in date_reasons:
            doc_inj = True
        if request.as_of_date is None:
            doc_temp_ok = False
            doc_reasons.append(AbstentionReasonCode.DATE_UNRESOLVED)
        elif doc_eff_date is None or request.as_of_date < doc_eff_date:
            doc_temp_ok = False
            doc_reasons.extend(date_reasons or [AbstentionReasonCode.DATE_UNRESOLVED])
        else:
            doc_temp_ok = True

        ordered_doc_reasons, _ = order_abstention_reasons(doc_reasons)
        doc_readiness[doc_id] = (
            ev_prov_ok and not doc_inj,
            doc_temp_ok,
            doc_inj,
            doc_eff_date,
            ordered_doc_reasons,
        )

    # Load persisted AmendmentRecords & SUPERSEDES edges inside this document bundle.
    bundle_amendments: list[AmendmentRecord] = (
        list(
            db.scalars(
                select(AmendmentRecord).where(
                    (AmendmentRecord.amendment_document_id.in_(distinct_doc_ids))
                    | (AmendmentRecord.target_document_id.in_(distinct_doc_ids))
                )
            ).all()
        )
        if distinct_doc_ids
        else []
    )
    bundle_supersedes_rels: list[DocumentRelationship] = (
        list(
            db.scalars(
                select(DocumentRelationship).where(
                    DocumentRelationship.relationship_type == "SUPERSEDES",
                    DocumentRelationship.source_document_id.in_(distinct_doc_ids),
                    DocumentRelationship.target_document_id.in_(distinct_doc_ids),
                )
            ).all()
        )
        if len(distinct_doc_ids) >= 2
        else []
    )

    # Detect valid future-dated amendments not yet in force on as_of_date when target doc is active.
    future_amendment_doc_ids: set[str] = set()
    if request.as_of_date is not None and is_doc_wide_scope and len(distinct_doc_ids) >= 2:
        for am in bundle_amendments:
            am_doc = docs_map.get(am.amendment_document_id)
            tgt_id = am.target_document_id
            if (
                am_doc is None
                or tgt_id not in distinct_doc_ids
                or tgt_id == am.amendment_document_id
            ):
                continue
            am_prov, am_temp, am_inj, am_eff, _ = doc_readiness.get(
                am.amendment_document_id, (False, False, False, None, [])
            )
            tgt_prov, tgt_temp, tgt_inj, _, _ = doc_readiness.get(
                tgt_id, (False, False, False, None, [])
            )
            am_flags = _extract_amendment_flags(am)
            if (
                am_doc.document_type == DocumentType.AMENDMENT.value
                and am_prov
                and not am_inj
                and not am_flags
                and not am_temp
                and am_eff is not None
                and request.as_of_date < am_eff
                and tgt_prov
                and tgt_temp
                and not tgt_inj
            ):
                future_amendment_doc_ids.add(am.amendment_document_id)
        if future_amendment_doc_ids:
            remaining = [c for c in eval_claims if c.document_id not in future_amendment_doc_ids]
            if remaining:
                eval_claims = remaining
            else:
                future_amendment_doc_ids.clear()

    override_docs: dict[str, tuple[int, date_type]] = {}
    if request.as_of_date is not None and len(eval_claims) >= 2 and not uncovered_material_claim:
        explicit_sup_srcs = {
            (rel.source_document_id, rel.target_document_id) for rel in bundle_supersedes_rels
        }
        for did, doc_obj in docs_map.items():
            d_prov, d_temp, d_inj, d_eff, _ = doc_readiness.get(
                did, (False, False, False, None, [])
            )
            _, d_rank = resolve_document_type_and_rank(doc_obj)
            is_draft_flag = bool((doc_obj.document_metadata or {}).get("is_draft"))
            span_lower = (doc_obj.classification_evidence_span or "").lower()
            has_override_cue = (
                "override" in span_lower
                or "directive" in span_lower
                or "supreme" in span_lower
                or any(src == did for src, _ in explicit_sup_srcs)
            )
            if (
                d_prov
                and d_temp
                and not d_inj
                and not is_draft_flag
                and d_rank >= 70
                and has_override_cue
                and d_eff is not None
                and d_eff <= request.as_of_date
            ):
                override_docs[did] = (d_rank, d_eff)

        if override_docs:
            override_topics = {
                _extract_topic(c)
                for c in eval_claims
                if c.document_id in override_docs and _extract_topic(c) is not None
            }
            filtered_claims: list[ExtractedClaim] = []
            for c in eval_claims:
                if c.document_id in override_docs:
                    filtered_claims.append(c)
                    continue
                c_doc = docs_map.get(c.document_id)
                _, c_rank = (
                    resolve_document_type_and_rank(c_doc) if c_doc is not None else (None, 0)
                )
                c_eff = doc_readiness.get(c.document_id, (False, False, False, None, []))[3]
                c_topic = _extract_topic(c)
                superseded_by_directive = any(
                    c_rank < ov_rank
                    and (c_eff is None or ov_eff > c_eff)
                    and (c_topic is None or c_topic in override_topics)
                    for ov_rank, ov_eff in override_docs.values()
                )
                if superseded_by_directive:
                    continue
                filtered_claims.append(c)
            if filtered_claims:
                eval_claims = filtered_claims
                eval_claim_ids = [c.claim_id for c in eval_claims]

    # Check document-level injection/provenance failure or flagged/same-date amendments in bundle.
    any_bundle_doc_prov_or_inj_fail = any(
        not doc_readiness[d][0] or doc_readiness[d][2] for d in distinct_doc_ids
    )
    has_blocking_amendment_in_bundle = False
    same_date_conflict_detected = False
    for am in bundle_amendments:
        if am.amendment_document_id not in distinct_doc_ids:
            continue
        am_doc_obj = docs_map.get(am.amendment_document_id)
        if (
            am_doc_obj is not None
            and am_doc_obj.document_type == DocumentType.ORIGINAL_POLICY.value
        ):
            # Baseline ORIGINAL_POLICY governance clauses ("Policy amendments require...") are
            # not standalone amendments and must not block multi-document verification.
            continue
        am_flags = _extract_amendment_flags(am, via_unresolved_ref=(am.target_document_id is None))
        if am_flags:
            if override_docs and am_doc_obj is not None:
                _, am_rank = resolve_document_type_and_rank(am_doc_obj)
                am_eff = doc_readiness.get(
                    am.amendment_document_id, (False, False, False, None, [])
                )[3]
                am_overridden = any(
                    am_rank < ov_rank and (am_eff is None or ov_eff > am_eff)
                    for ov_rank, ov_eff in override_docs.values()
                )
                if am_overridden and not any(
                    c.document_id in {am.amendment_document_id, am.target_document_id}
                    for c in eval_claims
                ):
                    continue
            am_topic = _amendment_topic(am)
            if (
                query_topic is None
                or am_topic is None
                or am_topic == query_topic
                or any(
                    c.document_id in {am.amendment_document_id, am.target_document_id}
                    for c in eval_claims
                )
            ):
                has_blocking_amendment_in_bundle = True
                if AmendmentFlag.CONFLICTING_SAME_DATE in am_flags:
                    same_date_conflict_detected = True
                break

    # Also detect active AMENDMENT pairs sharing equal effective_date and authority rank
    # on conflicting claims/effects without an explicit SUPERSEDES resolution edge.
    explicit_sup_pairs = {
        (rel.source_document_id, rel.target_document_id)
        for rel in bundle_supersedes_rels
        if rel.source_document_id and rel.target_document_id
    }
    active_amend_docs: list[tuple[Document, date_type, int]] = []
    for doc_id in distinct_doc_ids:
        d_obj = docs_map.get(doc_id)
        if d_obj is None or d_obj.document_type != DocumentType.AMENDMENT.value:
            continue
        if doc_id in future_amendment_doc_ids:
            continue
        d_prov, d_temp, d_inj, d_eff, _ = doc_readiness.get(doc_id, (False, False, False, None, []))
        if d_prov and d_temp and not d_inj and d_eff is not None:
            active_amend_docs.append((d_obj, d_eff, resolve_document_type_and_rank(d_obj)[1]))

    if len(active_amend_docs) >= 2:
        from app.services.claim_comparison import compare_claims_by_ids as _cmp_ids

        for idx in range(len(active_amend_docs)):
            for jdx in range(idx + 1, len(active_amend_docs)):
                d_a, eff_a, rank_a = active_amend_docs[idx]
                d_b, eff_b, rank_b = active_amend_docs[jdx]
                if eff_a != eff_b or rank_a != rank_b:
                    continue
                if (d_a.document_id, d_b.document_id) in explicit_sup_pairs or (
                    d_b.document_id,
                    d_a.document_id,
                ) in explicit_sup_pairs:
                    continue
                pair_claim_ids = [
                    c.claim_id
                    for c in eval_claims
                    if c.document_id in {d_a.document_id, d_b.document_id}
                ]
                if len(pair_claim_ids) >= 2:
                    pair_cmps = _cmp_ids(db, pair_claim_ids, as_of_date=request.as_of_date)
                    if any(
                        cm.comparison_type
                        in {
                            ComparisonType.DIRECT_CONTRADICTION,
                            ComparisonType.PARTIAL_CONTRADICTION,
                        }
                        for cm in pair_cmps
                    ):
                        has_blocking_amendment_in_bundle = True
                        same_date_conflict_detected = True
                        break
            if same_date_conflict_detected:
                break

    # When operating at document scope with a known as_of_date and clean bundle provenance,
    # exclude cleanly superseded claims and claims strictly outside their active date window
    # whenever at least one clean active claim remains for evaluation.
    if (
        request.as_of_date is not None
        and is_doc_wide_scope
        and eval_claims
        and not uncovered_material_claim
        and not any_bundle_doc_prov_or_inj_fail
        and not has_blocking_amendment_in_bundle
    ):
        superseded_by_bundle: set[str] = set()
        active_clean_ams = [
            am
            for am in bundle_amendments
            if am.amendment_document_id in distinct_doc_ids
            and am.amendment_document_id not in future_amendment_doc_ids
            and am.target_document_id in distinct_doc_ids
            and not _extract_amendment_flags(am)
            and am.effective_date is not None
            and am.effective_date <= request.as_of_date
            and (am.expiry_date is None or am.expiry_date >= request.as_of_date)
            and am.operation in {"MODIFY", "REPLACE", "DELETE", "SUPERSEDE", "CLARIFY"}
        ]
        full_supersede_pairs: set[tuple[str, str]] = {
            (rel.source_document_id, rel.target_document_id)
            for rel in bundle_supersedes_rels
            if rel.source_document_id
            and rel.target_document_id
            and rel.source_document_id not in future_amendment_doc_ids
            and not (rel.relationship_metadata or {}).get("partial_supersession")
            and doc_readiness.get(rel.source_document_id, (False, False, False, None, []))[1]
        }

        per_claim_validity: list[tuple[ExtractedClaim, TemporalValidityAssessment]] = []
        for claim in eval_claims:
            tv = evaluate_claim_temporal_validity(db, claim.claim_id, request.as_of_date)
            per_claim_validity.append((claim, tv))
            c_clause = _claim_clause_id(claim)
            c_topic = _extract_topic(claim)
            if tv.is_superseded and not tv.abstention_reasons:
                superseded_by_bundle.add(claim.claim_id)
                continue
            for src_id, tgt_id in full_supersede_pairs:
                if claim.document_id == tgt_id and src_id != tgt_id:
                    superseded_by_bundle.add(claim.claim_id)
                    break
            if claim.claim_id in superseded_by_bundle:
                continue
            for am in active_clean_ams:
                am_topic = _amendment_topic(am)
                if claim.document_id != am.target_document_id:
                    # Clean CLARIFY amendment supersedes older/equal-or-lower-rank
                    # peer claims on the exact same topic within the active bundle.
                    if (
                        am.operation == "CLARIFY"
                        and am.new_value is not None
                        and am_topic is not None
                        and c_topic == am_topic
                        and claim.document_id != am.amendment_document_id
                    ):
                        peer_doc = docs_map.get(claim.document_id)
                        tgt_doc = docs_map.get(am.target_document_id)
                        peer_eff = doc_readiness.get(
                            claim.document_id, (False, False, False, None, [])
                        )[3]
                        if (
                            peer_doc is not None
                            and tgt_doc is not None
                            and am.effective_date is not None
                        ):
                            _, peer_rank = resolve_document_type_and_rank(peer_doc)
                            _, tgt_rank = resolve_document_type_and_rank(tgt_doc)
                            if (
                                peer_rank > 0
                                and peer_rank <= tgt_rank
                                and peer_eff is not None
                                and peer_eff <= am.effective_date
                            ):
                                superseded_by_bundle.add(claim.claim_id)
                                break
                    continue
                if (
                    am.scope == "full_document"
                    or (
                        c_clause is not None
                        and am.target_clause is not None
                        and c_clause.strip().lower() == am.target_clause.strip().lower()
                    )
                    or (c_topic is not None and am_topic is not None and c_topic == am_topic)
                    or (
                        _entities_compatible(am.entity, claim.subject)
                        and _attributes_compatible(am.attribute, claim.predicate)
                    )
                ):
                    superseded_by_bundle.add(claim.claim_id)
                    break

        active_subset: list[ExtractedClaim] = []
        removed_all_clean = True
        for claim, tv in per_claim_validity:
            is_clean_active = (
                tv.is_active
                and tv.provenance_verified
                and not tv.abstention_reasons
                and claim.claim_id not in superseded_by_bundle
            )
            if is_clean_active:
                active_subset.append(claim)
            else:
                is_clean_historical = (
                    not tv.is_active
                    and not tv.is_superseded
                    and tv.provenance_verified
                    and not tv.abstention_reasons
                )
                if claim.claim_id not in superseded_by_bundle and not is_clean_historical:
                    removed_all_clean = False
                    break

        if active_subset and removed_all_clean and len(active_subset) < len(eval_claims):
            eval_claims = active_subset

    eval_claim_ids = [c.claim_id for c in eval_claims]

    # When an active, provenance-verified higher-authority internal override directive (strictly
    # newer than lower-rank policies and explicitly carrying override/supersede language or
    # SUPERSEDES edges) governs a topic, exclude overridden lower-rank claims on that topic.
    # 3. Deterministic Phase 4B pairwise comparisons across evaluated claims.
    comparisons = (
        compare_claims_by_ids(db, eval_claim_ids, as_of_date=request.as_of_date)
        if len(eval_claim_ids) >= 2
        else []
    )
    # When evaluating a large multi-document corpus (>2 explicit docs) and query claims matched
    # specific documents, scope authority/readiness checks to the matched documents and their
    # linked amendment counterparts rather than letting unrelated UNKNOWN docs fail the query.
    active_check_doc_ids = list(distinct_doc_ids)
    if len(explicit_docs) > 2 and eval_claims and not uncovered_material_claim:
        matched_doc_set = {c.document_id for c in eval_claims}
        for am in bundle_amendments:
            if am.amendment_document_id in matched_doc_set and am.target_document_id:
                matched_doc_set.add(am.target_document_id)
            if am.target_document_id in matched_doc_set:
                matched_doc_set.add(am.amendment_document_id)
        scoped_check_ids = [d for d in distinct_doc_ids if d in matched_doc_set]
        if scoped_check_ids:
            active_check_doc_ids = scoped_check_ids

    any_doc_unready_or_unknown = any(
        (
            not doc_readiness[d][0]
            or not doc_readiness[d][1]
            or doc_readiness[d][2]
            or (
                d in docs_map
                and (
                    resolve_document_type_and_rank(docs_map[d])[0] == DocumentType.UNKNOWN
                    or resolve_document_type_and_rank(docs_map[d])[1] <= 0
                )
            )
        )
        for d in active_check_doc_ids
        if d not in future_amendment_doc_ids
    )

    # 4. Deterministic Phase 4C authority comparison on multi-doc conflicts or unreadiness.
    authority_results = []
    covered_doc_pairs: set[tuple[str, str]] = set()
    if len(active_check_doc_ids) >= 2:
        has_genuine_conflict = any(
            cmp_item.comparison_type
            in {
                ComparisonType.DIRECT_CONTRADICTION,
                ComparisonType.PARTIAL_CONTRADICTION,
                ComparisonType.UNRESOLVED_AMBIGUITY,
            }
            for cmp_item in comparisons
        )
        needs_authority_adjudication = (
            has_genuine_conflict
            or any_doc_unready_or_unknown
            or uncovered_material_claim
            or not eval_claims
        )
        if needs_authority_adjudication:
            for idx in range(len(eval_claims)):
                for jdx in range(idx + 1, len(eval_claims)):
                    if eval_claims[idx].document_id != eval_claims[jdx].document_id:
                        authority_results.append(
                            resolve_claim_authority(
                                db,
                                eval_claims[idx],
                                eval_claims[jdx],
                                as_of_date=request.as_of_date,
                            )
                        )
                        pair = tuple(
                            sorted((eval_claims[idx].document_id, eval_claims[jdx].document_id))
                        )
                        covered_doc_pairs.add((pair[0], pair[1]))

            # Evaluate document pairs not covered by claim-level authority comparison,
            # never defaulting provenance_verified or temporal_applicable to True.
            for idx in range(len(active_check_doc_ids)):
                for jdx in range(idx + 1, len(active_check_doc_ids)):
                    doc_a_id = active_check_doc_ids[idx]
                    doc_b_id = active_check_doc_ids[jdx]
                    if doc_a_id in future_amendment_doc_ids or doc_b_id in future_amendment_doc_ids:
                        continue
                    pair = tuple(sorted((doc_a_id, doc_b_id)))
                    if (pair[0], pair[1]) in covered_doc_pairs:
                        continue
                    d_a = docs_map.get(doc_a_id)
                    d_b = docs_map.get(doc_b_id)
                    if d_a is not None and d_b is not None:
                        a_prov, a_temp, a_inj, _a_eff, a_reasons = doc_readiness[doc_a_id]
                        b_prov, b_temp, b_inj, _b_eff, b_reasons = doc_readiness[doc_b_id]
                        authority_results.append(
                            compare_document_authority(
                                d_a,
                                d_b,
                                left_provenance_verified=a_prov,
                                right_provenance_verified=b_prov,
                                left_temporal_applicable=a_temp,
                                right_temporal_applicable=b_temp,
                                left_injection_flagged=a_inj,
                                right_injection_flagged=b_inj,
                                extra_reasons=[*a_reasons, *b_reasons],
                            )
                        )
            require_authority_gate = True
        else:
            # Claims across multiple valid, provenance-verified documents agree without conflict.
            require_authority_gate = False
    elif len(active_check_doc_ids) == 1:
        require_authority_gate = False
    else:
        require_authority_gate = True

    # 5. Deterministic Phase 4C temporal checks (fail-closed when as_of_date is absent).
    temporal_results = []
    temporal_validities = []
    claim_doc_ids = {c.document_id for c in eval_claims}
    if request.as_of_date is not None:
        if request.entity and request.attribute:
            target_doc_id = scope_doc_ids[0] if len(scope_doc_ids) == 1 else None
            temporal_results.append(
                resolve_temporal_policy(
                    db,
                    TemporalResolutionRequest(
                        entity=request.entity,
                        attribute=request.attribute,
                        as_of_date=request.as_of_date,
                        target_document_id=target_doc_id,
                    ),
                    clause_id=request.clause_id,
                )
            )
        else:
            for cid in eval_claim_ids:
                temporal_validities.append(
                    evaluate_claim_temporal_validity(db, cid, request.as_of_date)
                )

        # Any explicit document lacking matched claims must still pass document-level readiness.
        for doc_id in active_check_doc_ids:
            if doc_id in claim_doc_ids or doc_id in future_amendment_doc_ids:
                continue
            d_prov, d_temp, _d_inj, d_eff, d_reasons = doc_readiness[doc_id]
            if not (d_prov and d_temp):
                _, primary_doc_reason = order_abstention_reasons(d_reasons)
                temporal_validities.append(
                    TemporalValidityAssessment(
                        claim_id=doc_id,
                        document_id=doc_id,
                        as_of_date=request.as_of_date,
                        effective_from=d_eff,
                        is_active=False,
                        is_superseded=False,
                        provenance_verified=d_prov,
                        abstention_reasons=d_reasons,
                        primary_abstention_reason=primary_doc_reason,
                        rationale=(
                            f"Document {doc_id} failed readiness without matched claims: "
                            f"{', '.join(r.value for r in d_reasons)}."
                        ),
                    )
                )

    resolved_value = None
    resolved_unit = None
    has_contradiction_cmp = any(
        c.comparison_type
        in {ComparisonType.DIRECT_CONTRADICTION, ComparisonType.PARTIAL_CONTRADICTION}
        for c in comparisons
    )
    if not has_contradiction_cmp:
        if temporal_results and temporal_results[0].resolved:
            resolved_value = temporal_results[0].effective_value
            resolved_unit = temporal_results[0].unit
        elif eval_claims:
            distinct_vals = {
                (
                    c.normalized_value if c.normalized_value is not None else c.object_value,
                    c.normalized_unit,
                )
                for c in eval_claims
            }
            if len(distinct_vals) == 1:
                resolved_value, resolved_unit = next(iter(distinct_vals))

    low_extraction_quality = any(
        bool((d.document_metadata or {}).get("ocr_noise_detected")) for d in docs_map.values()
    )
    require_temporal_gate = not (
        uncovered_material_claim
        and bool(active_check_doc_ids)
        and all(doc_readiness[d][1] for d in active_check_doc_ids)
    )
    if len(explicit_docs) > 2 and eval_claims and not uncovered_material_claim:
        active_set = set(active_check_doc_ids)
        scoped_ev_ids: list[str] = [
            ev.evidence_id for ev in explicit_evidences if ev.document_id in active_set
        ]
        scoped_ev_ids.extend(c.evidence_id for c in eval_claims if c.evidence_id)
        for did in active_check_doc_ids:
            scoped_ev_ids.extend(ev.evidence_id for ev in doc_evidences_cache.get(did, []))
        eval_ev_ids = list(dict.fromkeys(scoped_ev_ids))

    gate_input = AbstentionGateInput(
        query=request.query,
        as_of_date=request.as_of_date,
        execution_mode=execution_mode,
        document_ids=[UUID(did) for did in active_check_doc_ids],
        claim_ids=[UUID(cid) for cid in eval_claim_ids],
        evidence_ids=[UUID(eid) for eid in eval_ev_ids],
        comparisons=comparisons,
        authority_results=authority_results,
        temporal_results=temporal_results,
        temporal_validities=temporal_validities,
        uncovered_material_claim=uncovered_material_claim,
        low_extraction_quality=low_extraction_quality,
        critical_conflict_unresolved=same_date_conflict_detected,
        require_authority_gate=require_authority_gate,
        require_temporal_gate=require_temporal_gate,
        resolved_value=resolved_value,
        resolved_unit=resolved_unit,
    )
    extra_summary = {"idempotency_key": idempotency_key} if idempotency_key else None
    return evaluate_and_persist_verification(db, gate_input, extra_gate_summary=extra_summary)
