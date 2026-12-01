"""Deterministic Abstention Precedence Gate and historical verification persistence."""

from __future__ import annotations

from datetime import UTC, datetime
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
from app.schemas.amendments import AuthorityComparisonOutcome
from app.schemas.enums import (
    ABSTENTION_PRECEDENCE,
    AbstentionReasonCode,
    AmendmentFlag,
    ComparisonType,
    DocumentType,
    ProcessingStatus,
    QualityLevel,
    VerificationDecision,
)
from app.schemas.verification import (
    AbstentionGateInput,
    AbstentionGateResult,
    VerificationClaimRef,
    VerificationDocumentRef,
    VerificationEvidenceRef,
    VerificationHistoryListResponse,
    VerificationRecordResponse,
)
from app.services.authority import (
    order_abstention_reasons,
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
    if gate_input.incomplete_reference:
        reasons.append(AbstentionReasonCode.INCOMPLETE_REFERENCE)
    if gate_input.unsupported_inference:
        reasons.append(AbstentionReasonCode.UNSUPPORTED_INFERENCE)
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
            else:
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
) -> VerificationRecordResponse:
    """Evaluate the deterministic abstention gate and persist an immutable historical run."""
    gate_result = evaluate_abstention_gate(db, gate_input)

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
        gate_summary=gate_result.gate_summary,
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
