"""LLM protocol and mode adapter exports."""

from app.llm.deterministic_client import DeterministicLLMClient
from app.llm.factory import create_llm_client
from app.llm.gemini_client import GeminiLLMClient
from app.llm.live_client import LiveQwenLLMClient
from app.llm.prompts import (
    REASONING_PROMPT_VERSION,
    build_reasoning_messages,
    estimate_token_count,
)
from app.llm.protocol import (
    UNTRUSTED_DATA_SYSTEM_GUARD,
    AmendmentProposal,
    AmendmentProposalResponse,
    ClaimProposal,
    ClaimProposalResponse,
    CritiqueProposal,
    ExplanationDraft,
    LLMClientProtocol,
    detect_injection_patterns,
    wrap_untrusted_passage,
)

__all__ = [
    "AmendmentProposal",
    "AmendmentProposalResponse",
    "ClaimProposal",
    "ClaimProposalResponse",
    "CritiqueProposal",
    "DeterministicLLMClient",
    "ExplanationDraft",
    "GeminiLLMClient",
    "LLMClientProtocol",
    "LiveQwenLLMClient",
    "REASONING_PROMPT_VERSION",
    "UNTRUSTED_DATA_SYSTEM_GUARD",
    "build_reasoning_messages",
    "create_llm_client",
    "detect_injection_patterns",
    "estimate_token_count",
    "wrap_untrusted_passage",
]
