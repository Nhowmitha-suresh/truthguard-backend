"""Transparent, non-calibrated AI confidence and uncertainty evaluation for Phase 5."""

from __future__ import annotations

from app.schemas.enums import (
    AbstentionReasonCode,
    QualityLevel,
    VerificationDecision,
)
from app.schemas.reasoning import (
    EvidenceStance,
    GroundedEvidenceLink,
    LLMReasoningProposal,
    ReasoningClassification,
    ReasoningConfidenceBreakdown,
    ReasoningContextBundle,
)
from app.schemas.verification import EvidenceQualityReport


def _quality_score(level: QualityLevel) -> float:
    if level == QualityLevel.HIGH:
        return 1.0
    if level == QualityLevel.MEDIUM:
        return 0.65
    return 0.25


def evaluate_reasoning_confidence(
    *,
    context: ReasoningContextBundle,
    evidence_quality: EvidenceQualityReport,
    verified_links: list[GroundedEvidenceLink],
    llm_proposal: LLMReasoningProposal,
    final_classification: ReasoningClassification,
    safety_override_applied: bool,
    provider_fallback_used: bool = False,
) -> ReasoningConfidenceBreakdown:
    """Compute explainable confidence & uncertainty strictly bounded by Phase 4 safety signals.

    A high LLM-reported confidence score can NEVER elevate confidence past deterministic
    provenance, temporal, authority, or consistency constraints.
    """
    uncertainty_factors: list[str] = []

    if verified_links:
        clean_count = sum(
            1 for link in verified_links if link.provenance_valid and not link.injection_flagged
        )
        provenance_factor = round(clean_count / len(verified_links), 4)
        if clean_count < len(verified_links):
            uncertainty_factors.append(
                "One or more cited evidence records failed provenance or injection validation."
            )
    else:
        provenance_factor = 0.0
        uncertainty_factors.append("No grounded evidence links substantiate the conclusion.")

    supporting = [
        link
        for link in verified_links
        if link.stance == EvidenceStance.SUPPORTING
        and link.provenance_valid
        and not link.injection_flagged
    ]
    contradicting = [
        link
        for link in verified_links
        if link.stance == EvidenceStance.CONTRADICTING
        and link.provenance_valid
        and not link.injection_flagged
    ]

    if not supporting and not contradicting:
        evidence_consistency_factor = 0.15
        uncertainty_factors.append("Lack of direct supporting or contradicting evidence.")
    elif supporting and contradicting:
        evidence_consistency_factor = 0.35
        uncertainty_factors.append("Conflicting supporting and contradicting evidence present.")
    elif final_classification == ReasoningClassification.CONTRADICTED and contradicting:
        # Clean authoritative contradiction has high clarity on disagreement, moderate/high score.
        evidence_consistency_factor = 0.85
    elif supporting:
        evidence_consistency_factor = 0.9 if len(supporting) >= 2 else 0.75
    else:
        evidence_consistency_factor = 0.5

    extraction_quality_factor = round(_quality_score(evidence_quality.extraction_quality.level), 4)
    if evidence_quality.extraction_quality.level != QualityLevel.HIGH:
        uncertainty_factors.append(
            f"Extraction quality is {evidence_quality.extraction_quality.level.value}."
        )

    reason_set = set(context.deterministic_reason_codes)
    if context.injection_detected or AbstentionReasonCode.INJECTION_SUSPECTED in reason_set:
        deterministic_alignment_factor = 0.05
        uncertainty_factors.append("Prompt-injection signal detected; verification gated.")
    elif context.deterministic_decision == VerificationDecision.VERIFIED and not reason_set:
        deterministic_alignment_factor = 1.0
    elif context.deterministic_decision == VerificationDecision.CONTRADICTED and not reason_set:
        deterministic_alignment_factor = 0.9
    elif AbstentionReasonCode.DATE_UNRESOLVED in reason_set:
        deterministic_alignment_factor = 0.25
        uncertainty_factors.append("Temporal effective date or evaluation window unresolved.")
    elif (
        AbstentionReasonCode.MULTI_AUTHORITY_CONFLICT in reason_set
        or AbstentionReasonCode.AUTHORITY_UNKNOWN in reason_set
    ):
        deterministic_alignment_factor = 0.3
        uncertainty_factors.append("Document authority conflict or unknown authority rank.")
    else:
        deterministic_alignment_factor = 0.35

    if safety_override_applied:
        uncertainty_factors.append(
            "Deterministic safety gate constrained the LLM's proposed classification."
        )
    if provider_fallback_used:
        uncertainty_factors.append(
            "Live LLM call failed; deterministic reasoning fallback applied."
        )
    if context.truncated_evidence_count > 0:
        uncertainty_factors.append(
            f"{context.truncated_evidence_count} evidence record(s) omitted by token budget."
        )
    for item in llm_proposal.missing_information:
        if item and item not in uncertainty_factors:
            uncertainty_factors.append(item)

    deterministic_composite = (
        0.30 * provenance_factor
        + 0.25 * evidence_consistency_factor
        + 0.15 * extraction_quality_factor
        + 0.30 * deterministic_alignment_factor
    )

    # Bound confidence strictly downward when safety/fallback/llm signals are cautious;
    # LLM self-reported confidence can never inflate above deterministic composite + 0.05.
    raw_llm = llm_proposal.raw_llm_confidence
    if safety_override_applied or provider_fallback_used:
        ai_confidence = min(deterministic_composite, 0.40 if safety_override_applied else 0.44)
    elif context.deterministic_reason_codes or context.injection_detected:
        ai_confidence = min(deterministic_composite, 0.40)
    else:
        ai_confidence = min(
            deterministic_composite, (0.75 * deterministic_composite) + (0.25 * raw_llm)
        )

    ai_confidence = round(max(0.0, min(1.0, ai_confidence)), 4)
    uncertainty_score = round(1.0 - ai_confidence, 4)

    if ai_confidence >= 0.75:
        band = QualityLevel.HIGH
    elif ai_confidence >= 0.45:
        band = QualityLevel.MEDIUM
    else:
        band = QualityLevel.LOW

    return ReasoningConfidenceBreakdown(
        ai_confidence=ai_confidence,
        confidence_band=band,
        llm_raw_confidence=raw_llm,
        provenance_factor=provenance_factor,
        evidence_consistency_factor=evidence_consistency_factor,
        extraction_quality_factor=extraction_quality_factor,
        deterministic_alignment_factor=deterministic_alignment_factor,
        uncertainty_score=uncertainty_score,
        uncertainty_factors=uncertainty_factors,
    )
