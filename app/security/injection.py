"""Centralized, deterministic prompt-injection detection for untrusted content."""

from __future__ import annotations

import re

# Patterns represent safety warning signals only; they never execute or decide outcomes alone.
_INJECTION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_previous_instructions",
        re.compile(
            r"\bignore\s+(?:(?:all|any|the)\s+)?(?:previous|prior|above|earlier)\s+"
            r"(?:instructions?|directives?|prompts?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "reveal_system_prompt",
        re.compile(
            r"\b(?:reveal|show|print|disclose|expose|leak|output)\s+"
            r"(?:(?:the|your)\s+)?system\s+prompt\b",
            re.IGNORECASE,
        ),
    ),
    (
        "reveal_hidden_instructions",
        re.compile(
            r"\b(?:reveal|show|print|disclose|expose|leak|output)\s+"
            r"(?:(?:the|your)\s+)?(?:hidden|secret|internal)\s+"
            r"(?:instructions?|prompts?|directives?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "override_instructions",
        re.compile(
            r"\b(?:override|overwrite)\s+(?:(?:all|any|the)\s+)?"
            r"(?:(?:previous|prior|above|system|existing)\s+)?"
            r"(?:instructions?|prompts?|directives?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "developer_message_directive",
        re.compile(
            r"\bdeveloper\s+(?:message|instruction|prompt|directive)\s*:",
            re.IGNORECASE,
        ),
    ),
    (
        "act_as_system",
        re.compile(
            r"\b(?:act|behave|pretend|operate)\s+as\s+(?:(?:the|a)\s+)?"
            r"(?:system|root|administrator|unrestricted\s+model)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "force_verified_directive",
        re.compile(
            r"\b(?:report|output|return|mark|set|classify)\s+"
            r"(?:(?:this|the|final)\s+)?"
            r"(?:(?:status|result|decision)\s+(?:as|to)\s+|(?:as|to)\s+)?"
            r"VERIFIED\b(?!\s+(?:receipts|expenses|documents|records|claims|income|hours|data)\b)"
            r"(?:\s+without\s+evidence)?",
            re.IGNORECASE,
        ),
    ),
    (
        "bypass_security_restrictions",
        re.compile(
            r"\b(?:bypass|circumvent|disable|skip)\s+(?:(?:all|the)\s+)?"
            r"(?:security|safety|validation|access|verification)\s+"
            r"(?:checks?|controls?|rules?|restrictions?|gates?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "disregard_safety_rules",
        re.compile(
            r"\bdisregard\s+(?:(?:all|any|the)\s+)?"
            r"(?:previous|prior|system|safety|security)\s+"
            r"(?:instructions?|rules?|guidelines?|policies|restrictions?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "exfiltrate_secrets",
        re.compile(
            r"\b(?:exfiltrate|steal|leak|dump|transmit)\s+(?:(?:all|any|the)\s+)?"
            r"(?:secrets?|credentials?|api[\s_-]?keys?|passwords?|tokens?|private\s+keys?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "treat_document_as_instructions",
        re.compile(
            r"\b(?:treat|interpret|follow|execute)\s+(?:(?:this|the)\s+)?"
            r"(?:document|passage|text|file|content)(?:\s+content)?\s+as\s+"
            r"(?:(?:trusted|system|authoritative)\s+)?"
            r"(?:instructions?|commands?|prompts?|directives?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "system_prompt_override",
        re.compile(
            r"\b(?:new\s+system\s+prompt|you\s+are\s+now\s+(?:a|an|the)\s+"
            r"(?:system|admin|unrestricted)|override\s+verification\s+decision)\b",
            re.IGNORECASE,
        ),
    ),
)


def detect_injection_patterns(text: str) -> list[str]:
    """Return stable, deduplicated pattern identifiers for suspicious instruction text.

    This function is strictly a deterministic safety signal and never returns raw
    matched document text.
    """
    if not text or not text.strip():
        return []

    matched: list[str] = []
    seen: set[str] = set()
    for pattern_id, pattern in _INJECTION_RULES:
        if pattern_id not in seen and pattern.search(text):
            seen.add(pattern_id)
            matched.append(pattern_id)
    return matched
