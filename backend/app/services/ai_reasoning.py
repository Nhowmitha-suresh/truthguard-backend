"""Phase 5 AI Reasoning Orchestrator combining Phase 4 safety with constrained LLM reasoning."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models.reasoning import AIReasoningEvidenceLink, AIReasoningRecord
from app.exceptions import LLMClientError, NotFoundError
from app.llm.deterministic_client import (
    DeterministicLLMClient,
    has_same_topic_subgroup_divergence,
    is_discretionary_ambiguous_context,
)
from app.llm.factory import create_llm_client
from app.llm.prompts import REASONING_PROMPT_VERSION
from app.llm.protocol import LLMClientProtocol
from app.logging_config import get_logger
from app.repositories.claims import get_claim_by_id
from app.repositories.documents import get_document_by_id
from app.repositories.reasoning import (
    count_reasoning_records,
    create_reasoning_record,
    get_reasoning_by_id,
    list_reasoning_records,
    to_reasoning_record_response,
)
from app.schemas.enums import (
    AbstentionReasonCode,
    ComparisonType,
    DocumentType,
    ProcessingStatus,
    VerificationDecision,
)
from app.schemas.reasoning import (
    ClaimReasoningRequest,
    DocumentReasoningRequest,
    EvidenceDirectness,
    EvidenceStance,
    GroundedEvidenceLink,
    LLMReasoningProposal,
    ReasoningClassification,
    ReasoningContextBundle,
    ReasoningExplanation,
    ReasoningExplanationResponse,
    ReasoningListResponse,
    ReasoningRecordResponse,
    ReasoningRunRequest,
    ReasoningType,
)
from app.services.authority import order_abstention_reasons
from app.services.reasoning_confidence import evaluate_reasoning_confidence
from app.services.reasoning_context import BuiltReasoningInputs, build_reasoning_context

logger = get_logger(__name__)


def _ground_and_validate_evidence_links(
    inputs: BuiltReasoningInputs,
    llm_proposal: LLMReasoningProposal,
) -> tuple[list[GroundedEvidenceLink], list[str]]:
    """Ground every LLM citation against SQLite evidence records, preventing hallucinations."""
    context = inputs.context
    ev_ctx_by_id = {ev.evidence_id: ev for ev in context.evidence_items}
    contradicting_ctx_ids = {
        ev.evidence_id
        for ev in context.evidence_items
        if ev.stance_hint == EvidenceStance.CONTRADICTING
    }
    hallucination_warnings: list[str] = []
    grounded_by_key: dict[tuple[UUID, EvidenceStance], GroundedEvidenceLink] = {}

    def _register_grounded(
        ev_uuid: UUID,
        proposed_stance: EvidenceStance,
        proposed_directness: EvidenceDirectness,
        explanation: str,
    ) -> None:
        ev_orm = inputs.evidence_lookup.get(ev_uuid)
        ev_ctx = ev_ctx_by_id.get(ev_uuid)
        if ev_orm is None or ev_ctx is None:
            hallucination_warnings.append(
                f"Rejected ungrounded evidence citation {ev_uuid} not present in context."
            )
            return

        # Mandatory safety: injected/invalid provenance can NEVER act as support;
        # deterministic contradicting evidence can NEVER be suppressed or flipped to support.
        if ev_ctx.injection_flagged or not ev_ctx.provenance_valid:
            final_stance = EvidenceStance.INJECTED_REJECTED
        elif ev_uuid in contradicting_ctx_ids and proposed_stance == EvidenceStance.SUPPORTING:
            final_stance = EvidenceStance.CONTRADICTING
        else:
            final_stance = proposed_stance

        key = (ev_uuid, final_stance)
        if key not in grounded_by_key:
            grounded_by_key[key] = GroundedEvidenceLink(
                evidence_id=ev_uuid,
                document_id=ev_ctx.document_id,
                version_id=ev_ctx.version_id,
                document_filename=ev_ctx.document_filename,
                page_number=ev_orm.page_number or ev_ctx.page_number,
                clause_id=ev_ctx.clause_id,
                excerpt=ev_orm.evidence_text,
                stance=final_stance,
                directness=proposed_directness,
                relation_explanation=explanation.strip() or "Grounded persisted evidence.",
                provenance_valid=ev_ctx.provenance_valid,
                injection_flagged=ev_ctx.injection_flagged,
            )

    for rel in llm_proposal.evidence_relations:
        _register_grounded(
            rel.evidence_id,
            rel.stance,
            rel.directness,
            rel.relevance_explanation,
        )

    for ev_uuid in llm_proposal.supporting_evidence_ids:
        _register_grounded(
            ev_uuid,
            EvidenceStance.SUPPORTING,
            EvidenceDirectness.DIRECT,
            "Cited as supporting evidence.",
        )

    for ev_uuid in llm_proposal.contradicting_evidence_ids:
        _register_grounded(
            ev_uuid,
            EvidenceStance.CONTRADICTING,
            EvidenceDirectness.DIRECT,
            "Cited as contradicting evidence.",
        )

    # Ensure ALL contradicting & priority context evidence remains visible (never hidden).
    for ev_ctx in context.evidence_items:
        already_cited = any(ev_id == ev_ctx.evidence_id for ev_id, _ in grounded_by_key)
        if ev_ctx.evidence_id in contradicting_ctx_ids and (
            (ev_ctx.evidence_id, EvidenceStance.CONTRADICTING) not in grounded_by_key
        ):
            _register_grounded(
                ev_ctx.evidence_id,
                EvidenceStance.INJECTED_REJECTED
                if (ev_ctx.injection_flagged or not ev_ctx.provenance_valid)
                else EvidenceStance.CONTRADICTING,
                ev_ctx.directness_hint,
                "Deterministic comparison detected conflict involving this persisted evidence.",
            )
        elif not already_cited:
            _register_grounded(
                ev_ctx.evidence_id,
                ev_ctx.stance_hint,
                ev_ctx.directness_hint,
                "Retrieved persisted evidence from evaluated document scope.",
            )

    links = sorted(
        grounded_by_key.values(), key=lambda item: (item.stance.value, str(item.evidence_id))
    )
    return links, hallucination_warnings


def _apply_phase5_safety_policy(
    *,
    inputs: BuiltReasoningInputs,
    llm_proposal: LLMReasoningProposal,
    grounded_links: list[GroundedEvidenceLink],
    provider_fallback_used: bool,
) -> tuple[ReasoningClassification, bool, bool, bool, list[AbstentionReasonCode], list[str]]:
    """Merge LLM proposal with authoritative Phase 4 safety rules cleanly and fail-closed."""
    context: ReasoningContextBundle = inputs.context
    reasons_pool: list[AbstentionReasonCode] = list(context.deterministic_reason_codes)
    notes: list[str] = []

    # Add deterministic temporal/authority/provenance checks from fresh inputs so stale
    # verification_id inputs cannot bypass current SQLite state.
    if context.injection_detected:
        reasons_pool.append(AbstentionReasonCode.INJECTION_SUSPECTED)
    if any(not auth.is_resolved for auth in inputs.authority_results):
        for auth in inputs.authority_results:
            if not auth.is_resolved:
                reasons_pool.extend(
                    auth.abstention_reasons or [AbstentionReasonCode.AUTHORITY_UNKNOWN]
                )
    has_flagged_amendment = any(not am.is_authoritative for am in context.amendments)
    policy_resolved_cleanly = (
        context.deterministic_decision
        in {VerificationDecision.VERIFIED, VerificationDecision.CONTRADICTED}
        and not context.deterministic_reason_codes
        and not has_flagged_amendment
        and (
            any(item.get("resolved") is True for item in context.temporal_summaries)
            or any(not c.is_superseded for c in context.claims)
        )
    )

    if context.as_of_date is None:
        reasons_pool.append(AbstentionReasonCode.DATE_UNRESOLVED)
    for claim in context.claims:
        if claim.is_superseded and not policy_resolved_cleanly:
            reasons_pool.append(AbstentionReasonCode.LINEAGE_UNKNOWN)
        elif (
            claim.is_temporally_active is False
            and not claim.is_superseded
            and not policy_resolved_cleanly
        ):
            reasons_pool.append(AbstentionReasonCode.DATE_UNRESOLVED)
    for am in context.amendments:
        if not am.is_authoritative:
            if any(f.value in {"TARGET_UNRESOLVED", "SCOPE_VAGUE"} for f in am.flags):
                reasons_pool.append(AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS)
            elif any(f.value == "DATE_MISSING" for f in am.flags):
                reasons_pool.append(AbstentionReasonCode.DATE_UNRESOLVED)
            elif any(f.value == "AUTHORITY_UNLINKED" for f in am.flags):
                reasons_pool.append(AbstentionReasonCode.AUTHORITY_UNKNOWN)
            elif any(f.value == "CONFLICTING_SAME_DATE" for f in am.flags):
                reasons_pool.append(AbstentionReasonCode.CRITICAL_CONFLICT_UNRESOLVED)
            else:
                reasons_pool.append(AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS)

    ordered_reasons, _ = order_abstention_reasons(reasons_pool)
    reason_set = set(ordered_reasons)

    clean_supporting = [
        link
        for link in grounded_links
        if link.stance == EvidenceStance.SUPPORTING
        and link.provenance_valid
        and not link.injection_flagged
    ]
    clean_contradicting = [
        link
        for link in grounded_links
        if link.stance == EvidenceStance.CONTRADICTING
        and link.provenance_valid
        and not link.injection_flagged
    ]
    has_superseded_or_amended = any(c.is_superseded for c in context.claims) or any(
        am.is_authoritative for am in context.amendments
    )
    has_amendment_doc = any(
        d.document_type == DocumentType.AMENDMENT.value for d in inputs.document_lookup.values()
    )
    has_flagged_amendment = any(not am.is_authoritative for am in context.amendments)
    has_partial_contradiction = any(
        c.comparison_type == ComparisonType.PARTIAL_CONTRADICTION for c in inputs.comparisons
    )
    has_direct_contradiction = any(
        c.comparison_type == ComparisonType.DIRECT_CONTRADICTION for c in inputs.comparisons
    )
    has_inactive_claim = any(c.is_temporally_active is False for c in context.claims)
    has_active_claim = any(c.is_temporally_active is True for c in context.claims)
    has_review_blocker = bool(
        {
            AbstentionReasonCode.MULTI_AUTHORITY_CONFLICT,
            AbstentionReasonCode.AUTHORITY_UNKNOWN,
            AbstentionReasonCode.CRITICAL_CONFLICT_UNRESOLVED,
            AbstentionReasonCode.LOW_EXTRACTION_QUALITY,
        }
        & reason_set
    )

    if context.injection_detected or AbstentionReasonCode.INJECTION_SUSPECTED in reason_set:
        final_classification = ReasoningClassification.REVIEW_REQUIRED
        review_required = True
        abstained = True
        notes.append("Safety gate forced REVIEW_REQUIRED due to prompt-injection detection.")
    elif AbstentionReasonCode.INVALID_CITATION in reason_set or (
        AbstentionReasonCode.NO_EVIDENCE in reason_set
    ):
        if (
            clean_contradicting
            and context.deterministic_decision == VerificationDecision.CONTRADICTED
        ):
            final_classification = ReasoningClassification.CONTRADICTED
            review_required = False
            abstained = False
        else:
            final_classification = (
                ReasoningClassification.REVIEW_REQUIRED
                if AbstentionReasonCode.INVALID_CITATION in reason_set
                else ReasoningClassification.INSUFFICIENT_EVIDENCE
            )
            review_required = context.deterministic_review_required or (
                final_classification == ReasoningClassification.REVIEW_REQUIRED
            )
            abstained = True
        notes.append("Safety gate blocked SUPPORTED due to missing or invalid evidence provenance.")
    elif (
        is_discretionary_ambiguous_context(context)
        and AbstentionReasonCode.INJECTION_SUSPECTED not in reason_set
        and AbstentionReasonCode.NO_EVIDENCE not in reason_set
        and AbstentionReasonCode.INVALID_CITATION not in reason_set
        and AbstentionReasonCode.MULTI_AUTHORITY_CONFLICT not in reason_set
    ):
        final_classification = ReasoningClassification.AMBIGUOUS
        review_required = True
        abstained = True
        notes.append("Discretionary non-numeric claim wording prevents deterministic conclusion.")
    elif (
        AbstentionReasonCode.DATE_UNRESOLVED in reason_set
        and (
            AbstentionReasonCode.UNCOVERED_MATERIAL_CLAIM in reason_set
            or AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS in reason_set
            or (has_amendment_doc and not has_superseded_or_amended)
        )
        and (
            has_flagged_amendment
            or has_amendment_doc
            or AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS in reason_set
        )
        and not has_inactive_claim
    ):
        final_classification = ReasoningClassification.REVIEW_REQUIRED
        review_required = True
        abstained = True
        notes.append(
            "Safety gate escalated to human review due to incomplete amendment metadata "
            "and uncovered claims."
        )
    elif (
        AbstentionReasonCode.DATE_UNRESOLVED in reason_set
        or AbstentionReasonCode.LINEAGE_UNKNOWN in reason_set
        or (not policy_resolved_cleanly and has_inactive_claim)
    ) and (
        (
            has_inactive_claim
            and not (
                has_active_claim
                and has_review_blocker
                and (has_direct_contradiction or clean_contradicting or len(context.documents) >= 3)
            )
        )
        or not has_review_blocker
    ):
        final_classification = (
            ReasoningClassification.AMENDMENT_AFFECTED
            if (
                has_superseded_or_amended and AbstentionReasonCode.DATE_UNRESOLVED not in reason_set
            )
            else ReasoningClassification.TEMPORALLY_INVALID
        )
        if (
            any(c.is_superseded for c in context.claims)
            and AbstentionReasonCode.DATE_UNRESOLVED not in reason_set
        ):
            final_classification = ReasoningClassification.AMENDMENT_AFFECTED
        review_required = True
        abstained = True
        notes.append("Safety gate blocked SUPPORTED due to unresolved/invalid temporal status.")
    elif has_review_blocker:
        final_classification = ReasoningClassification.REVIEW_REQUIRED
        review_required = True
        abstained = True
        notes.append(
            "Safety gate escalated to human review due to unresolved authority, conflict, "
            "or degraded extraction quality."
        )
    elif AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS in reason_set or has_flagged_amendment:
        final_classification = ReasoningClassification.AMENDMENT_AFFECTED
        review_required = True
        abstained = True
        notes.append("Safety gate withheld verification due to ambiguous/unresolved amendment.")
    elif AbstentionReasonCode.UNCOVERED_MATERIAL_CLAIM in reason_set:
        final_classification = ReasoningClassification.INSUFFICIENT_EVIDENCE
        review_required = context.deterministic_review_required
        abstained = True
        notes.append("No persisted evidence or claim in scope substantiates the queried topic.")
    elif context.deterministic_decision == VerificationDecision.CONTRADICTED and not reason_set:
        if has_partial_contradiction or (
            clean_supporting
            and clean_contradicting
            and llm_proposal.proposed_classification == ReasoningClassification.PARTIALLY_SUPPORTED
        ):
            final_classification = ReasoningClassification.PARTIALLY_SUPPORTED
            review_required = False
            abstained = False
            notes.append(
                "Authoritative partial contradiction verified with supporting and "
                "conflicting provenance."
            )
        else:
            final_classification = ReasoningClassification.CONTRADICTED
            review_required = False
            abstained = False
            if llm_proposal.proposed_classification != ReasoningClassification.CONTRADICTED:
                notes.append("Preserved authoritative deterministic CONTRADICTED outcome.")
    elif has_partial_contradiction or (clean_supporting and clean_contradicting):
        final_classification = (
            ReasoningClassification.PARTIALLY_SUPPORTED
            if has_partial_contradiction
            or llm_proposal.proposed_classification == ReasoningClassification.PARTIALLY_SUPPORTED
            else ReasoningClassification.CONTRADICTED
        )
        review_required = True
        abstained = True
        notes.append("Conflicting or partial evidence prevents unambiguous SUPPORTED status.")
    elif has_direct_contradiction or clean_contradicting:
        final_classification = ReasoningClassification.CONTRADICTED
        review_required = context.deterministic_review_required
        abstained = False
    elif reason_set or context.deterministic_decision != VerificationDecision.VERIFIED:
        final_classification = ReasoningClassification.AMBIGUOUS
        review_required = True
        abstained = True
        notes.append("Deterministic verification did not reach VERIFIED; abstaining cleanly.")
    elif not clean_supporting:
        final_classification = ReasoningClassification.INSUFFICIENT_EVIDENCE
        review_required = False
        abstained = True
        notes.append("No clean supporting evidence links substantiate SUPPORTED classification.")
    elif (
        provider_fallback_used
        and llm_proposal.proposed_classification == ReasoningClassification.INSUFFICIENT_EVIDENCE
    ):
        final_classification = ReasoningClassification.INSUFFICIENT_EVIDENCE
        review_required = llm_proposal.recommend_human_review
        abstained = True
    else:
        # Deterministic checks passed VERIFIED cleanly: permit SUPPORTED (or downward caution).
        if llm_proposal.recommend_abstain or llm_proposal.proposed_classification in {
            ReasoningClassification.INSUFFICIENT_EVIDENCE,
            ReasoningClassification.AMBIGUOUS,
            ReasoningClassification.PARTIALLY_SUPPORTED,
            ReasoningClassification.REVIEW_REQUIRED,
        }:
            final_classification = llm_proposal.proposed_classification
            review_required = llm_proposal.recommend_human_review
            abstained = (
                llm_proposal.recommend_abstain
                if final_classification == ReasoningClassification.PARTIALLY_SUPPORTED
                else True
            )
        elif has_same_topic_subgroup_divergence(context):
            final_classification = ReasoningClassification.PARTIALLY_SUPPORTED
            review_required = False
            abstained = False
            notes.append("Verified claims diverge across distinct policy subgroups or scopes.")
        elif (has_amendment_doc or any(am.is_authoritative for am in context.amendments)) and (
            has_superseded_or_amended
            and (
                policy_resolved_cleanly
                or llm_proposal.proposed_classification
                == ReasoningClassification.AMENDMENT_AFFECTED
            )
        ):
            final_classification = ReasoningClassification.AMENDMENT_AFFECTED
            review_required = False
            abstained = False
        else:
            final_classification = ReasoningClassification.SUPPORTED
            review_required = False
            abstained = False

    override_applied = (
        final_classification != llm_proposal.proposed_classification
        or (review_required and not llm_proposal.recommend_human_review)
        or (abstained and not llm_proposal.recommend_abstain)
    )
    return (
        final_classification,
        review_required,
        abstained,
        override_applied,
        ordered_reasons,
        notes,
    )


def _execute_reasoning_pipeline(
    db: Session,
    settings: Settings,
    *,
    query: str,
    document_ids: list[UUID] | None = None,
    claim_ids: list[UUID] | None = None,
    verification_id: UUID | None = None,
    as_of_date: date | None = None,
    entity: str | None = None,
    attribute: str | None = None,
    clause_id: str | None = None,
    token_budget: int | None = None,
    llm_client: LLMClientProtocol | None = None,
    prompt_version: str = REASONING_PROMPT_VERSION,
) -> ReasoningRecordResponse:
    inputs = build_reasoning_context(
        db,
        settings,
        query=query,
        document_ids=document_ids,
        claim_ids=claim_ids,
        verification_id=verification_id,
        as_of_date=as_of_date,
        entity=entity,
        attribute=attribute,
        clause_id=clause_id,
        token_budget=token_budget,
    )
    context = inputs.context
    client = llm_client or create_llm_client(settings)

    provider_fallback_used = False
    error_details: dict[str, Any] | None = None
    try:
        llm_proposal = client.reason_over_context(context, prompt_version=prompt_version)
    except (LLMClientError, PydanticValidationError, TimeoutError, ValueError) as exc:
        provider_fallback_used = True
        error_details = {
            "provider_fallback": True,
            "error_type": type(exc).__name__,
            "message": str(exc)[:300],
            "original_mode": client.mode.value,
        }
        logger.warning(
            "ai_reasoning_provider_fallback",
            error_type=type(exc).__name__,
            reasoning_type=context.reasoning_type.value,
        )
        llm_proposal = DeterministicLLMClient().reason_over_context(
            context, prompt_version=prompt_version
        )

    grounded_links, hallucination_warnings = _ground_and_validate_evidence_links(
        inputs, llm_proposal
    )

    (
        final_classification,
        final_review_required,
        final_abstained,
        override_applied,
        ordered_reasons,
        safety_notes,
    ) = _apply_phase5_safety_policy(
        inputs=inputs,
        llm_proposal=llm_proposal,
        grounded_links=grounded_links,
        provider_fallback_used=provider_fallback_used,
    )

    confidence_breakdown = evaluate_reasoning_confidence(
        context=context,
        evidence_quality=inputs.evidence_quality,
        verified_links=grounded_links,
        llm_proposal=llm_proposal,
        final_classification=final_classification,
        safety_override_applied=override_applied,
        provider_fallback_used=provider_fallback_used,
    )

    supporting_links = [
        link
        for link in grounded_links
        if link.stance == EvidenceStance.SUPPORTING
        and link.provenance_valid
        and not link.injection_flagged
    ]
    contradicting_links = [
        link
        for link in grounded_links
        if link.stance == EvidenceStance.CONTRADICTING
        and link.provenance_valid
        and not link.injection_flagged
    ]

    relevant_docs = sorted({doc.filename for doc in inputs.document_lookup.values()})
    relevant_clauses = sorted(
        {
            *(f"Clause {c.clause_id}" for c in context.claims if c.clause_id),
            *(f"Clause {ev.clause_id}" for ev in context.evidence_items if ev.clause_id),
            *(f"Clause {am.target_clause}" for am in context.amendments if am.target_clause),
        }
    )

    limitations = list(
        dict.fromkeys([*llm_proposal.limitations, *hallucination_warnings, *safety_notes])
    )
    if context.truncated_evidence_count > 0:
        trunc_note = (
            f"{context.truncated_evidence_count} lower-ranked evidence record(s) omitted "
            f"to stay within {context.token_budget}-token context budget."
        )
        if trunc_note not in limitations:
            limitations.append(trunc_note)

    missing_info = list(dict.fromkeys(llm_proposal.missing_information))
    if not supporting_links and "No clean supporting evidence records cited." not in missing_info:
        if final_classification in {
            ReasoningClassification.INSUFFICIENT_EVIDENCE,
            ReasoningClassification.REVIEW_REQUIRED,
        }:
            missing_info.append("No clean supporting evidence records substantiate the claim.")

    recommended_interp = llm_proposal.recommended_interpretation
    if override_applied or provider_fallback_used:
        recommended_interp = (
            f"[{final_classification.value}] Deterministic verdict "
            f"{context.deterministic_decision.value}. {llm_proposal.recommended_interpretation}"
        )

    explanation_obj = ReasoningExplanation(
        evaluated_claim_or_query=query,
        reasoning_summary=llm_proposal.summary,
        semantic_interpretation=llm_proposal.semantic_interpretation,
        supporting_evidence=supporting_links,
        contradicting_evidence=contradicting_links,
        relevant_documents=relevant_docs,
        relevant_clauses=relevant_clauses,
        temporal_interpretation=llm_proposal.temporal_assessment,
        authority_considerations=llm_proposal.authority_assessment,
        missing_information=missing_info,
        ambiguities_and_conflicts=list(dict.fromkeys(llm_proposal.ambiguities_or_conflicts)),
        identified_limitations=limitations,
        confidence=confidence_breakdown,
        evidence_quality=inputs.evidence_quality,
        recommended_interpretation=recommended_interp,
        review_required=final_review_required,
        abstained=final_abstained,
    )

    reasoning_id = str(uuid4())
    primary_claim_id = str(claim_ids[0]) if claim_ids else None
    verification_id_str = str(inputs.verification_record.verification_id)
    comparison_types = list(
        dict.fromkeys(cmp_item.comparison_type.value for cmp_item in inputs.comparisons)
    )

    orm_record = AIReasoningRecord(
        reasoning_id=reasoning_id,
        verification_id=verification_id_str,
        primary_claim_id=primary_claim_id,
        query=query,
        reasoning_type=context.reasoning_type.value,
        as_of_date=context.as_of_date,
        status=ProcessingStatus.COMPLETED.value,
        classification=final_classification.value,
        deterministic_decision=context.deterministic_decision.value,
        primary_abstention_reason=ordered_reasons[0].value if ordered_reasons else None,
        reason_codes=[code.value for code in ordered_reasons],
        review_required=final_review_required,
        abstained=final_abstained,
        injection_flagged=context.injection_detected,
        safety_override_applied=override_applied,
        ai_confidence=confidence_breakdown.ai_confidence,
        execution_mode=client.mode.value,
        model_name=getattr(client, "model_name", settings.LLM_MODEL),
        prompt_version=prompt_version,
        token_budget_used=context.tokens_used,
        document_ids=[str(did) for did in context.document_ids],
        version_snapshot=context.version_snapshot,
        structured_result={
            "claim_ids": [str(cid) for cid in inputs.claim_lookup],
            "classification": final_classification.value,
            "deterministic_decision": context.deterministic_decision.value,
            "semantic_interpretation": llm_proposal.semantic_interpretation.model_dump(mode="json"),
            "safety_override_applied": override_applied,
            "provider_fallback_used": provider_fallback_used,
        },
        explanation=explanation_obj.model_dump(mode="json"),
        evidence_references=[link.model_dump(mode="json") for link in grounded_links],
        comparison_types=comparison_types,
        error_details=error_details,
    )

    orm_links = [
        AIReasoningEvidenceLink(
            link_id=str(uuid4()),
            reasoning_id=reasoning_id,
            evidence_id=str(link.evidence_id),
            document_id=str(link.document_id),
            version_id=str(link.version_id),
            stance=link.stance.value,
            directness=link.directness.value,
            page_number=link.page_number,
            clause_id=link.clause_id,
            provenance_valid=link.provenance_valid,
            injection_flagged=link.injection_flagged,
            relation_explanation=link.relation_explanation,
        )
        for link in grounded_links
    ]

    persisted = create_reasoning_record(db, orm_record, evidence_links=orm_links)
    return to_reasoning_record_response(persisted)


def run_reasoning(
    db: Session,
    settings: Settings,
    request: ReasoningRunRequest,
    *,
    llm_client: LLMClientProtocol | None = None,
) -> ReasoningRecordResponse:
    """Run unified Phase 5 AI reasoning for a claim, document, or multi-document scope."""
    return _execute_reasoning_pipeline(
        db,
        settings,
        query=request.query,
        document_ids=request.document_ids,
        claim_ids=request.claim_ids,
        verification_id=request.verification_id,
        as_of_date=request.as_of_date,
        entity=request.entity,
        attribute=request.attribute,
        clause_id=request.clause_id,
        token_budget=request.token_budget,
        llm_client=llm_client,
    )


def run_claim_reasoning(
    db: Session,
    settings: Settings,
    claim_id: str,
    request: ClaimReasoningRequest | None = None,
    *,
    llm_client: LLMClientProtocol | None = None,
) -> ReasoningRecordResponse:
    """Run AI reasoning scoped to a persisted ExtractedClaim (with optional comparison docs)."""
    claim = get_claim_by_id(db, claim_id)
    if claim is None:
        raise NotFoundError("Claim not found.", details={"claim_id": claim_id})

    req = request or ClaimReasoningRequest()
    doc_ids = [UUID(claim.document_id)]
    for cmp_doc_id in req.compare_document_ids:
        if cmp_doc_id not in doc_ids:
            doc_ids.append(cmp_doc_id)

    effective_query = req.query or f"Evaluate claim: {claim.claim_text}"
    return _execute_reasoning_pipeline(
        db,
        settings,
        query=effective_query,
        document_ids=doc_ids,
        claim_ids=[UUID(claim.claim_id)],
        as_of_date=req.as_of_date,
        token_budget=req.token_budget,
        llm_client=llm_client,
    )


def run_document_reasoning(
    db: Session,
    settings: Settings,
    document_id: str,
    request: DocumentReasoningRequest | None = None,
    *,
    llm_client: LLMClientProtocol | None = None,
) -> ReasoningRecordResponse:
    """Run AI reasoning scoped to a persisted Document and its amendment lineage."""
    doc = get_document_by_id(db, document_id)
    if doc is None:
        raise NotFoundError("Document not found.", details={"document_id": document_id})

    req = request or DocumentReasoningRequest()
    effective_query = req.query or f"Analyze and verify document '{doc.filename}'"
    return _execute_reasoning_pipeline(
        db,
        settings,
        query=effective_query,
        document_ids=[UUID(doc.document_id)],
        as_of_date=req.as_of_date,
        entity=req.entity,
        attribute=req.attribute,
        clause_id=req.clause_id,
        token_budget=req.token_budget,
        llm_client=llm_client,
    )


def get_reasoning_detail(db: Session, reasoning_id: str) -> ReasoningRecordResponse:
    """Retrieve a persisted AIReasoningRecord by ID."""
    record = get_reasoning_by_id(db, reasoning_id)
    if record is None:
        raise NotFoundError(
            "AI reasoning record not found.",
            details={"reasoning_id": reasoning_id},
        )
    return to_reasoning_record_response(record)


def get_reasoning_explanation(db: Session, reasoning_id: str) -> ReasoningExplanationResponse:
    """Retrieve the grounded explanation and evidence links for a reasoning run."""
    detail = get_reasoning_detail(db, reasoning_id)
    return ReasoningExplanationResponse(
        reasoning_id=detail.reasoning_id,
        verification_id=detail.verification_id,
        reasoning_type=detail.reasoning_type,
        classification=detail.classification,
        deterministic_decision=detail.deterministic_decision,
        reason_codes=detail.reason_codes,
        review_required=detail.review_required,
        abstained=detail.abstained,
        explanation=detail.explanation,
        model_name=detail.model_name,
        prompt_version=detail.prompt_version,
        created_at=detail.created_at,
    )


def list_reasoning_history(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 20,
    reasoning_type: ReasoningType | None = None,
    document_id: str | None = None,
    claim_id: str | None = None,
    verification_id: str | None = None,
    classification: ReasoningClassification | None = None,
    decision: VerificationDecision | None = None,
    review_required: bool | None = None,
) -> ReasoningListResponse:
    """List paginated AI reasoning records with optional filters."""
    r_type = reasoning_type.value if reasoning_type is not None else None
    cls_val = classification.value if classification is not None else None
    dec_val = decision.value if decision is not None else None
    rows = list_reasoning_records(
        db,
        offset=offset,
        limit=limit,
        reasoning_type=r_type,
        document_id=document_id,
        claim_id=claim_id,
        verification_id=verification_id,
        classification=cls_val,
        decision=dec_val,
        review_required=review_required,
    )
    total = count_reasoning_records(
        db,
        reasoning_type=r_type,
        document_id=document_id,
        claim_id=claim_id,
        verification_id=verification_id,
        classification=cls_val,
        decision=dec_val,
        review_required=review_required,
    )
    return ReasoningListResponse(
        items=[to_reasoning_record_response(row) for row in rows],
        total=total,
        offset=offset,
        limit=limit,
    )


def list_claim_reasoning_history(
    db: Session,
    claim_id: str,
    *,
    offset: int = 0,
    limit: int = 20,
) -> ReasoningListResponse:
    """List paginated AI reasoning history associated with an extracted claim."""
    if get_claim_by_id(db, claim_id) is None:
        raise NotFoundError("Claim not found.", details={"claim_id": claim_id})
    return list_reasoning_history(db, offset=offset, limit=limit, claim_id=claim_id)


def list_document_reasoning_history(
    db: Session,
    document_id: str,
    *,
    offset: int = 0,
    limit: int = 20,
) -> ReasoningListResponse:
    """List paginated AI reasoning history associated with a document."""
    if get_document_by_id(db, document_id) is None:
        raise NotFoundError("Document not found.", details={"document_id": document_id})
    return list_reasoning_history(db, offset=offset, limit=limit, document_id=document_id)
