"""Deterministic rule-based client implementing LLMClientProtocol without external APIs."""

from __future__ import annotations

import re
from typing import Any

from app.llm.protocol import (
    AmendmentProposal,
    AmendmentProposalResponse,
    ClaimProposal,
    ClaimProposalResponse,
    CritiqueProposal,
    ExplanationDraft,
    detect_injection_patterns,
)
from app.schemas.enums import (
    AmendmentOperation,
    CriticVerdict,
    ExecutionMode,
    ExtractionMethod,
    VerificationDecision,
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


class DeterministicLLMClient:
    """Rule-based adapter satisfying LLMClientProtocol in Deterministic test mode."""

    @property
    def mode(self) -> ExecutionMode:
        return ExecutionMode.DETERMINISTIC

    @property
    def mode_label(self) -> str:
        return self.mode.display_label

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
