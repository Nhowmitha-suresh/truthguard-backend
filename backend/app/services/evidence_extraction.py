"""Deterministic (and optional LLM-assisted) structured evidence extraction service."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.exceptions import LLMClientError
from app.llm.protocol import LLMClientProtocol
from app.logging_config import get_logger
from app.schemas.enums import EvidenceCategory, ExecutionMode, ExtractionMethod
from app.schemas.evidence import ExtractedEvidenceItem
from app.security.injection import detect_injection_patterns

logger = get_logger(__name__)


@dataclass(frozen=True)
class ChunkInput:
    """Minimal chunk input contract accepted by the evidence extraction service."""

    chunk_id: str
    document_id: str
    version_id: str
    page_number: int | None
    char_start: int
    char_end: int
    text: str
    clause_id: str | None = None


@dataclass(frozen=True)
class _CategoryRule:
    category: EvidenceCategory
    patterns: tuple[re.Pattern[str], ...]


_CATEGORY_RULES: tuple[_CategoryRule, ...] = (
    _CategoryRule(
        EvidenceCategory.AMENDMENT,
        (
            re.compile(r"\bamend(?:ment|s|ed)?\b", re.IGNORECASE),
            re.compile(
                r"\b(?:hereby\s+)?(?:amends?|modifies?|replaces?|supersedes?|repeals?|revokes?)\b",
                re.IGNORECASE,
            ),
            re.compile(
                r"\b(?:is|are|hereby)\s+(?:amended|modified|replaced|superseded|repealed|revoked)\b",
                re.IGNORECASE,
            ),
            re.compile(r"\bmodified\s+and\s+restated\b", re.IGNORECASE),
            re.compile(
                r"\b(?:changes?|amended|modified|increases?|increased|decreases?|decreased|"
                r"reduces?|reduced|extends?|extended|raises?|raised|lowers?|lowered)"
                r"\s+from\b.+\bto\b",
                re.IGNORECASE,
            ),
            re.compile(r"\breplaces?\s+(?:clause|section|article|[\w.-]+)\b", re.IGNORECASE),
            re.compile(r"\baddendum\b", re.IGNORECASE),
        ),
    ),
    _CategoryRule(
        EvidenceCategory.EFFECTIVE_DATE,
        (
            re.compile(r"\beffective\s+date\b", re.IGNORECASE),
            re.compile(r"\beffective\s*:", re.IGNORECASE),
            re.compile(r"\beffective\s+(?:from|as\s+of|on)\b", re.IGNORECASE),
            re.compile(r"\bwith\s+effect\s+from\b", re.IGNORECASE),
            re.compile(r"\btakes?\s+effect\s+(?:on|from)\b", re.IGNORECASE),
            re.compile(r"\bvalid\s+(?:from|until|through)\b", re.IGNORECASE),
            re.compile(r"\bexecution\s+date\b", re.IGNORECASE),
        ),
    ),
    _CategoryRule(
        EvidenceCategory.EXCEPTION_EXCLUSION,
        (
            re.compile(
                r"\b(?:except|exception|excluding|excluded|unless|exemption)\b",
                re.IGNORECASE,
            ),
            re.compile(r"\bnotwithstanding\b", re.IGNORECASE),
            re.compile(r"\bshall\s+not\s+apply\b", re.IGNORECASE),
            re.compile(r"\bdoes\s+not\s+(?:apply|waive)\b", re.IGNORECASE),
            re.compile(r"\bmay\s+approve\b|\blimited\s+pilot\b|\bextended\s+by\b", re.IGNORECASE),
            re.compile(r"\bsubject\s+to\b", re.IGNORECASE),
        ),
    ),
    _CategoryRule(
        EvidenceCategory.CONTRACTUAL_OBLIGATION,
        (
            re.compile(r"\b(?:shall|must)\b", re.IGNORECASE),
            re.compile(
                r"\b(?:prohibited|forbidden|banned|disallowed|not\s+(?:permitted|allowed)|may\s+not|cannot)\b",
                re.IGNORECASE,
            ),
            re.compile(r"\bagrees?\s+to\b|\bit\s+is\s+agreed\b", re.IGNORECASE),
            re.compile(r"\bindemnif(?:y|ication)\b", re.IGNORECASE),
            re.compile(r"\bgoverning\s+law\b", re.IGNORECASE),
            re.compile(r"\bobligat(?:ed|ion)\b", re.IGNORECASE),
            re.compile(r"\bparty\s+of\s+the\b", re.IGNORECASE),
            re.compile(r"\badhere\s+to\b|\bobserve\s+(?:a|an|the)\b", re.IGNORECASE),
            re.compile(
                r"\b(?:payment\s+period|termination\s+notice|notice\s+period|window\s+of|"
                r"(?:claim|submission)\s+deadline|within\s+\d+\s+(?:calendar\s+|working\s+)?days?|"
                r"\bsla\b|\bresponse\s+(?:time|sla|window)\b)\b",
                re.IGNORECASE,
            ),
            re.compile(
                r"\b\d+(?:\.\d+)?\s*(?:hours?|minutes?|business\s+days?|calendar\s+days?|working\s+days?)\b",
                re.IGNORECASE,
            ),
        ),
    ),
    _CategoryRule(
        EvidenceCategory.COMPLIANCE_REQUIREMENT,
        (
            re.compile(r"\bcompliance\b", re.IGNORECASE),
            re.compile(r"\bregulatory\b", re.IGNORECASE),
            re.compile(r"\bregulation\s+\d+", re.IGNORECASE),
            re.compile(r"\baudit\b", re.IGNORECASE),
            re.compile(r"\bmandatory\b|\bbinding\b", re.IGNORECASE),
            re.compile(r"\bstatutory\b|\bretention\s+(?:duration|period)\b", re.IGNORECASE),
            re.compile(r"\bsecurity\s+training\b", re.IGNORECASE),
        ),
    ),
    _CategoryRule(
        EvidenceCategory.FINANCIAL_STATEMENT,
        (
            re.compile(r"[$€£₹]\s*\d+", re.IGNORECASE),
            re.compile(
                r"\b\d+(?:\.\d+)?\s*(?:USD|EUR|GBP|INR)\b|\b(?:USD|EUR|GBP|INR)\s+\d+",
                re.IGNORECASE,
            ),
            re.compile(
                r"\b(?:reimbursement|reimbursable|expense|salary|payroll|budget|invoice|fee|"
                r"compensation|meal\s+cap|meal\s+allowance|daily\s+allowance|hotel\s+limit|"
                r"hotel\s+cap|transport\s+cap|per\s+diem|per\s+night)\b",
                re.IGNORECASE,
            ),
        ),
    ),
    _CategoryRule(
        EvidenceCategory.EMPLOYEE_INFORMATION,
        (
            re.compile(
                r"\b(?:employee|personnel|staff|contractor|workers?)(?:s)?\b",
                re.IGNORECASE,
            ),
            re.compile(r"\b(?:annual|sick|parental|maternity)\s+leave\b", re.IGNORECASE),
            re.compile(r"\bremote\s+work\b", re.IGNORECASE),
            re.compile(r"\bentitled\s+to\b", re.IGNORECASE),
            re.compile(r"\bdate\s+of\s+(?:hire|joining)\b", re.IGNORECASE),
        ),
    ),
    _CategoryRule(
        EvidenceCategory.SUPPORTING_EVIDENCE,
        (
            re.compile(r"\bsupporting\s+evidence\b", re.IGNORECASE),
            re.compile(r"\bproof\s+of\b", re.IGNORECASE),
            re.compile(r"\bcertificate\s+of\b", re.IGNORECASE),
            re.compile(r"\breceipt\b", re.IGNORECASE),
            re.compile(r"\battachment\b", re.IGNORECASE),
        ),
    ),
    _CategoryRule(
        EvidenceCategory.POLICY_STATEMENT,
        (
            re.compile(r"\bpolicy\b", re.IGNORECASE),
            re.compile(r"\b(?:clause|section|article)\s+\d+", re.IGNORECASE),
            re.compile(
                r"\bprocedure\b|\bguideline\b|\bstandard\s+terms\b|\bgoverned\s+by\b|"
                r"\bapproval\b|\bbusiness[- ]class\b|\beconomy[- ]class\b|\ballowance\b",
                re.IGNORECASE,
            ),
            re.compile(
                r"\|\s*\d+\s*(?:days?|weeks?|months?|years?|hours?|USD|EUR|GBP|INR|%)",
                re.IGNORECASE,
            ),
        ),
    ),
)

_BOILERPLATE_BANNER_RE = re.compile(
    r"^(?:[=\-| ]+|.*FICTIONAL\s+SYNTHETIC\s+BENCHMARK.*|"
    r"TRUTHGUARD\s+SYNTHETIC\s+TEST\s+CORPUS.*|Synthetic\s+test\s+data\b.*|"
    r"Document\s+Reference\s*:.*|Organization\s*:.*|Jurisdiction\s*:.*|"
    r"Authorized\s+Fictional\s+Signatory\s*:.*|.*\bPage\s+\d+$|"
    r"(?:Company|Corporate)\s+policy\.\s*Policy\s+(?:statement|scope)\b.*)$",
    re.IGNORECASE,
)


def _is_boilerplate_span(span_text: str) -> bool:
    """Reject non-substantive header/footer banners unless they encode rules or dates."""
    stripped = span_text.strip()
    if len(stripped) < 8:
        return True
    if _BOILERPLATE_BANNER_RE.match(stripped):
        return True
    return False


_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_ABBREV_ENDING_RE = re.compile(
    r"\b(?:Ltd|Inc|Corp|PLC|LLC|Co|No|Dr|Mr|Mrs|Ms|St|Ref|vs|e\.g|i\.e|"
    r"Sec|Art|Par|Fig|Approx|Jan|Feb|Mar|Apr|Aug|Sept|Sep|Oct|Nov|Dec)\.$",
    re.IGNORECASE,
)


def validate_evidence_span(
    chunk_text: str,
    evidence_text: str,
    chunk_char_start: int,
    start_offset: int | None,
    end_offset: int | None,
) -> bool:
    """Deterministically verify that evidence_text exists verbatim at the recorded offsets."""
    if not chunk_text or not evidence_text:
        return False
    if evidence_text not in chunk_text:
        return False
    if start_offset is None or end_offset is None:
        return True
    local_start = start_offset - chunk_char_start
    local_end = end_offset - chunk_char_start
    if local_start < 0 or local_end > len(chunk_text) or local_end <= local_start:
        return False
    return chunk_text[local_start:local_end] == evidence_text


def _classify_span(span_text: str) -> tuple[EvidenceCategory, float] | None:
    """Assign the best-matching deterministic category and rule confidence."""
    best_category: EvidenceCategory | None = None
    best_hits = 0

    for rule in _CATEGORY_RULES:
        hits = sum(1 for pattern in rule.patterns if pattern.search(span_text))
        if hits > best_hits:
            best_hits = hits
            best_category = rule.category

    if best_category is None or best_hits == 0:
        return None

    confidence = min(0.95, 0.70 + (best_hits - 1) * 0.08)
    return best_category, round(confidence, 4)


def _iter_sentence_spans(text: str) -> list[tuple[int, int, str]]:
    """Split text into trimmed spans while preserving exact local character offsets."""
    spans: list[tuple[int, int, str]] = []
    cursor = 0
    for match in _SENTENCE_SPLIT_RE.finditer(text):
        # Do not break a sentence on corporate/legal abbreviations like "Ltd." or "No."
        if "\n" not in match.group(0) and _ABBREV_ENDING_RE.search(text[: match.start()]):
            continue
        raw_segment = text[cursor : match.start()]
        stripped = raw_segment.strip()
        if stripped:
            leading = len(raw_segment) - len(raw_segment.lstrip())
            local_start = cursor + leading
            local_end = local_start + len(stripped)
            spans.append((local_start, local_end, stripped))
        cursor = match.end()

    if cursor < len(text):
        raw_segment = text[cursor:]
        stripped = raw_segment.strip()
        if stripped:
            leading = len(raw_segment) - len(raw_segment.lstrip())
            local_start = cursor + leading
            local_end = local_start + len(stripped)
            spans.append((local_start, local_end, stripped))

    return spans


def _map_attribute_to_category(attribute: str) -> EvidenceCategory:
    lower = attribute.lower()
    if "amend" in lower:
        return EvidenceCategory.AMENDMENT
    if "date" in lower:
        return EvidenceCategory.EFFECTIVE_DATE
    if "exception" in lower or "exclus" in lower:
        return EvidenceCategory.EXCEPTION_EXCLUSION
    if "contract" in lower or "oblig" in lower:
        return EvidenceCategory.CONTRACTUAL_OBLIGATION
    if "compliance" in lower or "regulat" in lower:
        return EvidenceCategory.COMPLIANCE_REQUIREMENT
    if "financ" in lower or "expense" in lower or "salary" in lower:
        return EvidenceCategory.FINANCIAL_STATEMENT
    if "leave" in lower or "employee" in lower or "remote" in lower:
        return EvidenceCategory.EMPLOYEE_INFORMATION
    return EvidenceCategory.POLICY_STATEMENT


def extract_evidence_from_chunk(
    chunk: ChunkInput | Any,
    *,
    llm_client: LLMClientProtocol | None = None,
) -> list[ExtractedEvidenceItem]:
    """Extract verbatim, categorized evidence items from a single chunk."""
    chunk_text = getattr(chunk, "text", "") or ""
    if not chunk_text.strip():
        return []

    document_id: str = chunk.document_id
    version_id: str = chunk.version_id
    chunk_id: str = chunk.chunk_id
    page_number: int | None = getattr(chunk, "page_number", None)
    chunk_char_start: int = getattr(chunk, "char_start", 0)
    clause_id: str | None = getattr(chunk, "clause_id", None)

    chunk_injection_patterns = detect_injection_patterns(chunk_text)
    chunk_injection_flagged = bool(chunk_injection_patterns)

    results: list[ExtractedEvidenceItem] = []
    seen_keys: set[tuple[str, EvidenceCategory, str]] = set()

    for local_start, local_end, span_text in _iter_sentence_spans(chunk_text):
        span_injection = detect_injection_patterns(span_text)
        if span_injection:
            # Never promote prompt-injection directives into extracted evidence.
            continue
        if _is_boilerplate_span(span_text):
            continue

        classification = _classify_span(span_text)
        if classification is None:
            continue

        category, confidence = classification
        abs_start = chunk_char_start + local_start
        abs_end = chunk_char_start + local_end

        if not validate_evidence_span(chunk_text, span_text, chunk_char_start, abs_start, abs_end):
            continue

        dedup_key = (chunk_id, category, span_text)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        metadata: dict[str, Any] = {}
        if clause_id:
            metadata["clause_id"] = clause_id
        if chunk_injection_flagged:
            metadata["source_chunk_injection_flagged"] = True
            metadata["source_chunk_injection_patterns"] = chunk_injection_patterns

        results.append(
            ExtractedEvidenceItem(
                document_id=document_id,
                version_id=version_id,
                chunk_id=chunk_id,
                evidence_text=span_text,
                evidence_category=category,
                page_number=page_number,
                start_offset=abs_start,
                end_offset=abs_end,
                extraction_method=ExtractionMethod.RULE_BASED,
                confidence_score=confidence,
                metadata=metadata,
            )
        )

    # Optional Live LLM augmentation; never called on injection-flagged chunks,
    # and every proposal is strictly validated as a verbatim substring.
    if (
        llm_client is not None
        and llm_client.mode == ExecutionMode.LIVE_LLM
        and not chunk_injection_flagged
    ):
        try:
            proposal_resp = llm_client.propose_claims(
                chunk_text,
                {
                    "document_id": document_id,
                    "version_id": version_id,
                    "chunk_id": chunk_id,
                    "page_number": page_number,
                },
            )
            for proposal in proposal_resp.proposals:
                supporting = proposal.supporting_text.strip()
                if not supporting or detect_injection_patterns(supporting):
                    continue
                idx = chunk_text.find(supporting)
                if idx == -1:
                    # Reject fabricated/non-verbatim LLM citations.
                    continue
                abs_start = chunk_char_start + idx
                abs_end = abs_start + len(supporting)
                if not validate_evidence_span(
                    chunk_text, supporting, chunk_char_start, abs_start, abs_end
                ):
                    continue
                category = _map_attribute_to_category(proposal.attribute)
                dedup_key = (chunk_id, category, supporting)
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                results.append(
                    ExtractedEvidenceItem(
                        document_id=document_id,
                        version_id=version_id,
                        chunk_id=chunk_id,
                        evidence_text=supporting,
                        evidence_category=category,
                        page_number=page_number,
                        start_offset=abs_start,
                        end_offset=abs_end,
                        extraction_method=ExtractionMethod.LLM_QWEN3,
                        confidence_score=proposal.confidence,
                        metadata={"clause_id": clause_id} if clause_id else {},
                    )
                )
        except LLMClientError as exc:
            logger.warning(
                "llm_evidence_extraction_fallback",
                chunk_id=chunk_id,
                error=exc.message,
            )

    return results


def extract_evidence_from_chunks(
    chunks: Sequence[ChunkInput | Any],
    *,
    llm_client: LLMClientProtocol | None = None,
) -> list[ExtractedEvidenceItem]:
    """Extract deduplicated, source-traceable evidence across multiple chunks."""
    collected: list[ExtractedEvidenceItem] = []
    global_seen: set[tuple[str, EvidenceCategory, str]] = set()

    for chunk in chunks:
        items = extract_evidence_from_chunk(chunk, llm_client=llm_client)
        for item in items:
            key = (item.chunk_id, item.evidence_category, item.evidence_text)
            if key not in global_seen:
                global_seen.add(key)
                collected.append(item)

    return collected
