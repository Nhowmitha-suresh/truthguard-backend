"""Policy-aware Knowledge Base retrieval and Gemini synthesis for TruthGuard chat."""

from __future__ import annotations

import re
import time
from datetime import UTC, date, datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models.claim import ExtractedClaim
from app.database.models.document import Document, DocumentVersion
from app.database.models.evidence import EvidenceRecord
from app.llm.factory import create_llm_client
from app.repositories.amendments import list_all_amendments
from app.repositories.claims import list_claims
from app.repositories.documents import get_document_chunks, list_documents_all
from app.repositories.evidence import list_evidence
from app.repositories.relationships import list_all_relationships
from app.schemas.enums import (
    DocumentType,
    ExecutionMode,
    GraphEdgeType,
    ProcessingStatus,
    VerificationDecision,
)
from app.schemas.llm import LLMChatMessage, LLMChatResponse
from app.schemas.temp_sessions import (
    TempSessionConflictItem,
    TempSessionSourceEvidenceItem,
)
from app.services.document_access import filter_graph_for_allowed_documents
from app.services.knowledge_graph import load_or_build_graph, to_graph_response
from app.services.policy_resolution import (
    active_override_docs_for_date,
    build_structured_policy_analysis,
    deduplicate_evidence_items,
    derive_answer_first_response,
    evaluate_provision_applicability,
    extract_query_policy_context,
    is_active_relevant_conflict,
)
from app.services.temporal_reasoning import resolve_document_effective_date
from app.services.vector_store import semantic_search_chunks

logger = structlog.get_logger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    {
        "the",
        "a",
        "an",
        "is",
        "are",
        "was",
        "were",
        "what",
        "which",
        "who",
        "whom",
        "where",
        "when",
        "why",
        "how",
        "do",
        "does",
        "did",
        "can",
        "could",
        "should",
        "would",
        "may",
        "might",
        "for",
        "of",
        "to",
        "in",
        "on",
        "at",
        "by",
        "with",
        "from",
        "as",
        "into",
        "about",
        "and",
        "or",
        "if",
        "then",
        "there",
        "any",
        "all",
        "this",
        "that",
        "these",
        "those",
        "be",
        "have",
        "has",
        "had",
        "tell",
        "me",
        "please",
        "our",
        "company",
        "corporate",
        "policy",
        "policies",
    }
)

_POLICY_TRIGGER_RE = re.compile(
    r"\b(?:"
    r"polic(?:y|ies)|amendment|supersed\w*|effective\s+date|clause|section|directive|handbook|"
    r"standard\s+operating|procedure|guideline|rule|rules|ratif\w*|draft|"
    r"work[- ]from[- ]home|wfh|remote\s+work|telecommut\w*|rto|return[- ]to[- ]office|hybrid|"
    r"travel|expense|hotel|lodging|meal|per\s+diem|reimburs\w*|flight|airfare|"
    r"allowance|stipend|cap|limit|maximum|minimum|budget|bonus|referral|probation|severance|"
    r"security\s+policy|password|mfa|multi[- ]factor|encryption|confidential\w*|ai\s+usage|"
    r"usb|flash\s+drive|corporate\s+laptop|company\s+laptop|device\s+security|"
    r"allowed|permitted|prohibited|forbidden|restricted|sabbatical|privilege\s+leave|l&d|"
    r"hr\b|leave|pto|vacation|sick\s+day|parental|compliance|contract|vendor|"
    r"sla|nda|audit|approval|exception|employee\s+record|"
    r"per\s+day|per\s+night|per\s+week|days?\s+a\s+week|days?\s+per\s+week"
    r")\b",
    re.IGNORECASE,
)

_GENERAL_ARCHITECTURE_RE = re.compile(
    r"\b(?:graph\s+rag|architecture\s+of\s+truthguard|semantic\s+search\s+and\s+keyword\s+search|"
    r"explain\s+your\s+role|simpler\s+terms)\b",
    re.IGNORECASE,
)

_CONDITIONAL_EXCEPTION_RE = re.compile(
    r"\b(?:exception|pilot|may\s+approve|only\s+if|only\s+where|provided\s+that|unless|"
    r"subject\s+to|emergency\s+zone|hospitalis\w*|audit|litigation\s+hold|extended\s+by|"
    r"accommodation|before\s+(?:completion\s+of\s+)?(?:the\s+)?full\s+financial\s+review|"
    r"ten\s+business\s+days|10\s+business\s+days)\b",
    re.IGNORECASE,
)

INSUFFICIENT_POLICY_MESSAGE = (
    "I could not find sufficient supporting evidence in the available policy documents. "
    "Please upload the relevant policy or check that it has been successfully processed."
)


_GENERAL_QUERY_VERB_RE = re.compile(
    r"\b(?:what|which|who|whom|when|where|why|how|compare|explain|summarize|list|show|"
    r"describe|does|do|did|is|are|was|were|can|could|must|should|according|mention\w*|state\w*)\b",
    re.IGNORECASE,
)


def is_policy_question(question: str, history: list[LLMChatMessage] | None = None) -> bool:
    """Detect whether the user prompt asks about organizational policies or compliance rules."""
    text = (question or "").strip()
    if not text:
        return False
    if _GENERAL_ARCHITECTURE_RE.search(text) and not _POLICY_TRIGGER_RE.search(text):
        return False
    if _POLICY_TRIGGER_RE.search(text):
        return True
    # Follow-up question inside an active policy thread (e.g. "What was the effective date?")
    if history and len(history) >= 2:
        prev_texts = " ".join(m.content for m in history[-3:-1])
        if _POLICY_TRIGGER_RE.search(prev_texts) and re.search(
            r"\b(?:it|that|this|those|previous|older|before|conflict|date|version|cite|source)\b",
            text,
            re.IGNORECASE,
        ):
            return True
    return False


def should_use_kb_retrieval(
    question: str,
    history: list[LLMChatMessage] | None = None,
    *,
    has_kb_docs: bool = False,
) -> bool:
    """Route policy queries AND domain-agnostic document questions through KB retrieval."""
    if is_policy_question(question, history):
        return True
    text = (question or "").strip()
    if not has_kb_docs or len(text) < 12:
        return False
    if _GENERAL_ARCHITECTURE_RE.search(text):
        return False
    return bool(_GENERAL_QUERY_VERB_RE.search(text))


def _tokenize_query(question: str) -> set[str]:
    return {
        tok
        for tok in _TOKEN_RE.findall(question.lower())
        if len(tok) >= 2 and tok not in _STOPWORDS
    }


def _score_text(tokens: set[str], text: str) -> int:
    if not tokens:
        return 0
    lowered = text.lower()
    return sum(1 for tok in tokens if tok in lowered)


def _select_diverse_evidence(
    items: list[TempSessionSourceEvidenceItem],
    *,
    limit: int = 10,
) -> list[TempSessionSourceEvidenceItem]:
    """Select evidence round-robin across documents first so multi-doc context is preserved."""
    if len(items) <= limit:
        return items
    by_doc: dict[str, list[TempSessionSourceEvidenceItem]] = {}
    doc_order: list[str] = []
    for item in items:
        if item.document_id not in by_doc:
            by_doc[item.document_id] = []
            doc_order.append(item.document_id)
        by_doc[item.document_id].append(item)

    selected: list[TempSessionSourceEvidenceItem] = []
    seen_ids: set[str] = set()
    round_idx = 0
    while len(selected) < limit:
        added_this_round = False
        for doc_id in doc_order:
            bucket = by_doc[doc_id]
            if round_idx < len(bucket):
                cand = bucket[round_idx]
                if cand.evidence_id not in seen_ids:
                    selected.append(cand)
                    seen_ids.add(cand.evidence_id)
                    added_this_round = True
                    if len(selected) >= limit:
                        break
        if not added_this_round:
            break
        round_idx += 1
    return selected


def _is_explicit_unknown_authority(doc: Document | None) -> bool:
    """Return True only when a document has explicit UNKNOWN/untrusted OCR authority markers."""
    if doc is None:
        return False
    meta = doc.document_metadata or {}
    if meta.get("authority_explicitly_unknown") or meta.get("ocr_noise_detected"):
        return True
    if "UNKNOWN" in (doc.classification_evidence_span or "").upper():
        return True
    if doc.document_type == DocumentType.UNKNOWN.value and meta.get("category_fallback") is False:
        return True
    return False


def answer_policy_question_from_kb(
    db: Session,
    settings: Settings,
    *,
    question: str,
    as_of_date: date | None = None,
    session_id: str | None = None,
    allowed_doc_ids: set[str] | None = None,
    selected_document_ids: list[str] | None = None,
) -> LLMChatResponse:
    """Retrieve verified policy evidence from the permanent KB and synthesize via Gemini."""
    started = time.perf_counter()
    target_date = as_of_date or date.today()
    mode = settings.execution_mode
    selected_ids_clean = list(dict.fromkeys(selected_document_ids or []))

    # Scope strictly to authorized permanent KB documents and the user's active temp session.
    perm_docs = list_documents_all(db, temporary_session_id=None, include_temporary=False)
    if allowed_doc_ids is not None:
        perm_docs = [d for d in perm_docs if d.document_id in allowed_doc_ids]
    temp_docs = list_documents_all(db, temporary_session_id=session_id) if session_id else []
    if selected_ids_clean:
        selected_set = set(selected_ids_clean)
        docs = [d for d in (perm_docs + temp_docs) if d.document_id in selected_set]
    else:
        docs = perm_docs + temp_docs

    completed_docs: list[Document] = [
        d for d in docs if d.status == ProcessingStatus.COMPLETED.value and not d.injection_flagged
    ]
    processing_docs = [
        d
        for d in docs
        if d.status in {ProcessingStatus.PENDING.value, ProcessingStatus.PROCESSING.value}
    ]

    if not completed_docs:
        abstention_msg = INSUFFICIENT_POLICY_MESSAGE
        if processing_docs:
            abstention_msg = (
                "Matching policy documents are still processing and have not completed extraction. "
                + INSUFFICIENT_POLICY_MESSAGE
            )
        return LLMChatResponse(
            reply=abstention_msg,
            provider="gemini" if mode is ExecutionMode.LIVE_LLM else "deterministic",
            model=(
                settings.active_llm_model
                if mode is ExecutionMode.LIVE_LLM
                else "rule-based-deterministic"
            ),
            execution_mode=mode.value,
            execution_mode_label=mode.display_label,
            is_deterministic=mode is ExecutionMode.DETERMINISTIC,
            latency_ms=max(1, int(round((time.perf_counter() - started) * 1000))),
            timestamp=datetime.now(UTC),
            mode_used="POLICY_KB_ABSTAINED",
            classification="INSUFFICIENT_EVIDENCE",
            abstention_reason="PROCESSING" if processing_docs else "NO_EVIDENCE",
            as_of_date=target_date,
            selected_document_ids=selected_ids_clean,
        )

    doc_map = {d.document_id: d for d in completed_docs}
    doc_ids = set(doc_map.keys())
    doc_eff_map: dict[str, date | None] = {}
    for d in completed_docs:
        eff_date, _flags = resolve_document_effective_date(db, d)
        doc_eff_map[d.document_id] = eff_date or d.effective_date

    ev_rows: list[EvidenceRecord] = []
    claim_rows: list[ExtractedClaim] = []
    chunk_fallback_items: list[tuple[Document, Any]] = []
    for d in completed_docs:
        doc_evs = [
            ev
            for ev in list_evidence(
                db,
                document_id=d.document_id,
                temporary_session_id=d.temporary_session_id,
                limit=500,
            )
            if ev.evidence_text and ev.evidence_text.strip()
        ]
        ev_rows.extend(doc_evs)
        if not doc_evs:
            for ch in get_document_chunks(db, d.document_id):
                if ch.text and ch.text.strip():
                    chunk_fallback_items.append((d, ch))
        claim_rows.extend(
            list_claims(
                db,
                document_id=d.document_id,
                temporary_session_id=d.temporary_session_id,
                limit=500,
            )
        )

    amendment_rows = [
        a
        for a in list_all_amendments(db)
        if a.amendment_document_id in doc_ids
        or (a.target_document_id and a.target_document_id in doc_ids)
    ]
    rel_rows = [
        r
        for r in list_all_relationships(db)
        if r.source_document_id in doc_ids and r.target_document_id in doc_ids
    ]

    superseded_doc_ids: set[str] = {
        r.target_document_id
        for r in rel_rows
        if r.relationship_type
        in {
            GraphEdgeType.SUPERSEDES.value,
            GraphEdgeType.PARTIALLY_SUPERSEDES.value,
        }
        and not bool((doc_map[r.source_document_id].document_metadata or {}).get("is_draft"))
        and (
            doc_eff_map.get(r.source_document_id) is None
            or doc_eff_map[r.source_document_id] <= target_date  # type: ignore[operator]
        )
    }
    superseded_doc_ids |= {
        am.target_document_id
        for am in amendment_rows
        if am.target_document_id
        and am.effective_date is not None
        and am.effective_date <= target_date
        and not am.flags
        and am.operation in {"SUPERSEDE", "REPLACE"}
        and am.scope == "full_document"
    }

    q_tokens = _tokenize_query(question)
    chroma_scores = semantic_search_chunks(
        settings,
        query=question,
        document_ids=list(doc_ids),
        temporary_session_id=session_id,
        as_of_date=target_date,
        exclude_drafts=True,
        exclude_superseded=True,
        n_results=50,
    )

    q_has_exception_cue = bool(_CONDITIONAL_EXCEPTION_RE.search(question))
    min_lex = 2 if len(q_tokens) >= 3 else 1
    ev_by_id = {e.evidence_id: e for e in ev_rows}
    scored_claims: list[tuple[float, bool, int, ExtractedClaim, EvidenceRecord | None]] = []
    for claim in claim_rows:
        claim_haystack = (
            f"{claim.subject} {claim.predicate} {claim.object_value} {claim.claim_text}"
        )
        lex_score = _score_text(q_tokens, claim_haystack)
        linked_ev = ev_by_id.get(claim.evidence_id)
        sem_sim = chroma_scores.get(linked_ev.chunk_id, 0.0) if linked_ev else 0.0
        if lex_score < min_lex and sem_sim < 0.45:
            continue
        ev_text_for_cue = linked_ev.evidence_text if linked_ev is not None else claim_haystack
        exc_boost = (
            1.5
            if q_has_exception_cue and _CONDITIONAL_EXCEPTION_RE.search(ev_text_for_cue)
            else 0.0
        )
        combined_score = float(lex_score) + (2.0 * sem_sim if sem_sim >= 0.35 else 0.0) + exc_boost
        if combined_score <= 0.0:
            continue
        doc = doc_map.get(claim.document_id)
        eff = doc_eff_map.get(claim.document_id)
        is_future = eff is not None and eff > target_date
        rank = doc.authority_rank if doc else 0
        scored_claims.append((combined_score, not is_future, rank, claim, linked_ev))

    scored_evidence: list[tuple[float, bool, int, EvidenceRecord]] = []
    for ev in ev_rows:
        lex_score = _score_text(q_tokens, ev.evidence_text)
        sem_sim = chroma_scores.get(ev.chunk_id, 0.0) if ev.chunk_id else 0.0
        if lex_score < min_lex and sem_sim < 0.45:
            continue
        exc_boost = (
            1.5
            if q_has_exception_cue and _CONDITIONAL_EXCEPTION_RE.search(ev.evidence_text)
            else 0.0
        )
        combined_score = float(lex_score) + (2.0 * sem_sim if sem_sim >= 0.35 else 0.0) + exc_boost
        if combined_score <= 0.0:
            continue
        doc = doc_map.get(ev.document_id)
        eff = doc_eff_map.get(ev.document_id)
        is_future = eff is not None and eff > target_date
        rank = doc.authority_rank if doc else 0
        scored_evidence.append((combined_score, not is_future, rank, ev))

    if not scored_claims and not scored_evidence and chunk_fallback_items:
        for d, ch in chunk_fallback_items:
            lex_score = _score_text(q_tokens, ch.text)
            sem_sim = chroma_scores.get(ch.chunk_id, 0.0)
            if lex_score < min_lex and sem_sim < 0.45:
                continue
            combined_score = float(lex_score) + (2.0 * sem_sim if sem_sim >= 0.35 else 0.0)
            if combined_score <= 0.0:
                continue
            eff = doc_eff_map.get(d.document_id)
            is_future = eff is not None and eff > target_date
            rank = d.authority_rank
            synthetic_ev = EvidenceRecord(
                evidence_id=f"chunk-{ch.chunk_id}",
                document_id=d.document_id,
                version_id=ch.version_id,
                chunk_id=ch.chunk_id,
                evidence_text=ch.text[:1200],
                evidence_category="DOCUMENT_CHUNK",
                page_number=ch.page_number,
                start_offset=0,
                end_offset=min(len(ch.text), 1200),
                extraction_method="chunk_fallback",
                confidence_score=0.75,
            )
            scored_evidence.append((combined_score, not is_future, rank, synthetic_ev))

    if not scored_claims and not scored_evidence:
        return LLMChatResponse(
            reply=INSUFFICIENT_POLICY_MESSAGE,
            provider="gemini" if mode is ExecutionMode.LIVE_LLM else "deterministic",
            model=(
                settings.active_llm_model
                if mode is ExecutionMode.LIVE_LLM
                else "rule-based-deterministic"
            ),
            execution_mode=mode.value,
            execution_mode_label=mode.display_label,
            is_deterministic=mode is ExecutionMode.DETERMINISTIC,
            latency_ms=max(1, int(round((time.perf_counter() - started) * 1000))),
            timestamp=datetime.now(UTC),
            mode_used="POLICY_KB_ABSTAINED",
            classification="INSUFFICIENT_EVIDENCE",
            abstention_reason="NO_EVIDENCE",
            as_of_date=target_date,
            decision="UNRESOLVED",
            short_answer="Available policy evidence is insufficient to confirm an answer.",
            detailed_explanation=INSUFFICIENT_POLICY_MESSAGE,
        )

    scored_claims.sort(key=lambda row: (row[1], row[0], row[2]), reverse=True)
    scored_evidence.sort(key=lambda row: (row[1], row[0], row[2]), reverse=True)

    query_ctx = extract_query_policy_context(question)
    active_overrides = active_override_docs_for_date(docs, doc_eff_map, target_date)

    active_ev_items: list[TempSessionSourceEvidenceItem] = []
    exception_context_items: list[TempSessionSourceEvidenceItem] = []
    exception_prereqs: dict[str, str] = {}
    satisfied_conditions: list[str] = []
    not_satisfied_conditions: list[str] = []
    exception_status: str | None = None
    not_applicable_exc_quote: str | None = None
    seen_ev_ids: set[str] = set()
    relevant_doc_ids: set[str] = set()
    exception_ev_ids: set[str] = set()
    missing_emp_cat = False
    cto_missing_exception = False

    for _score, is_active_time, rank, claim, ev in scored_claims:
        if len(active_ev_items) >= 20:
            break
        if not is_active_time or ev is None or ev.evidence_id in seen_ev_ids:
            continue
        doc = doc_map.get(claim.document_id)
        app = evaluate_provision_applicability(
            ev.evidence_text,
            doc=doc,
            eff_date=doc_eff_map.get(ev.document_id),
            as_of_date=target_date,
            query_ctx=query_ctx,
            superseded_doc_ids=superseded_doc_ids,
            active_override_ranks=active_overrides,
        )
        if not app.applicable:
            if app.cto_approval_missing:
                cto_missing_exception = True
            if app.exception_status == "NOT_APPLICABLE":
                exception_status = exception_status or "NOT_APPLICABLE"
                exception_prereqs.update(app.prerequisite_statuses)
                not_satisfied_conditions.extend(app.not_satisfied_conditions)
                satisfied_conditions.extend(app.satisfied_conditions)
                if not_applicable_exc_quote is None:
                    not_applicable_exc_quote = ev.evidence_text
            if app.include_as_exception_context and ev.evidence_id not in seen_ev_ids:
                exception_status = "UNRESOLVED"
                seen_ev_ids.add(ev.evidence_id)
                exception_ev_ids.add(ev.evidence_id)
                exception_prereqs.update(app.prerequisite_statuses)
                satisfied_conditions.extend(app.satisfied_conditions)
                relevant_doc_ids.add(claim.document_id)
                exception_context_items.append(
                    TempSessionSourceEvidenceItem(
                        evidence_id=ev.evidence_id,
                        document_id=ev.document_id,
                        filename=doc.filename if doc else ev.document_id,
                        page_number=ev.page_number,
                        quote=ev.evidence_text,
                        stance="CONTEXT",
                        effective_date=doc_eff_map.get(ev.document_id),
                        authority_rank=rank,
                        evidence_group="CONDITIONAL_EXCEPTIONS",
                    )
                )
            continue
        satisfied_conditions.extend(app.satisfied_conditions)
        if app.missing_employment_category:
            missing_emp_cat = True
        if app.role == "EXCEPTION":
            exception_status = "APPLICABLE"
            exception_prereqs.update(app.prerequisite_statuses)
        seen_ev_ids.add(ev.evidence_id)
        if app.role == "EXCEPTION":
            exception_ev_ids.add(ev.evidence_id)
        relevant_doc_ids.add(claim.document_id)
        is_superseded = claim.document_id in superseded_doc_ids
        ev_group = (
            "CONDITIONAL_EXCEPTIONS"
            if app.role == "EXCEPTION"
            else ("APPLICABLE_AMENDMENTS" if rank >= 70 else "GOVERNING_RULE")
        )
        active_ev_items.append(
            TempSessionSourceEvidenceItem(
                evidence_id=ev.evidence_id,
                document_id=ev.document_id,
                filename=doc.filename if doc else ev.document_id,
                page_number=ev.page_number,
                quote=ev.evidence_text,
                stance="SUPERSEDED" if is_superseded else "SUPPORTS",
                effective_date=doc_eff_map.get(ev.document_id),
                authority_rank=rank,
                evidence_group=ev_group,
            )
        )

    for _score, is_active_time, rank, ev in scored_evidence:
        if len(active_ev_items) >= 30:
            break
        if not is_active_time or ev.evidence_id in seen_ev_ids:
            continue
        doc = doc_map.get(ev.document_id)
        app = evaluate_provision_applicability(
            ev.evidence_text,
            doc=doc,
            eff_date=doc_eff_map.get(ev.document_id),
            as_of_date=target_date,
            query_ctx=query_ctx,
            superseded_doc_ids=superseded_doc_ids,
            active_override_ranks=active_overrides,
        )
        if not app.applicable:
            if app.cto_approval_missing:
                cto_missing_exception = True
            if app.exception_status == "NOT_APPLICABLE":
                exception_status = exception_status or "NOT_APPLICABLE"
                exception_prereqs.update(app.prerequisite_statuses)
                not_satisfied_conditions.extend(app.not_satisfied_conditions)
                satisfied_conditions.extend(app.satisfied_conditions)
                if not_applicable_exc_quote is None:
                    not_applicable_exc_quote = ev.evidence_text
            if app.include_as_exception_context and ev.evidence_id not in seen_ev_ids:
                exception_status = "UNRESOLVED"
                seen_ev_ids.add(ev.evidence_id)
                exception_ev_ids.add(ev.evidence_id)
                exception_prereqs.update(app.prerequisite_statuses)
                satisfied_conditions.extend(app.satisfied_conditions)
                relevant_doc_ids.add(ev.document_id)
                exception_context_items.append(
                    TempSessionSourceEvidenceItem(
                        evidence_id=ev.evidence_id,
                        document_id=ev.document_id,
                        filename=doc.filename if doc else ev.document_id,
                        page_number=ev.page_number,
                        quote=ev.evidence_text,
                        stance="CONTEXT",
                        effective_date=doc_eff_map.get(ev.document_id),
                        authority_rank=rank,
                        evidence_group="CONDITIONAL_EXCEPTIONS",
                    )
                )
            continue
        satisfied_conditions.extend(app.satisfied_conditions)
        if app.missing_employment_category:
            missing_emp_cat = True
        if app.role == "EXCEPTION":
            exception_status = "APPLICABLE"
            exception_prereqs.update(app.prerequisite_statuses)
        seen_ev_ids.add(ev.evidence_id)
        if app.role == "EXCEPTION":
            exception_ev_ids.add(ev.evidence_id)
        relevant_doc_ids.add(ev.document_id)
        is_superseded = ev.document_id in superseded_doc_ids
        ev_group = (
            "CONDITIONAL_EXCEPTIONS"
            if app.role == "EXCEPTION"
            else ("APPLICABLE_AMENDMENTS" if rank >= 70 else "GOVERNING_RULE")
        )
        active_ev_items.append(
            TempSessionSourceEvidenceItem(
                evidence_id=ev.evidence_id,
                document_id=ev.document_id,
                filename=doc.filename if doc else ev.document_id,
                page_number=ev.page_number,
                quote=ev.evidence_text,
                stance="SUPERSEDED" if is_superseded else "SUPPORTS",
                effective_date=doc_eff_map.get(ev.document_id),
                authority_rank=rank,
                evidence_group=ev_group,
            )
        )

    non_superseded = [i for i in active_ev_items if i.stance != "SUPERSEDED"]
    if not non_superseded and active_ev_items:
        non_superseded = active_ev_items
    non_superseded.sort(
        key=lambda e: (
            e.evidence_id not in exception_ev_ids,
            e.authority_rank,
            e.effective_date or date.min,
            "|" not in e.quote and "binding override" not in e.quote.lower(),
        ),
        reverse=True,
    )

    if not non_superseded:
        return LLMChatResponse(
            reply=(
                f"No policy provisions were effective as of {target_date.isoformat()}. "
                + INSUFFICIENT_POLICY_MESSAGE
            ),
            provider="gemini" if mode is ExecutionMode.LIVE_LLM else "deterministic",
            model=(
                settings.active_llm_model
                if mode is ExecutionMode.LIVE_LLM
                else "rule-based-deterministic"
            ),
            execution_mode=mode.value,
            execution_mode_label=mode.display_label,
            is_deterministic=mode is ExecutionMode.DETERMINISTIC,
            latency_ms=max(1, int(round((time.perf_counter() - started) * 1000))),
            timestamp=datetime.now(UTC),
            mode_used="POLICY_KB_ABSTAINED",
            classification="INSUFFICIENT_EVIDENCE",
            abstention_reason="DATE_UNRESOLVED",
            as_of_date=target_date,
            decision="UNRESOLVED",
            short_answer=f"No policy provisions were effective as of {target_date.isoformat()}.",
            detailed_explanation=(
                f"No policy provisions were effective as of {target_date.isoformat()}. "
                + INSUFFICIENT_POLICY_MESSAGE
            ),
        )

    relevant_conflicts: list[TempSessionConflictItem] = []
    contradicting_ev_items: list[TempSessionSourceEvidenceItem] = []
    for rel in rel_rows:
        src_doc = doc_map.get(rel.source_document_id)
        tgt_doc = doc_map.get(rel.target_document_id)
        expl = (
            getattr(rel, "explanation", None)
            or (rel.relationship_metadata or {}).get("explanation")
            or rel.evidence_reference
            or ""
        )
        if not is_active_relevant_conflict(
            rel_type=rel.relationship_type,
            rel_meta=rel.relationship_metadata,
            explanation=expl,
            src_doc=src_doc,
            tgt_doc=tgt_doc,
            src_eff=doc_eff_map.get(rel.source_document_id),
            tgt_eff=doc_eff_map.get(rel.target_document_id),
            as_of_date=target_date,
            query_ctx=query_ctx,
            superseded_doc_ids=superseded_doc_ids,
            active_overrides=active_overrides,
            query_text=question,
            evidence_quotes=[i.quote for i in non_superseded],
        ):
            continue
        if (
            rel.source_document_id in relevant_doc_ids
            or rel.target_document_id in relevant_doc_ids
        ):
            relevant_conflicts.append(
                TempSessionConflictItem(
                    relationship_id=rel.relationship_id,
                    relationship_type=rel.relationship_type,
                    source_document_id=rel.source_document_id,
                    source_filename=src_doc.filename if src_doc else None,
                    target_document_id=rel.target_document_id,
                    target_filename=tgt_doc.filename if tgt_doc else None,
                    explanation=expl,
                    confidence=rel.confidence,
                )
            )
            if "CONTRADICT" in rel.relationship_type:
                for item in active_ev_items:
                    if item.document_id in {rel.source_document_id, rel.target_document_id}:
                        contradicting_ev_items.append(
                            item.model_copy(
                                update={
                                    "stance": "CONTRADICTS",
                                    "evidence_group": "CONFLICTING_EVIDENCE",
                                }
                            )
                        )

    non_superseded = deduplicate_evidence_items(non_superseded)
    non_superseded = _select_diverse_evidence(non_superseded, limit=10)
    exception_context_items = deduplicate_evidence_items(exception_context_items)
    general_rule_items = [e for e in non_superseded if e.evidence_id not in exception_ev_ids]
    lead_general_item = (
        general_rule_items[0]
        if general_rule_items
        else (non_superseded[0] if non_superseded else None)
    )
    lead_exception_item = (
        exception_context_items[0]
        if exception_context_items
        else next((e for e in non_superseded if e.evidence_id in exception_ev_ids), None)
    )

    # Fail closed if matched documents are explicitly marked UNKNOWN/untrusted OCR authority,
    # while allowing valid unseen-category documents (category_fallback=True) to be answered.
    authoritative_items = [
        item
        for item in non_superseded
        if not _is_explicit_unknown_authority(doc_map.get(item.document_id))
    ]
    lead_doc = doc_map.get(non_superseded[0].document_id) if non_superseded else None
    lead_is_unknown = _is_explicit_unknown_authority(lead_doc)
    if not authoritative_items or lead_is_unknown:
        return LLMChatResponse(
            reply=(
                "The matching document excerpts have UNKNOWN or unverified authority (for example, "
                "an uncontrolled OCR copy or unapproved portal extract without signed approval). "
                "TruthGuard cannot confirm a binding policy value—please verify against a signed, "
                "approved current policy document."
            ),
            provider="gemini" if mode is ExecutionMode.LIVE_LLM else "deterministic",
            model=(
                settings.active_llm_model
                if mode is ExecutionMode.LIVE_LLM
                else "rule-based-deterministic"
            ),
            execution_mode=mode.value,
            execution_mode_label=mode.display_label,
            is_deterministic=mode is ExecutionMode.DETERMINISTIC,
            latency_ms=max(1, int(round((time.perf_counter() - started) * 1000))),
            timestamp=datetime.now(UTC),
            mode_used="POLICY_KB_ABSTAINED",
            classification="INSUFFICIENT_EVIDENCE",
            abstention_reason="AUTHORITY_UNKNOWN",
            as_of_date=target_date,
            citations=non_superseded[:10],
            decision="UNRESOLVED",
            short_answer="Matching excerpts lack verified approval; cannot confirm a binding rule.",
            detailed_explanation=(
                "The matching document excerpts have UNKNOWN or unverified authority "
                "without signed approval."
            ),
        )

    matched_claim_dicts: list[dict[str, Any]] = []
    for _sc, is_act, _rk, cl, _ev in scored_claims[:12]:
        if not is_act:
            continue
        matched_claim_dicts.append(
            {
                "document": (
                    doc_map[cl.document_id].filename
                    if cl.document_id in doc_map
                    else cl.document_id
                ),
                "subject": cl.subject,
                "predicate": cl.predicate,
                "value": (
                    cl.normalized_value if cl.normalized_value is not None else cl.object_value
                ),
                "unit": cl.normalized_unit,
                "claim_type": cl.claim_type,
                "claim_text": cl.claim_text,
            }
        )

    has_contradiction = any("CONTRADICT" in c.relationship_type for c in relevant_conflicts)
    if has_contradiction:
        classification = "CONTRADICTED"
        verdict = VerificationDecision.CONTRADICTED
        abstention_reason_out: str | None = None
    elif missing_emp_cat and query_ctx.employment_category is None:
        classification = "UNRESOLVED"
        verdict = VerificationDecision.UNRESOLVED
        abstention_reason_out = "MISSING_EMPLOYMENT_CATEGORY"
    else:
        classification = "SUPPORTED"
        verdict = VerificationDecision.VERIFIED
        abstention_reason_out = None

    deduped_citations = deduplicate_evidence_items(non_superseded + exception_context_items)
    deduped_contradicting = deduplicate_evidence_items(contradicting_ev_items)
    lead_quote_for_answer = None
    if lead_general_item is not None:
        top_doc_id = lead_general_item.document_id
        lead_quote_for_answer = next(
            (
                e.quote
                for e in general_rule_items
                if e.document_id == top_doc_id
                and (
                    "|" not in e.quote
                    and ("hour" in e.quote.lower() or "days" in e.quote.lower())
                )
            ),
            lead_general_item.quote,
        )
    has_unresolved_exc = bool(
        lead_exception_item is not None
        and exception_status != "NOT_APPLICABLE"
        and (cto_missing_exception or any(v == "UNKNOWN" for v in exception_prereqs.values()))
    )
    exc_quote_for_analysis = (
        lead_exception_item.quote if lead_exception_item is not None else not_applicable_exc_quote
    )
    structured_analysis = build_structured_policy_analysis(
        query_ctx=query_ctx,
        general_rule_quote=lead_quote_for_answer,
        exception_quote=exc_quote_for_analysis,
        exception_prereqs=exception_prereqs,
        missing_emp_cat=missing_emp_cat,
        satisfied_conditions=satisfied_conditions,
        not_satisfied_conditions=not_satisfied_conditions,
        exception_status=exception_status,
        classification=classification,
    )
    decision_label, short_ans = derive_answer_first_response(
        question=question,
        classification=classification,
        abstention_reason=abstention_reason_out,
        lead_quote=lead_quote_for_answer,
        conflict_count=len(relevant_conflicts),
        exception_quote=exc_quote_for_analysis,
        has_unresolved_exception=has_unresolved_exc,
        structured_analysis=structured_analysis,
    )

    conditional_exceptions = [
        {
            "filename": item.filename,
            "page_number": item.page_number or 1,
            "quote": item.quote,
        }
        for item in deduped_citations[:10]
        if item.evidence_group == "CONDITIONAL_EXCEPTIONS"
        or _CONDITIONAL_EXCEPTION_RE.search(item.quote)
    ]

    verified_facts: dict[str, Any] = {
        "as_of_date": target_date.isoformat(),
        "classification": classification,
        "decision": decision_label,
        "abstention_reason": abstention_reason_out,
        "missing_employment_category": missing_emp_cat and query_ctx.employment_category is None,
        "cto_approval_missing_for_exception": cto_missing_exception,
        "structured_analysis": structured_analysis,
        "normalized_claims": matched_claim_dicts,
        "conditional_exceptions": conditional_exceptions,
        "supporting_evidence": [
            {
                "filename": item.filename,
                "document_type": doc_map[item.document_id].document_type
                if item.document_id in doc_map
                else None,
                "version": getattr(doc_map.get(item.document_id), "version_count", 1),
                "page_number": item.page_number or 1,
                "effective_date": (
                    item.effective_date.isoformat() if item.effective_date else "Unspecified"
                ),
                "authority_rank": item.authority_rank,
                "stance": item.stance,
                "evidence_group": item.evidence_group,
                "quote": item.quote,
            }
            for item in deduped_citations[:10]
        ],
        "relationships_and_conflicts": [
            {
                "relationship_type": c.relationship_type,
                "source_filename": c.source_filename,
                "target_filename": c.target_filename,
                "explanation": c.explanation,
            }
            for c in relevant_conflicts[:6]
        ],
    }

    # Live Gemini (or configured provider) synthesizes the natural-language answer strictly
    # from the retrieved & verified evidence. Errors propagate cleanly (HTTP 502) in Live mode.
    client = create_llm_client(settings)
    draft = client.generate_explanation(question, verdict, verified_facts)
    logger.info(
        "kb_chat_policy_resolved",
        query_intent=query_ctx.topic,
        candidate_count=len(scored_claims) + len(scored_evidence),
        final_evidence_count=len(deduped_citations),
        missing_attributes=structured_analysis.get("unknown_attributes", []),
        exception_prerequisites=exception_prereqs,
        abstention_reason=abstention_reason_out,
        decision=decision_label,
    )

    cited_doc_ids = {c.document_id for c in deduped_citations} | set(selected_ids_clean)
    if not cited_doc_ids:
        cited_doc_ids = set(doc_ids)

    related_claims_out: list[dict[str, Any]] = []
    seen_claim_ids: set[str] = set()
    for _score, _curr, _rank, cl, _ev in scored_claims:
        if cl.claim_id in seen_claim_ids or cl.document_id not in cited_doc_ids:
            continue
        seen_claim_ids.add(cl.claim_id)
        eff = doc_eff_map.get(cl.document_id)
        related_claims_out.append(
            {
                "claim_id": cl.claim_id,
                "document_id": cl.document_id,
                "filename": doc_map[cl.document_id].filename if cl.document_id in doc_map else "",
                "subject": cl.subject,
                "predicate": cl.predicate,
                "object_value": cl.object_value,
                "claim_text": cl.claim_text,
                "polarity": getattr(cl, "polarity", None),
                "effective_date": eff.isoformat() if eff else None,
            }
        )
        if len(related_claims_out) >= 12:
            break
    if len(related_claims_out) < 12:
        for cl in claim_rows:
            if cl.claim_id in seen_claim_ids or cl.document_id not in cited_doc_ids:
                continue
            seen_claim_ids.add(cl.claim_id)
            eff = doc_eff_map.get(cl.document_id)
            related_claims_out.append(
                {
                    "claim_id": cl.claim_id,
                    "document_id": cl.document_id,
                    "filename": (
                        doc_map[cl.document_id].filename if cl.document_id in doc_map else ""
                    ),
                    "subject": cl.subject,
                    "predicate": cl.predicate,
                    "object_value": cl.object_value,
                    "claim_text": cl.claim_text,
                    "polarity": getattr(cl, "polarity", None),
                    "effective_date": eff.isoformat() if eff else None,
                }
            )
            if len(related_claims_out) >= 12:
                break

    document_versions_out: list[dict[str, Any]] = []
    docs_with_versions: set[str] = set()
    if cited_doc_ids:
        version_rows = (
            db.execute(
                select(DocumentVersion)
                .where(DocumentVersion.document_id.in_(sorted(cited_doc_ids)))
                .order_by(DocumentVersion.created_at.desc())
            )
            .scalars()
            .all()
        )
        for ver in version_rows:
            docs_with_versions.add(ver.document_id)
            eff = ver.effective_date or doc_eff_map.get(ver.document_id)
            document_versions_out.append(
                {
                    "version_id": ver.version_id,
                    "document_id": ver.document_id,
                    "filename": (
                        doc_map[ver.document_id].filename if ver.document_id in doc_map else ""
                    ),
                    "version_label": ver.version_label,
                    "effective_date": eff.isoformat() if eff else None,
                    "supersedes_version_id": ver.supersedes_version_id,
                }
            )
        for doc_id_item in sorted(cited_doc_ids - docs_with_versions):
            doc_obj = doc_map.get(doc_id_item)
            if doc_obj is None:
                continue
            eff = doc_eff_map.get(doc_id_item)
            document_versions_out.append(
                {
                    "version_id": doc_id_item,
                    "document_id": doc_id_item,
                    "filename": doc_obj.filename,
                    "version_label": str(
                        (doc_obj.document_metadata or {}).get("version") or "v1.0"
                    ),
                    "effective_date": eff.isoformat() if eff else None,
                    "supersedes_version_id": None,
                }
            )

    inline_graph_out = None
    try:
        full_graph = to_graph_response(load_or_build_graph(db, settings.GRAPH_PERSIST_PATH))
        graph_allowed_ids = set(cited_doc_ids)
        if allowed_doc_ids is not None:
            temp_id_set = {d.document_id for d in temp_docs}
            graph_allowed_ids &= allowed_doc_ids | temp_id_set
        inline_graph_out = filter_graph_for_allowed_documents(full_graph, graph_allowed_ids)
    except Exception:
        inline_graph_out = None

    return LLMChatResponse(
        reply=short_ans,
        provider=(
            "gemini"
            if client.model_name.lower().startswith("gemini")
            else ("deterministic" if mode is ExecutionMode.DETERMINISTIC else settings.LLM_PROVIDER)
        ),
        model=client.model_name,
        execution_mode=mode.value,
        execution_mode_label=mode.display_label,
        is_deterministic=mode is ExecutionMode.DETERMINISTIC,
        latency_ms=max(1, int(round((time.perf_counter() - started) * 1000))),
        timestamp=datetime.now(UTC),
        mode_used="POLICY_KB_GROUNDED",
        classification=classification,
        abstention_reason=abstention_reason_out,
        as_of_date=target_date,
        citations=deduped_citations[:10],
        contradicting_evidence=deduped_contradicting[:6],
        detected_conflicts=relevant_conflicts[:6],
        decision=decision_label,
        answer_completeness=structured_analysis.get("answer_completeness"),
        short_answer=short_ans,
        detailed_explanation=draft.explanation.strip(),
        structured_analysis=structured_analysis,
        selected_document_ids=selected_ids_clean,
        related_claims=related_claims_out,
        document_versions=document_versions_out,
        inline_graph=inline_graph_out,
    )
