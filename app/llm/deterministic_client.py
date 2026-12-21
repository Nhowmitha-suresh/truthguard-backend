"""Deterministic rule-based client implementing LLMClientProtocol without external APIs."""

from __future__ import annotations

import re
from typing import Any

from app.llm.prompts import REASONING_PROMPT_VERSION, get_reasoning_prompt_template
from app.llm.protocol import (
    AmendmentProposal,
    AmendmentProposalResponse,
    ChatCompletionResult,
    ClaimProposal,
    ClaimProposalResponse,
    CritiqueProposal,
    ExplanationDraft,
    detect_injection_patterns,
)
from app.schemas.enums import (
    AbstentionReasonCode,
    AmendmentOperation,
    ComparisonType,
    CriticVerdict,
    ExecutionMode,
    ExtractionMethod,
    VerificationDecision,
)
from app.schemas.reasoning import (
    EvidenceStance,
    LLMEvidenceRelation,
    LLMReasoningProposal,
    LLMSemanticClaimInterpretation,
    ReasoningClassification,
    ReasoningContextBundle,
)

_ENTITLEMENT_PATTERN = re.compile(
    r"(?P<subject>Employees?)\s+(?:are\s+)?(?:entitled\s+to|receive|get)\s+"
    r"(?P<value>\d+(?:\.\d+)?)\s+(?P<unit>days?(?:\s+per\s+\w+)?)",
    re.IGNORECASE,
)

_AMENDMENT_CHANGE_PATTERN = re.compile(
    r"(?:Clause|Section)\s+(?P<clause>\d+(?:\.\d+)*).*?"
    r"changes?\s+from\s+(?P<old>\d+(?:\.\d+)?)\s+to\s+(?P<new>\d+(?:\.\d+)?)\s*(?P<unit>days?)?",
    re.IGNORECASE | re.DOTALL,
)

_CONDITIONAL_RE = re.compile(
    r"\b(?:unless|except(?:\s+when|\s+for)?|provided\s+that|subject\s+to|only\s+if|only\s+when|"
    r"notwithstanding)\b([^.;\n]{0,80})",
    re.IGNORECASE,
)
_NEGATION_RE = re.compile(
    r"\b(?:must\s+not|shall\s+not|may\s+not|prohibited|not\s+eligible|not\s+permitted|"
    r"no\s+longer|revoked|repealed)\b",
    re.IGNORECASE,
)
_QUANTITY_RE = re.compile(
    r"(?:[$€£]\s*\d+(?:[.,]\d+)?|\b\d+(?:\.\d+)?\s*(?:%|percent|days?|weeks?|months?|years?|"
    r"hours?|usd|eur|gbp)(?:\s+per\s+\w+)?)",
    re.IGNORECASE,
)
_CLAUSE_REF_RE = re.compile(
    r"\b(?:Clause|Section|Article)\s+[A-Za-z]*\d+[A-Za-z0-9.]*",
    re.IGNORECASE,
)
_DISCRETIONARY_AMBIGUITY_RE = re.compile(
    r"\b(?:supervisory\s+discretion|reasonable\s+limits|from\s+time\s+to\s+time|"
    r"as\s+appropriate|determined\s+(?:periodically|by\s+\w+)|may\s+adjust|"
    r"subject\s+to\s+(?:management|discretionary)\s+approval)\b",
    re.IGNORECASE,
)


def is_discretionary_ambiguous_context(context: ReasoningContextBundle) -> bool:
    """Return True when substantive claims are non-numeric discretionary statements."""
    substantive = [
        c
        for c in context.claims
        if not (str(c.claim_type) == "DEADLINE" and c.subject.strip().lower() == "document")
    ]
    if not substantive:
        return False
    if any(c.normalized_value is not None or c.normalized_date is not None for c in substantive):
        return False
    return any(_DISCRETIONARY_AMBIGUITY_RE.search(c.claim_text or "") for c in substantive)


def has_same_topic_subgroup_divergence(context: ReasoningContextBundle) -> bool:
    """Detect differing values across distinct worker/scope subgroups on the same topic."""
    from app.services.claim_comparison import _ACTOR_GROUPS, _TOPIC_PATTERNS

    by_topic_vals: dict[str, set[str]] = {}
    by_topic_actors: dict[str, set[str]] = {}
    for claim in context.claims:
        if claim.is_superseded or claim.is_temporally_active is False:
            continue
        if claim.normalized_value is None:
            continue
        haystack = " ".join(
            part.lower()
            for part in (claim.subject, claim.predicate, claim.object_value, claim.claim_text)
            if part
        )
        matched_topic = None
        for topic, pattern in _TOPIC_PATTERNS:
            if pattern.search(haystack):
                matched_topic = topic
                break
        if matched_topic is None:
            continue
        by_topic_vals.setdefault(matched_topic, set()).add(
            f"{claim.normalized_value}|{claim.normalized_unit or ''}"
        )
        actor_haystack = f"{claim.subject} {claim.object_value}".lower()
        for actor_name, actor_pat in _ACTOR_GROUPS:
            if actor_pat.search(actor_haystack):
                by_topic_actors.setdefault(matched_topic, set()).add(actor_name)
    return any(
        len(vals) >= 2 and len(by_topic_actors.get(topic, set())) >= 2
        for topic, vals in by_topic_vals.items()
    )


class DeterministicLLMClient:
    """Rule-based adapter satisfying LLMClientProtocol in Deterministic test mode."""

    @property
    def mode(self) -> ExecutionMode:
        return ExecutionMode.DETERMINISTIC

    @property
    def mode_label(self) -> str:
        return self.mode.display_label

    @property
    def model_name(self) -> str:
        return "truthguard-deterministic-reasoner-v1"

    def propose_claims(self, passage_text: str, metadata: dict[str, Any]) -> ClaimProposalResponse:
        proposals: list[ClaimProposal] = []
        for sentence in re.split(r"(?<=[.!?])\s+", passage_text.strip()):
            match = _ENTITLEMENT_PATTERN.search(sentence)
            if match:
                lower = sentence.lower()
                attribute = "policy_entitlement"
                if "annual leave" in lower:
                    attribute = "annual_leave"
                elif "sick leave" in lower:
                    attribute = "sick_leave"
                elif "remote" in lower:
                    attribute = "remote_work"
                raw_val = match.group("value")
                value: int | float = int(raw_val) if raw_val.isdigit() else float(raw_val)
                proposals.append(
                    ClaimProposal(
                        subject=match.group("subject"),
                        predicate="entitled_to",
                        value=value,
                        unit=match.group("unit").strip(),
                        entity="Employee",
                        attribute=attribute,
                        supporting_text=sentence.strip(),
                        confidence=0.85,
                    )
                )
        return ClaimProposalResponse(
            execution_mode=self.mode,
            extraction_method=ExtractionMethod.RULE_BASED,
            proposals=proposals,
        )

    def propose_amendments(
        self, passage_text: str, metadata: dict[str, Any]
    ) -> AmendmentProposalResponse:
        proposals: list[AmendmentProposal] = []
        match = _AMENDMENT_CHANGE_PATTERN.search(passage_text)
        if match:
            old_raw, new_raw = match.group("old"), match.group("new")
            proposals.append(
                AmendmentProposal(
                    target_document_ref=str(metadata.get("target_document_ref", "")),
                    target_clause=match.group("clause"),
                    original_value=int(old_raw) if old_raw.isdigit() else float(old_raw),
                    new_value=int(new_raw) if new_raw.isdigit() else float(new_raw),
                    unit=match.group("unit"),
                    operation=AmendmentOperation.MODIFY,
                    scope="clause",
                    source_reference=match.group(0).strip(),
                    confidence=0.85,
                )
            )
        return AmendmentProposalResponse(
            execution_mode=self.mode,
            extraction_method=ExtractionMethod.RULE_BASED,
            proposals=proposals,
        )

    def critique_interpretation(
        self, query: str, passages: list[str], summary: dict[str, Any]
    ) -> CritiqueProposal:
        issues: list[str] = []
        for idx, passage in enumerate(passages):
            patterns = detect_injection_patterns(passage)
            if patterns:
                issues.append(f"Passage {idx} contains prompt-injection patterns: {patterns}")
        if not passages:
            issues.append("No passages retrieved to support query.")
            verdict = CriticVerdict.RE_RETRIEVE
        elif issues:
            verdict = CriticVerdict.ESCALATE
        else:
            verdict = CriticVerdict.ACCEPT
        return CritiqueProposal(
            execution_mode=self.mode,
            advisory_verdict=verdict,
            issues=issues,
            rationale="Deterministic rule-based critique completed.",
        )

    def generate_explanation(
        self,
        query: str,
        decision: VerificationDecision,
        verified_facts: dict[str, Any],
    ) -> ExplanationDraft:
        reasons = verified_facts.get("reason_codes", [])
        reason_text = f" Reason codes: {', '.join(reasons)}." if reasons else ""
        value = verified_facts.get("resolved_value")
        value_text = f" Effective value: {value}." if value is not None else ""
        explanation = (
            f"[{self.mode_label}] Query '{query}' resolved to {decision.value}."
            f"{value_text}{reason_text}"
        )
        return ExplanationDraft(
            execution_mode=self.mode,
            execution_mode_label=self.mode_label,
            explanation=explanation,
        )

    def reason_over_context(
        self,
        context: ReasoningContextBundle,
        *,
        prompt_version: str = REASONING_PROMPT_VERSION,
    ) -> LLMReasoningProposal:
        """Deterministically interpret claims, evidence stances, amendments, and safety gates."""
        get_reasoning_prompt_template(prompt_version)

        claim_texts = [c.claim_text for c in context.claims]
        clean_texts = [
            ev.evidence_text
            for ev in context.evidence_items
            if ev.provenance_valid and not ev.injection_flagged
        ]
        all_texts = claim_texts + clean_texts

        # Semantic feature extraction (modality, conditions, negations, quantities, clauses)
        conditions: list[str] = []
        quantitative_terms: list[str] = []
        clause_refs: list[str] = []
        negation_detected = False

        for text in all_texts:
            if _NEGATION_RE.search(text):
                negation_detected = True
            for cond in _CONDITIONAL_RE.finditer(text):
                phrase = cond.group(0).strip()
                if phrase and phrase not in conditions:
                    conditions.append(phrase)
            for qty in _QUANTITY_RE.finditer(text):
                token = " ".join(qty.group(0).split())
                if token and token not in quantitative_terms:
                    quantitative_terms.append(token)
            for cl in _CLAUSE_REF_RE.finditer(text):
                ref = " ".join(cl.group(0).split())
                if ref and ref not in clause_refs:
                    clause_refs.append(ref)

        for claim in context.claims:
            if claim.clause_id:
                label = f"Clause {claim.clause_id}"
                if label not in clause_refs:
                    clause_refs.append(label)

        predicates = {c.predicate.lower() for c in context.claims}
        if "must_not" in predicates or negation_detected:
            modality = "prohibition"
        elif "must" in predicates:
            modality = "obligation"
        elif "may" in predicates:
            modality = "permission"
        elif "entitled_to" in predicates:
            modality = "entitlement"
        elif conditions:
            modality = "conditional"
        else:
            modality = "factual"

        paraphrases: list[str] = []
        for claim in context.claims[:5]:
            val_part = claim.normalized_value or claim.object_value
            unit_part = f" {claim.normalized_unit}" if claim.normalized_unit else ""
            paraphrases.append(f"{claim.subject} -> {claim.predicate}: {val_part}{unit_part}")

        core_meaning = (
            "; ".join(c.claim_text for c in context.claims[:2]) if context.claims else context.query
        )
        scope_parts = []
        if context.entity:
            scope_parts.append(f"entity={context.entity}")
        if context.attribute:
            scope_parts.append(f"attribute={context.attribute}")
        if context.as_of_date:
            scope_parts.append(f"as_of={context.as_of_date.isoformat()}")
        scope_desc = ", ".join(scope_parts) or "Evaluated across provided document/claim context."

        semantic = LLMSemanticClaimInterpretation(
            core_meaning=core_meaning,
            modality=modality,
            scope_and_applicability=scope_desc,
            conditions_or_exceptions=conditions[:6],
            negation_or_reversal_detected=negation_detected,
            quantitative_terms=quantitative_terms[:10],
            paraphrase_equivalences=paraphrases,
            clause_references=clause_refs[:10],
        )

        # Build traceable per-evidence relations
        evidence_relations: list[LLMEvidenceRelation] = []
        supporting_ids = []
        contradicting_ids = []
        for ev in context.evidence_items:
            if ev.injection_flagged or not ev.provenance_valid:
                stance = EvidenceStance.INJECTED_REJECTED
                rel_note = (
                    "Excluded from support due to prompt-injection flag or invalid provenance."
                )
            elif ev.stance_hint == EvidenceStance.CONTRADICTING:
                stance = EvidenceStance.CONTRADICTING
                contradicting_ids.append(ev.evidence_id)
                rel_note = "Evidence conflicts with another verified claim or evidence value."
            elif ev.stance_hint == EvidenceStance.AMENDMENT:
                stance = EvidenceStance.AMENDMENT
                rel_note = "Amendment/supersession record governing applicability or change."
            elif ev.stance_hint == EvidenceStance.SUPPORTING:
                stance = EvidenceStance.SUPPORTING
                supporting_ids.append(ev.evidence_id)
                rel_note = (
                    "Direct verified evidence supporting evaluated claim."
                    if ev.directness_hint.value == "DIRECT"
                    else "Indirect verified contextual support."
                )
            else:
                stance = EvidenceStance.CONTEXTUAL
                supporting_ids.append(ev.evidence_id)
                rel_note = "Contextual persisted evidence in evaluated document scope."

            evidence_relations.append(
                LLMEvidenceRelation(
                    evidence_id=ev.evidence_id,
                    stance=stance,
                    directness=ev.directness_hint,
                    relevance_explanation=rel_note,
                )
            )

        reason_codes = set(context.deterministic_reason_codes)
        has_contradiction = bool(contradicting_ids) or any(
            cmp_item.get("comparison_type")
            in {
                ComparisonType.DIRECT_CONTRADICTION.value,
                ComparisonType.PARTIAL_CONTRADICTION.value,
            }
            for cmp_item in context.comparison_summaries
        )
        has_partial_contradiction = any(
            cmp_item.get("comparison_type") == ComparisonType.PARTIAL_CONTRADICTION.value
            for cmp_item in context.comparison_summaries
        )
        has_authoritative_amendment = any(am.is_authoritative for am in context.amendments)
        has_flagged_amendment = any(not am.is_authoritative for am in context.amendments)
        has_superseded_claim = any(c.is_superseded for c in context.claims)

        missing_info: list[str] = []
        ambiguities: list[str] = []
        limitations: list[str] = []

        if context.truncated_evidence_count > 0:
            limitations.append(
                f"{context.truncated_evidence_count} lower-ranked evidence item(s) omitted "
                "due to context token budget."
            )
        if AbstentionReasonCode.NO_EVIDENCE in reason_codes or not context.evidence_items:
            missing_info.append("No valid non-injected evidence records substantiate the query.")
        if AbstentionReasonCode.DATE_UNRESOLVED in reason_codes:
            missing_info.append("Explicit effective date or evaluation date could not be resolved.")
        if AbstentionReasonCode.INCOMPLETE_REFERENCE in reason_codes:
            missing_info.append("Referenced target clause or external citation is incomplete.")
        if AbstentionReasonCode.MULTI_AUTHORITY_CONFLICT in reason_codes:
            ambiguities.append(
                "Equal-rank documents conflict without governing hierarchy override."
            )
        if AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS in reason_codes or has_flagged_amendment:
            ambiguities.append("One or more amendments have unresolved target, scope, or date.")
        if has_contradiction:
            ambiguities.append("Conflicting values or obligations identified across evidence.")

        policy_resolved_cleanly = (
            context.deterministic_decision
            in {VerificationDecision.VERIFIED, VerificationDecision.CONTRADICTED}
            and not reason_codes
            and not has_flagged_amendment
            and (
                any(item.get("resolved") is True for item in context.temporal_summaries)
                or any(not c.is_superseded for c in context.claims)
            )
        )

        if context.injection_detected or AbstentionReasonCode.INJECTION_SUSPECTED in reason_codes:
            classification = ReasoningClassification.REVIEW_REQUIRED
            recommend_abstain = True
            recommend_review = True
            raw_conf = 0.1
        elif AbstentionReasonCode.LOW_EXTRACTION_QUALITY in reason_codes:
            classification = ReasoningClassification.REVIEW_REQUIRED
            recommend_abstain = True
            recommend_review = True
            raw_conf = 0.25
        elif is_discretionary_ambiguous_context(context) and not has_contradiction:
            classification = ReasoningClassification.AMBIGUOUS
            recommend_abstain = True
            recommend_review = True
            raw_conf = 0.3
        elif (
            AbstentionReasonCode.NO_EVIDENCE in reason_codes
            or AbstentionReasonCode.UNCOVERED_MATERIAL_CLAIM in reason_codes
            or not supporting_ids
        ):
            if (
                has_contradiction
                and AbstentionReasonCode.UNCOVERED_MATERIAL_CLAIM not in reason_codes
            ):
                classification = ReasoningClassification.CONTRADICTED
            else:
                classification = ReasoningClassification.INSUFFICIENT_EVIDENCE
            recommend_abstain = True
            recommend_review = context.deterministic_review_required
            raw_conf = 0.2
        elif (
            AbstentionReasonCode.DATE_UNRESOLVED in reason_codes
            or AbstentionReasonCode.LINEAGE_UNKNOWN in reason_codes
            or (has_superseded_claim and not policy_resolved_cleanly)
        ):
            classification = (
                ReasoningClassification.AMENDMENT_AFFECTED
                if (has_authoritative_amendment or has_superseded_claim)
                else ReasoningClassification.TEMPORALLY_INVALID
            )
            recommend_abstain = True
            recommend_review = True
            raw_conf = 0.35
        elif context.deterministic_decision == VerificationDecision.CONTRADICTED:
            classification = (
                ReasoningClassification.PARTIALLY_SUPPORTED
                if has_partial_contradiction
                else ReasoningClassification.CONTRADICTED
            )
            recommend_abstain = False
            recommend_review = False
            raw_conf = 0.72 if has_partial_contradiction else 0.85
        elif context.deterministic_decision == VerificationDecision.HUMAN_REVIEW_REQUIRED:
            classification = ReasoningClassification.REVIEW_REQUIRED
            recommend_abstain = True
            recommend_review = True
            raw_conf = 0.35
        elif has_contradiction and has_partial_contradiction:
            classification = ReasoningClassification.PARTIALLY_SUPPORTED
            recommend_abstain = True
            recommend_review = True
            raw_conf = 0.55
        elif ambiguities or has_contradiction:
            classification = ReasoningClassification.AMBIGUOUS
            recommend_abstain = True
            recommend_review = True
            raw_conf = 0.45
        elif context.deterministic_decision == VerificationDecision.VERIFIED:
            if has_authoritative_amendment and has_superseded_claim:
                classification = ReasoningClassification.AMENDMENT_AFFECTED
            elif has_same_topic_subgroup_divergence(context):
                classification = ReasoningClassification.PARTIALLY_SUPPORTED
            else:
                classification = ReasoningClassification.SUPPORTED
            recommend_abstain = False
            recommend_review = False
            raw_conf = 0.85
        else:
            classification = ReasoningClassification.AMBIGUOUS
            recommend_abstain = True
            recommend_review = context.deterministic_review_required
            raw_conf = 0.4

        temporal_notes = [
            str(item.get("rationale", "")) for item in context.temporal_summaries if item
        ]
        authority_notes = [
            str(item.get("rationale", "")) for item in context.authority_summaries if item
        ]

        lead_excerpt = ""
        if supporting_ids:
            ev_by_id = {ev.evidence_id: ev for ev in context.evidence_items}
            q_words = {
                w
                for w in re.findall(r"[a-z0-9]+", (context.query or "").lower())
                if len(w) >= 3
            }
            ranked_ev = sorted(
                (ev_by_id[eid] for eid in supporting_ids if eid in ev_by_id),
                key=lambda ev: (
                    sum(1 for w in q_words if w in (ev.evidence_text or "").lower()),
                    ev.authority_rank,
                    getattr(ev.ranking_signals, "total_score", 0.0)
                    or getattr(ev.ranking_signals, "final_score", 0.0),
                ),
                reverse=True,
            )
            if ranked_ev:
                top_ev = ranked_ev[0]
                loc = top_ev.clause_id or f"p.{top_ev.page_number or 1}"
                lead_excerpt = (
                    f' Top evidence ({top_ev.document_filename}, {loc}): '
                    f'"{(top_ev.evidence_text or "")[:240]}"'
                )

        summary = (
            f"[{self.mode_label}] Evaluated {len(context.claims)} claim(s) across "
            f"{len(context.document_ids)} document(s) with {len(supporting_ids)} supporting and "
            f"{len(contradicting_ids)} contradicting evidence record(s); deterministic verdict "
            f"is {context.deterministic_decision.value}.{lead_excerpt}"
        )
        recommended_interpretation = (
            f"Deterministic outcome {context.deterministic_decision.value}; semantic status "
            f"{classification.value}."
        )

        return LLMReasoningProposal(
            proposed_classification=classification,
            summary=summary,
            semantic_interpretation=semantic,
            evidence_relations=evidence_relations,
            supporting_evidence_ids=supporting_ids,
            contradicting_evidence_ids=contradicting_ids,
            missing_information=missing_info,
            ambiguities_or_conflicts=ambiguities,
            limitations=limitations,
            temporal_assessment=" ".join(temporal_notes) or "Evaluated against persisted dates.",
            authority_assessment=" ".join(authority_notes)
            or "Evaluated under documented document-rank authority policy.",
            recommended_interpretation=recommended_interpretation,
            raw_llm_confidence=raw_conf,
            recommend_abstain=recommend_abstain,
            recommend_human_review=recommend_review,
        )

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        system_prompt: str | None = None,
    ) -> ChatCompletionResult:
        """Return an explicit deterministic-mode notice rather than faking live LLM chat."""
        last_user = ""
        for msg in reversed(messages):
            if msg.get("role") == "user" and str(msg.get("content", "")).strip():
                last_user = str(msg["content"]).strip()
                break
        return ChatCompletionResult(
            provider="deterministic",
            model=self.model_name,
            execution_mode=self.mode,
            execution_mode_label=self.mode_label,
            reply=(
                "[Deterministic Mode Active — Live LLM Disabled]\n"
                "TruthGuard is currently configured in rule-based deterministic mode rather than "
                "live Gemini inference, so free-form conversational generation is unavailable. "
                f"Received prompt: {last_user[:240]}"
            ),
            latency_ms=1,
        )
