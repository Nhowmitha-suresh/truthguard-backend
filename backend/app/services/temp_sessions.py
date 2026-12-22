"""Owner-isolated temporary session orchestration for Ask TruthGuard."""

from __future__ import annotations

import re
import shutil
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal
from uuid import uuid4

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models.claim import ExtractedClaim
from app.database.models.document import utc_now
from app.database.models.evidence import EvidenceRecord
from app.database.models.temp_session import TemporarySession
from app.database.models.user import User
from app.exceptions import AuthorizationError, LLMClientError, NotFoundError, ValidationError
from app.llm.factory import create_llm_client
from app.repositories.amendments import list_all_amendments
from app.repositories.claims import count_claims, list_claims
from app.repositories.documents import get_document_by_id, list_documents_all
from app.repositories.evidence import count_evidence, list_evidence
from app.repositories.relationships import list_all_relationships
from app.schemas.claims import ClaimListResponse
from app.schemas.enums import ExecutionMode, GraphEdgeType, ProcessingStatus, VerificationDecision
from app.schemas.evidence import EvidenceListResponse
from app.schemas.temp_sessions import (
    TempSessionAskResponse,
    TempSessionClearResponse,
    TempSessionCompareResponse,
    TempSessionConflictItem,
    TempSessionDocSummary,
    TempSessionListResponse,
    TempSessionReasoningTraceStep,
    TempSessionResponse,
    TempSessionSourceEvidenceItem,
    TempSessionUploadItemResult,
    TempSessionUploadResponse,
)
from app.security.auth import AuthenticatedUser
from app.services.claim_extraction import (
    _to_claim_response,
    extract_and_persist_document_claims,
)
from app.services.cross_document_analysis import analyze_and_persist_document_relationships
from app.services.document_management import ingest_uploaded_content
from app.services.evidence_management import (
    _to_evidence_schema,
    extract_and_store_document_evidence,
)
from app.services.policy_resolution import (
    active_override_docs_for_date,
    build_structured_policy_analysis,
    deduplicate_evidence_items,
    derive_answer_first_response,
    evaluate_provision_applicability,
    extract_query_policy_context,
    is_active_relevant_conflict,
)
from app.services.temporal_reasoning import (
    extract_amendments_from_document,
    resolve_document_effective_date,
)
from app.services.vector_store import (
    delete_session_vectors,
    index_document_chunks,
    semantic_search_chunks,
)

logger = structlog.get_logger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")
_STOP_WORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "what",
        "when",
        "where",
        "which",
        "does",
        "is",
        "are",
        "was",
        "were",
        "about",
        "under",
        "this",
        "that",
        "from",
        "into",
        "have",
        "has",
        "can",
        "how",
        "many",
        "much",
        "will",
        "rule",
        "policy",
        "document",
    }
)
_CONFLICT_REL_TYPES = frozenset(
    {
        GraphEdgeType.CONTRADICTS.value,
        GraphEdgeType.TEMPORALLY_CONFLICTS.value,
        GraphEdgeType.STALE_INFORMATION.value,
    }
)
_SUPERSESSION_REL_TYPES = frozenset(
    {
        GraphEdgeType.SUPERSEDES.value,
        GraphEdgeType.PARTIALLY_SUPERSEDES.value,
        GraphEdgeType.AMENDS.value,
    }
)


def _ensure_utc_naive(dt: datetime) -> datetime:
    return dt.astimezone(UTC).replace(tzinfo=None) if dt.tzinfo else dt


def _ensure_session_owner(session: TemporarySession, user: AuthenticatedUser) -> None:
    if session.owner_user_id:
        if user.is_anonymous or user.user_id != session.owner_user_id:
            raise AuthorizationError(
                "You do not have access to this temporary document session.",
                details={"session_id": session.session_id},
            )
    elif session.owner_username != user.username:
        raise AuthorizationError(
            "You do not have access to this temporary document session.",
            details={"session_id": session.session_id},
        )


def _get_owned_active_session(
    db: Session,
    session_id: str,
    user: AuthenticatedUser,
) -> TemporarySession:
    session = db.get(TemporarySession, session_id)
    if session is None or session.status == "CLEARED":
        raise NotFoundError(
            "Temporary document session not found.",
            details={"session_id": session_id},
        )
    _ensure_session_owner(session, user)
    if session.expires_at is not None and _ensure_utc_naive(session.expires_at) < _ensure_utc_naive(
        utc_now()
    ):
        session.status = "EXPIRED"
        db.commit()
        raise ValidationError(
            "Temporary document session has expired; create a new session to continue.",
            details={"session_id": session_id},
        )
    return session


def _build_session_conflict_items(
    db: Session,
    session_id: str,
) -> list[TempSessionConflictItem]:
    docs = {d.document_id: d for d in list_documents_all(db, temporary_session_id=session_id)}
    rels = list_all_relationships(db, temporary_session_id=session_id)
    items: list[TempSessionConflictItem] = []
    for rel in rels:
        meta = rel.relationship_metadata if isinstance(rel.relationship_metadata, dict) else {}
        src_doc_id = (
            rel.source_document_id
            or (rel.source_claim.document_id if rel.source_claim else None)
            or meta.get("source_document_id")
        )
        tgt_doc_id = (
            rel.target_document_id
            or (rel.target_claim.document_id if rel.target_claim else None)
            or meta.get("target_document_id")
        )
        src_doc = docs.get(str(src_doc_id)) if src_doc_id else None
        tgt_doc = docs.get(str(tgt_doc_id)) if tgt_doc_id else None
        items.append(
            TempSessionConflictItem(
                relationship_id=rel.relationship_id,
                relationship_type=rel.relationship_type,
                source_document_id=str(src_doc_id) if src_doc_id else None,
                source_filename=src_doc.filename if src_doc else meta.get("source_filename"),
                target_document_id=str(tgt_doc_id) if tgt_doc_id else None,
                target_filename=tgt_doc.filename if tgt_doc else meta.get("target_filename"),
                effective_date=meta.get("effective_date"),
                confidence=rel.confidence,
                explanation=str(meta.get("reasoning_explanation") or rel.evidence_reference),
            )
        )
    return items


def _to_session_response(db: Session, session: TemporarySession) -> TempSessionResponse:
    docs = list_documents_all(db, temporary_session_id=session.session_id)
    rels = list_all_relationships(db, temporary_session_id=session.session_id)
    amendments = list_all_amendments(db, temporary_session_id=session.session_id)
    conflict_count = sum(1 for r in rels if r.relationship_type in _CONFLICT_REL_TYPES)
    return TempSessionResponse(
        session_id=session.session_id,
        title=session.title,
        status=session.status,
        owner_username=session.owner_username,
        expires_at=session.expires_at,
        created_at=session.created_at,
        updated_at=session.updated_at,
        documents=[
            TempSessionDocSummary(
                document_id=d.document_id,
                filename=d.filename,
                document_type=d.document_type,
                authority_rank=d.authority_rank,
                effective_date=d.effective_date,
                chunk_count=d.chunk_count,
                claim_count=d.claim_count
                or count_claims(
                    db,
                    document_id=d.document_id,
                    temporary_session_id=session.session_id,
                ),
                injection_flagged=d.injection_flagged,
                created_at=d.created_at,
            )
            for d in docs
        ],
        relationship_count=len(rels),
        conflict_count=conflict_count,
        amendment_count=len(amendments),
    )


def create_temp_session(
    db: Session,
    *,
    user: AuthenticatedUser,
    title: str | None = None,
    ttl_hours: int = 24,
) -> TempSessionResponse:
    """Create a new owner-isolated temporary upload session."""
    now = utc_now()
    owner_uid: str | None = None
    if not user.is_anonymous and db.get(User, user.user_id) is not None:
        owner_uid = user.user_id

    row = TemporarySession(
        session_id=str(uuid4()),
        owner_user_id=owner_uid,
        owner_username=user.username,
        title=(title or "Ask TruthGuard Session").strip()[:255] or "Ask TruthGuard Session",
        status="ACTIVE",
        expires_at=now + timedelta(hours=ttl_hours),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _to_session_response(db, row)


def list_temp_sessions_for_user(
    db: Session,
    *,
    user: AuthenticatedUser,
) -> TempSessionListResponse:
    """Return active temporary sessions belonging strictly to the current user."""
    stmt = select(TemporarySession).where(TemporarySession.status == "ACTIVE")
    if not user.is_anonymous:
        stmt = stmt.where(TemporarySession.owner_user_id == user.user_id)
    else:
        stmt = stmt.where(
            TemporarySession.owner_user_id.is_(None),
            TemporarySession.owner_username == user.username,
        )
    rows = list(db.scalars(stmt.order_by(TemporarySession.created_at.desc())).all())
    now_naive = _ensure_utc_naive(utc_now())
    active_rows: list[TemporarySession] = []
    expired_any = False
    for row in rows:
        if row.expires_at is not None and _ensure_utc_naive(row.expires_at) < now_naive:
            row.status = "EXPIRED"
            expired_any = True
        else:
            active_rows.append(row)
    if expired_any:
        db.commit()
    items = [_to_session_response(db, row) for row in active_rows]
    return TempSessionListResponse(items=items, total=len(items))


def get_temp_session_detail(
    db: Session,
    *,
    session_id: str,
    user: AuthenticatedUser,
) -> TempSessionResponse:
    """Retrieve detail for an owner-verified temporary session."""
    session = _get_owned_active_session(db, session_id, user)
    return _to_session_response(db, session)


def upload_documents_to_temp_session(
    db: Session,
    settings: Settings,
    *,
    session_id: str,
    files_data: list[tuple[str, bytes]],
    user: AuthenticatedUser,
) -> TempSessionUploadResponse:
    """Ingest, extract evidence/claims/amendments, and run isolated session comparisons."""
    session = _get_owned_active_session(db, session_id, user)
    items: list[TempSessionUploadItemResult] = []
    uploaded_count = 0
    duplicate_count = 0
    failed_count = 0

    for filename, content in files_data:
        res = ingest_uploaded_content(
            db,
            settings,
            filename,
            content,
            temporary_session_id=session_id,
        )
        if res.status == ProcessingStatus.FAILED or res.document_id is None:
            failed_count += 1
            items.append(
                TempSessionUploadItemResult(
                    filename=filename,
                    document_id=res.document_id,
                    status=res.status.value,
                    document_type=res.document_type.value if res.document_type else None,
                    is_duplicate=False,
                    error_message=res.error_message,
                )
            )
            continue

        if res.is_duplicate:
            duplicate_count += 1
            items.append(
                TempSessionUploadItemResult(
                    filename=filename,
                    document_id=res.document_id,
                    status=res.status.value,
                    document_type=res.document_type.value if res.document_type else None,
                    is_duplicate=True,
                )
            )
            continue

        # Extract evidence, claims, and amendments strictly inside the temporary session boundary
        try:
            extract_and_store_document_evidence(db, res.document_id, allow_temporary=True)
            extract_and_persist_document_claims(
                db, res.document_id, use_llm=False, allow_temporary=True
            )
            extract_amendments_from_document(
                db, res.document_id, create_relationships=True, allow_temporary=True
            )
            index_document_chunks(db, settings, res.document_id)
        except Exception as exc:
            db.rollback()
            err_msg = getattr(exc, "message", str(exc)) or type(exc).__name__
            doc_row = get_document_by_id(db, res.document_id)
            if doc_row is not None:
                doc_row.status = ProcessingStatus.FAILED.value
                doc_row.error_message = err_msg
                db.commit()
            failed_count += 1
            items.append(
                TempSessionUploadItemResult(
                    filename=filename,
                    document_id=res.document_id,
                    status=ProcessingStatus.FAILED.value,
                    document_type=res.document_type.value if res.document_type else None,
                    is_duplicate=False,
                    error_message=err_msg,
                )
            )
            continue

        uploaded_count += 1
        doc_row = get_document_by_id(db, res.document_id)
        items.append(
            TempSessionUploadItemResult(
                filename=filename,
                document_id=res.document_id,
                status=doc_row.status if doc_row else res.status.value,
                document_type=res.document_type.value if res.document_type else None,
                is_duplicate=False,
            )
        )

    # Recompute cross-document relationships strictly within this temporary session
    if uploaded_count > 0:
        analyze_and_persist_document_relationships(db, temporary_session_id=session_id)

    session.updated_at = utc_now()
    db.commit()
    db.refresh(session)
    return TempSessionUploadResponse(
        session=_to_session_response(db, session),
        uploaded_count=uploaded_count,
        duplicate_count=duplicate_count,
        failed_count=failed_count,
        items=items,
    )


def _tokenize_query(text: str) -> set[str]:
    return {tok for tok in _TOKEN_RE.findall(text.lower()) if tok not in _STOP_WORDS}


def _score_text(tokens: set[str], text: str) -> int:
    if not tokens:
        return 0
    lowered = text.lower()
    return sum(1 for tok in tokens if tok in lowered)


def ask_temp_session(
    db: Session,
    *,
    session_id: str,
    question: str,
    as_of_date: date | None,
    user: AuthenticatedUser,
    settings: Settings | None = None,
) -> TempSessionAskResponse:
    """Answer a question strictly using documents uploaded in this temporary session."""
    req_start = time.perf_counter()
    resp = _ask_temp_session_core(
        db,
        session_id=session_id,
        question=question,
        as_of_date=as_of_date,
        user=user,
        settings=settings,
    )
    elapsed_ms = max(1, int(round((time.perf_counter() - req_start) * 1000)))
    return resp.model_copy(update={"response_time_ms": elapsed_ms})


def _ask_temp_session_core(
    db: Session,
    *,
    session_id: str,
    question: str,
    as_of_date: date | None,
    user: AuthenticatedUser,
    settings: Settings | None = None,
) -> TempSessionAskResponse:
    _ = _get_owned_active_session(db, session_id, user)
    target_date = as_of_date or date.today()
    if target_date < date.today():
        temporal_mode = "HISTORICAL"
    elif target_date > date.today():
        temporal_mode = "FUTURE"
    else:
        temporal_mode = "CURRENT"

    docs = list_documents_all(db, temporary_session_id=session_id)
    doc_map = {d.document_id: d for d in docs}
    trace: list[TempSessionReasoningTraceStep] = []

    if not docs:
        trace.append(
            TempSessionReasoningTraceStep(
                step_order=1,
                stage="Session Document Scope",
                status="FLAGGED",
                summary="No temporary documents uploaded in this session.",
            )
        )
        return TempSessionAskResponse(
            session_id=session_id,
            question=question,
            as_of_date=target_date,
            temporal_mode=temporal_mode,
            answer=(
                "No documents have been uploaded to this temporary session yet. "
                "Upload one or more PDF, DOCX, or TXT files above before asking a question."
            ),
            classification="INSUFFICIENT_EVIDENCE",
            confidence=0.0,
            abstention_reason="NO_EVIDENCE",
            uncertainty_explanation="Session contains 0 documents.",
            reasoning_trace=trace,
        )

    processing_docs = [
        d
        for d in docs
        if d.status in {ProcessingStatus.PENDING.value, ProcessingStatus.PROCESSING.value}
    ]
    if processing_docs:
        trace.append(
            TempSessionReasoningTraceStep(
                step_order=1,
                stage="Session Document Scope",
                status="FLAGGED",
                summary=(
                    f"{len(processing_docs)} session document(s) are still processing; "
                    "answering blocked until processing completes."
                ),
            )
        )
        return TempSessionAskResponse(
            session_id=session_id,
            question=question,
            as_of_date=target_date,
            temporal_mode=temporal_mode,
            answer=(
                "PROCESSING: One or more documents in this session are still being processed ("
                + ", ".join(d.filename for d in processing_docs)
                + "). Wait for processing to complete before querying."
            ),
            classification="INSUFFICIENT_EVIDENCE",
            confidence=0.0,
            abstention_reason="PROCESSING",
            uncertainty_explanation="Referenced documents have not finished processing.",
            reasoning_trace=trace,
        )

    completed_docs = [d for d in docs if d.status == ProcessingStatus.COMPLETED.value]
    if not completed_docs:
        trace.append(
            TempSessionReasoningTraceStep(
                step_order=1,
                stage="Session Document Scope",
                status="FLAGGED",
                summary="Zero COMPLETED documents available in this session.",
            )
        )
        return TempSessionAskResponse(
            session_id=session_id,
            question=question,
            as_of_date=target_date,
            temporal_mode=temporal_mode,
            answer=(
                "TruthGuard abstained because no documents in this session completed processing "
                "successfully."
            ),
            classification="INSUFFICIENT_EVIDENCE",
            confidence=0.0,
            abstention_reason="NO_EVIDENCE",
            uncertainty_explanation="All session documents failed or are incomplete.",
            reasoning_trace=trace,
        )

    docs = completed_docs
    doc_map = {d.document_id: d for d in docs}

    trace.append(
        TempSessionReasoningTraceStep(
            step_order=1,
            stage="Session Document Scope",
            status="PASSED",
            summary=(
                f"Scoped strictly to {len(docs)} temporary document(s) in session "
                f"{session_id[:8]}; permanent knowledge base excluded."
            ),
        )
    )

    injected_docs = [d for d in docs if d.injection_flagged]
    if injected_docs:
        trace.append(
            TempSessionReasoningTraceStep(
                step_order=2,
                stage="Safety & Injection Gate",
                status="FLAGGED",
                summary=(
                    f"Blocked automated synthesis: {len(injected_docs)} document(s) flagged for "
                    "prompt-injection risk."
                ),
            )
        )
        return TempSessionAskResponse(
            session_id=session_id,
            question=question,
            as_of_date=target_date,
            temporal_mode=temporal_mode,
            answer=(
                "TruthGuard abstained because one or more session documents triggered "
                "prompt-injection safety checks ("
                + ", ".join(d.filename for d in injected_docs)
                + ")."
            ),
            classification="REVIEW_REQUIRED",
            confidence=0.15,
            abstention_reason="INJECTION_SUSPECTED",
            uncertainty_explanation=(
                "Safety gate blocks automated answers over documents containing suspicious "
                "prompt directives."
            ),
            reasoning_trace=trace,
        )

    trace.append(
        TempSessionReasoningTraceStep(
            step_order=2,
            stage="Safety & Injection Gate",
            status="PASSED",
            summary="All session documents passed provenance and prompt-injection checks.",
        )
    )

    completed_ids = {d.document_id for d in docs}
    ev_rows = [
        ev
        for ev in list_evidence(db, limit=1000, temporary_session_id=session_id)
        if ev.document_id in completed_ids and (ev.evidence_text or "").strip() and ev.chunk_id
    ]
    claim_rows = [
        cl
        for cl in list_claims(db, limit=1000, temporary_session_id=session_id)
        if cl.document_id in completed_ids
    ]
    amendment_rows = list_all_amendments(db, temporary_session_id=session_id)
    rel_items = _build_session_conflict_items(db, session_id)

    doc_eff_map: dict[str, date | None] = {}
    for d in docs:
        eff_dt = d.effective_date
        if eff_dt is None:
            eff_dt, _ = resolve_document_effective_date(db, d)
        doc_eff_map[d.document_id] = eff_dt

    # Determine which docs are active as of target_date vs future/superseded
    superseded_doc_ids = {
        r.target_document_id
        for r in rel_items
        if r.relationship_type == GraphEdgeType.SUPERSEDES.value and r.target_document_id
    }
    superseded_by_am: set[str] = {
        am.target_document_id
        for am in amendment_rows
        if am.target_document_id
        and am.effective_date is not None
        and am.effective_date <= target_date
        and not am.flags
        and am.operation in {"SUPERSEDE", "REPLACE"}
        and am.scope == "full_document"
    }
    superseded_doc_ids |= superseded_by_am

    q_tokens = _tokenize_query(question)
    query_ctx = extract_query_policy_context(question)
    active_overrides = active_override_docs_for_date(docs, doc_eff_map, target_date)
    chroma_scores = (
        semantic_search_chunks(
            settings,
            query=question,
            document_ids=[d.document_id for d in docs],
            temporary_session_id=session_id,
            as_of_date=target_date,
            exclude_drafts=True,
            exclude_superseded=True,
            n_results=50,
        )
        if settings is not None
        else {}
    )
    min_lex = 2 if len(q_tokens) >= 3 else 1
    scored_claims: list[tuple[float, bool, int, ExtractedClaim, EvidenceRecord | None]] = []
    ev_by_id = {e.evidence_id: e for e in ev_rows}
    for claim in claim_rows:
        lex_score = _score_text(
            q_tokens,
            f"{claim.subject} {claim.predicate} {claim.object_value} {claim.claim_text}",
        )
        linked_ev = ev_by_id.get(claim.evidence_id)
        sem_sim = chroma_scores.get(linked_ev.chunk_id, 0.0) if linked_ev else 0.0
        if lex_score < min_lex and sem_sim < 0.45:
            continue
        combined_score = float(lex_score) + (2.0 * sem_sim if sem_sim >= 0.35 else 0.0)
        if combined_score <= 0.0:
            continue
        doc = doc_map.get(claim.document_id)
        eff = doc_eff_map.get(claim.document_id)
        is_future = eff is not None and eff > target_date
        rank = doc.authority_rank if doc else 0
        scored_claims.append(
            (combined_score, not is_future, rank, claim, ev_by_id.get(claim.evidence_id))
        )

    # Fall back to evidence span matching if claims don't directly match keywords
    scored_evidence: list[tuple[float, bool, int, EvidenceRecord]] = []
    for ev in ev_rows:
        lex_score = _score_text(q_tokens, ev.evidence_text)
        sem_sim = chroma_scores.get(ev.chunk_id, 0.0)
        if lex_score < min_lex and sem_sim < 0.45:
            continue
        combined_score = float(lex_score) + (2.0 * sem_sim if sem_sim >= 0.35 else 0.0)
        if combined_score <= 0.0:
            continue
        doc = doc_map.get(ev.document_id)
        eff = doc_eff_map.get(ev.document_id)
        is_future = eff is not None and eff > target_date
        rank = doc.authority_rank if doc else 0
        scored_evidence.append((combined_score, not is_future, rank, ev))

    if not scored_claims and not scored_evidence:
        trace.append(
            TempSessionReasoningTraceStep(
                step_order=3,
                stage="Evidence Retrieval",
                status="FLAGGED",
                summary="Zero matching claims or evidence spans found inside temporary session.",
            )
        )
        return TempSessionAskResponse(
            session_id=session_id,
            question=question,
            as_of_date=target_date,
            temporal_mode=temporal_mode,
            answer=(
                f"TruthGuard found insufficient evidence in this session to answer '{question}'. "
                "None of the uploaded session documents contain grounded spans matching your query."
            ),
            classification="INSUFFICIENT_EVIDENCE",
            confidence=0.1,
            abstention_reason="NO_EVIDENCE",
            uncertainty_explanation="No matching evidence spans found in uploaded temporary files.",
            detected_conflicts=[c for c in rel_items if c.relationship_type in _CONFLICT_REL_TYPES],
            reasoning_trace=trace,
        )

    scored_claims.sort(
        key=lambda item: (
            item[1],  # active as of target_date first
            item[0],  # keyword relevance
            item[2],  # authority rank
            doc_eff_map.get(item[3].document_id) or date.min,
        ),
        reverse=True,
    )
    scored_evidence.sort(
        key=lambda item: (
            item[1],
            item[0],
            item[2],
            doc_eff_map.get(item[3].document_id) or date.min,
        ),
        reverse=True,
    )

    active_ev_items: list[TempSessionSourceEvidenceItem] = []
    exception_context_items: list[TempSessionSourceEvidenceItem] = []
    exception_prereqs: dict[str, str] = {}
    satisfied_conditions: list[str] = []
    not_satisfied_conditions: list[str] = []
    exception_status: str | None = None
    not_applicable_exc_quote: str | None = None
    seen_ev_ids: set[str] = set()
    active_claims: list[ExtractedClaim] = []
    future_excluded_docs: set[str] = set()
    missing_emp_cat = False
    cto_missing_exception = False
    applicable_ev_ids: set[str] = set()
    exception_ev_ids: set[str] = set()

    for _score, is_active, rank, cl, ev in scored_claims:
        doc = doc_map.get(cl.document_id)
        if doc is None:
            continue
        if not is_active:
            future_excluded_docs.add(doc.filename)
            continue
        ev_text = ev.evidence_text if ev is not None else cl.claim_text
        app = evaluate_provision_applicability(
            ev_text,
            doc=doc,
            eff_date=doc_eff_map.get(doc.document_id),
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
                    not_applicable_exc_quote = ev_text
            if (
                app.include_as_exception_context
                and ev is not None
                and ev.evidence_id not in seen_ev_ids
            ):
                exception_status = "UNRESOLVED"
                seen_ev_ids.add(ev.evidence_id)
                exception_ev_ids.add(ev.evidence_id)
                exception_prereqs.update(app.prerequisite_statuses)
                satisfied_conditions.extend(app.satisfied_conditions)
                exception_context_items.append(
                    TempSessionSourceEvidenceItem(
                        evidence_id=ev.evidence_id,
                        document_id=doc.document_id,
                        filename=doc.filename,
                        page_number=ev.page_number,
                        quote=ev.evidence_text,
                        stance="CONTEXT",
                        effective_date=doc_eff_map.get(doc.document_id),
                        authority_rank=rank,
                        evidence_group="CONDITIONAL_EXCEPTIONS",
                    )
                )
            continue
        active_claims.append(cl)
        satisfied_conditions.extend(app.satisfied_conditions)
        if app.missing_employment_category:
            missing_emp_cat = True
        if app.role == "EXCEPTION":
            exception_status = "APPLICABLE"
            exception_prereqs.update(app.prerequisite_statuses)
        if ev and ev.evidence_id not in seen_ev_ids:
            seen_ev_ids.add(ev.evidence_id)
            applicable_ev_ids.add(ev.evidence_id)
            if app.role == "EXCEPTION":
                exception_ev_ids.add(ev.evidence_id)
            stance = "SUPERSEDED" if doc.document_id in superseded_doc_ids else "SUPPORTS"
            ev_group = (
                "CONDITIONAL_EXCEPTIONS"
                if app.role == "EXCEPTION"
                else ("APPLICABLE_AMENDMENTS" if rank >= 70 else "GOVERNING_RULE")
            )
            active_ev_items.append(
                TempSessionSourceEvidenceItem(
                    evidence_id=ev.evidence_id,
                    document_id=doc.document_id,
                    filename=doc.filename,
                    page_number=ev.page_number,
                    quote=ev.evidence_text,
                    stance=stance,
                    effective_date=doc_eff_map.get(doc.document_id),
                    authority_rank=rank,
                    evidence_group=ev_group,
                )
            )

    for _score, is_active, rank, ev in scored_evidence[:12]:
        doc = doc_map.get(ev.document_id)
        if doc is None:
            continue
        if not is_active:
            future_excluded_docs.add(doc.filename)
            continue
        app = evaluate_provision_applicability(
            ev.evidence_text,
            doc=doc,
            eff_date=doc_eff_map.get(doc.document_id),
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
                exception_context_items.append(
                    TempSessionSourceEvidenceItem(
                        evidence_id=ev.evidence_id,
                        document_id=doc.document_id,
                        filename=doc.filename,
                        page_number=ev.page_number,
                        quote=ev.evidence_text,
                        stance="CONTEXT",
                        effective_date=doc_eff_map.get(doc.document_id),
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
        if ev.evidence_id not in seen_ev_ids:
            seen_ev_ids.add(ev.evidence_id)
            applicable_ev_ids.add(ev.evidence_id)
            if app.role == "EXCEPTION":
                exception_ev_ids.add(ev.evidence_id)
            stance = "SUPERSEDED" if doc.document_id in superseded_doc_ids else "CONTEXT"
            ev_group = (
                "CONDITIONAL_EXCEPTIONS"
                if app.role == "EXCEPTION"
                else ("APPLICABLE_AMENDMENTS" if rank >= 70 else "GOVERNING_RULE")
            )
            active_ev_items.append(
                TempSessionSourceEvidenceItem(
                    evidence_id=ev.evidence_id,
                    document_id=doc.document_id,
                    filename=doc.filename,
                    page_number=ev.page_number,
                    quote=ev.evidence_text,
                    stance=stance,
                    effective_date=doc_eff_map.get(doc.document_id),
                    authority_rank=rank,
                    evidence_group=ev_group,
                )
            )

    # Filter session conflicts strictly to ACTIVE_CONFLICT relationships relevant to this query
    matched_doc_ids = {item.document_id for item in active_ev_items} | {
        c.document_id for c in active_claims
    }
    raw_rel_rows = list_all_relationships(db, temporary_session_id=session_id)
    raw_rel_meta_by_id = {r.relationship_id: r.relationship_metadata for r in raw_rel_rows}
    ev_quotes = [item.quote for item in active_ev_items]
    relevant_conflicts = [
        rel
        for rel in rel_items
        if (
            not matched_doc_ids
            or rel.source_document_id in matched_doc_ids
            or rel.target_document_id in matched_doc_ids
        )
        and is_active_relevant_conflict(
            rel_type=rel.relationship_type,
            rel_meta=raw_rel_meta_by_id.get(rel.relationship_id),
            explanation=rel.explanation,
            src_doc=doc_map.get(rel.source_document_id or ""),
            tgt_doc=doc_map.get(rel.target_document_id or ""),
            src_eff=doc_eff_map.get(rel.source_document_id or ""),
            tgt_eff=doc_eff_map.get(rel.target_document_id or ""),
            as_of_date=target_date,
            query_ctx=query_ctx,
            superseded_doc_ids=superseded_doc_ids,
            active_overrides=active_overrides,
            query_text=question,
            evidence_quotes=ev_quotes,
        )
    ]

    contradicting_ev_items: list[TempSessionSourceEvidenceItem] = []
    if relevant_conflicts:
        conflict_doc_ids = {
            did
            for rel in relevant_conflicts
            for did in (rel.source_document_id, rel.target_document_id)
            if did
        }
        for item in active_ev_items:
            if item.document_id in conflict_doc_ids and item.stance != "SUPERSEDED":
                contradicting_ev_items.append(
                    item.model_copy(
                        update={"stance": "CONTRADICTS", "evidence_group": "CONFLICTING_EVIDENCE"}
                    )
                )

    trace.append(
        TempSessionReasoningTraceStep(
            step_order=3,
            stage=f"Temporal Filtering ({temporal_mode} as of {target_date.isoformat()})",
            status="PASSED",
            summary=(
                f"Retained {len(active_ev_items)} active evidence span(s) on "
                f"{target_date.isoformat()}; excluded {len(future_excluded_docs)} "
                "future-effective document(s)."
            ),
        )
    )

    from app.services.kb_chat import _select_diverse_evidence

    non_superseded = [e for e in active_ev_items if e.stance != "SUPERSEDED"]
    if not non_superseded and active_ev_items:
        non_superseded = active_ev_items
    non_superseded.sort(
        key=lambda e: (
            e.evidence_id not in exception_ev_ids,
            e.authority_rank,
            e.effective_date or date.min,
        ),
        reverse=True,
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

    if not active_ev_items and future_excluded_docs:
        classification = "TEMPORALLY_INVALID"
        abstention_reason: str | None = "DATE_UNRESOLVED"
        confidence = 0.72
        answer = (
            f"As of {target_date.isoformat()}, matching provisions only appear in document(s) "
            f"with later effective dates ({', '.join(sorted(future_excluded_docs))}). "
            "No active rule applies yet on this date."
        )
        uncertainty_explanation = (
            f"All matching provisions take effect after {target_date.isoformat()}."
        )
        active_rule_summary = None
    elif not non_superseded:
        classification = "INSUFFICIENT_EVIDENCE"
        abstention_reason = "NO_EVIDENCE"
        confidence = 0.25
        answer = (
            f"As of {target_date.isoformat()}, no active applicable policy provision in this "
            f"session matches your stated conditions for '{question}'."
        )
        uncertainty_explanation = (
            "No active applicable policy provisions matched the query conditions."
        )
        active_rule_summary = None
    elif relevant_conflicts:
        classification = "CONTRADICTED"
        abstention_reason = None
        confidence = 0.88
        lead_doc = non_superseded[0] if non_superseded else active_ev_items[0]
        conflict_desc = "; ".join(c.explanation for c in relevant_conflicts[:2])
        answer = (
            f"Conflict detected as of {target_date.isoformat()} across session documents. "
            f"Highest-authority source ({lead_doc.filename}, rank {lead_doc.authority_rank}): "
            f'"{lead_doc.quote[:220]}" | Conflict detail: {conflict_desc}'
        )
        uncertainty_explanation = (
            f"{len(relevant_conflicts)} conflicting or stale cross-document claim(s) "
            "require attention."
        )
        active_rule_summary = (
            f"{lead_doc.filename} (effective {lead_doc.effective_date or 'unspecified'})"
        )
    elif missing_emp_cat and query_ctx.employment_category is None:
        classification = "UNRESOLVED"
        abstention_reason = "MISSING_EMPLOYMENT_CATEGORY"
        confidence = 0.65
        lead = lead_general_item or non_superseded[0]
        eff_label = lead.effective_date.isoformat() if lead.effective_date else "date not specified"
        exc_note = (
            f" Potential carve-out exception ({lead_exception_item.filename}): "
            f"{lead_exception_item.quote}"
            if lead_exception_item is not None
            else ""
        )
        answer = (
            f"Clarification required: Please confirm whether you are a full-time employee. "
            f"Under {lead.filename} (effective {eff_label}, authority rank {lead.authority_rank}), "
            f"the applicable full-time rule states: {lead.quote}{exc_note}"
        )
        uncertainty_explanation = (
            "Employment category (full-time vs part-time/contractor) "
            "is not established in the query."
        )
        active_rule_summary = f"{lead.filename} (p.{lead.page_number or 1}, effective {eff_label})"
    else:
        classification = "SUPPORTED"
        abstention_reason = None
        confidence = 0.90 if active_claims else 0.78
        lead = lead_general_item or non_superseded[0]
        eff_label = lead.effective_date.isoformat() if lead.effective_date else "date not specified"
        cto_note = (
            " Note: a narrow role-based carve-out exception requires documented "
            "written CTO approval, which was not established."
            if cto_missing_exception
            else ""
        )
        answer = (
            f"Based on {lead.filename} (effective {eff_label}, authority rank "
            f"{lead.authority_rank}): {lead.quote}{cto_note}"
        )
        uncertainty_explanation = (
            "Supported cleanly by active session evidence with zero detected contradictions."
        )
        active_rule_summary = f"{lead.filename} (p.{lead.page_number or 1}, effective {eff_label})"

    trace.append(
        TempSessionReasoningTraceStep(
            step_order=4,
            stage="Conflict & Authority Synthesis",
            status="FLAGGED" if relevant_conflicts else "PASSED",
            summary=(
                f"Decision={classification}, supporting={len(non_superseded)}, "
                f"conflicts={len(relevant_conflicts)}."
            ),
        )
    )

    llm_provider: str | None = (
        settings.LLM_PROVIDER
        if settings is not None and settings.execution_mode is ExecutionMode.LIVE_LLM
        else "deterministic"
    )
    llm_model: str | None = (
        settings.active_llm_model
        if settings is not None and settings.execution_mode is ExecutionMode.LIVE_LLM
        else "rule-based-deterministic"
    )
    llm_status: Literal["LIVE_SYNTHESIS", "FALLBACK_ERROR", "DETERMINISTIC", "SKIPPED"] = (
        "DETERMINISTIC"
        if settings is None or settings.execution_mode is not ExecutionMode.LIVE_LLM
        else "SKIPPED"
    )
    llm_error: str | None = None

    lead_quote_for_answer: str | None = None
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
    deduped_supporting = deduplicate_evidence_items(non_superseded + exception_context_items)
    deduped_contradicting = deduplicate_evidence_items(contradicting_ev_items)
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
        abstention_reason=abstention_reason,
        lead_quote=lead_quote_for_answer,
        conflict_count=len(relevant_conflicts),
        exception_quote=exc_quote_for_analysis,
        has_unresolved_exception=has_unresolved_exc,
        structured_analysis=structured_analysis,
    )

    if settings is not None and settings.execution_mode is ExecutionMode.LIVE_LLM:
        try:
            llm_client = create_llm_client(settings)
            llm_model = llm_client.model_name
            llm_provider = (
                "gemini" if llm_model.lower().startswith("gemini") else settings.LLM_PROVIDER
            )
            if classification == "CONTRADICTED":
                verdict = VerificationDecision.CONTRADICTED
            elif classification in {"UNRESOLVED", "INSUFFICIENT_EVIDENCE", "TEMPORALLY_INVALID"}:
                verdict = VerificationDecision.UNRESOLVED
            else:
                verdict = VerificationDecision.VERIFIED
            verified_facts = {
                "as_of_date": target_date.isoformat(),
                "temporal_mode": temporal_mode,
                "classification": classification,
                "decision": decision_label,
                "abstention_reason": abstention_reason,
                "structured_analysis": structured_analysis,
                "conditional_exceptions": [
                    {
                        "filename": item.filename,
                        "page_number": item.page_number,
                        "effective_date": (
                            item.effective_date.isoformat() if item.effective_date else None
                        ),
                        "authority_rank": item.authority_rank,
                        "quote": item.quote,
                    }
                    for item in exception_context_items[:6]
                ],
                "supporting_evidence": [
                    {
                        "filename": item.filename,
                        "page_number": item.page_number,
                        "effective_date": (
                            item.effective_date.isoformat() if item.effective_date else None
                        ),
                        "authority_rank": item.authority_rank,
                        "evidence_group": item.evidence_group,
                        "quote": item.quote,
                    }
                    for item in deduped_supporting[:10]
                ],
                "detected_conflicts": [
                    {
                        "relationship_type": c.relationship_type,
                        "source_filename": c.source_filename,
                        "target_filename": c.target_filename,
                        "explanation": c.explanation,
                    }
                    for c in relevant_conflicts[:4]
                ],
            }
            draft = llm_client.generate_explanation(question, verdict, verified_facts)
            if draft.explanation.strip():
                answer = draft.explanation.strip()
            llm_status = "LIVE_SYNTHESIS"
            trace.append(
                TempSessionReasoningTraceStep(
                    step_order=5,
                    stage=f"LLM Grounded Synthesis ({llm_client.model_name})",
                    status="PASSED",
                    summary=f"Generated grounded answer using {llm_client.model_name}.",
                )
            )
        except LLMClientError as exc:
            llm_status = "FALLBACK_ERROR"
            llm_error = exc.message
            trace.append(
                TempSessionReasoningTraceStep(
                    step_order=5,
                    stage="LLM Grounded Synthesis Fallback",
                    status="FLAGGED",
                    summary=(
                        f"Live LLM unavailable ({exc.message}); preserved deterministic answer."
                    ),
                )
            )

    logger.info(
        "ask_temp_session_resolved",
        session_id=session_id,
        query_intent=query_ctx.topic,
        candidate_count=len(scored_claims) + len(scored_evidence),
        final_evidence_count=len(deduped_supporting),
        missing_attributes=structured_analysis.get("unknown_attributes", []),
        exception_prerequisites=exception_prereqs,
        abstention_reason=abstention_reason,
        decision=decision_label,
    )

    return TempSessionAskResponse(
        session_id=session_id,
        question=question,
        as_of_date=target_date,
        temporal_mode=temporal_mode,
        answer=answer,
        classification=classification,
        confidence=confidence,
        abstention_reason=abstention_reason,
        uncertainty_explanation=uncertainty_explanation,
        active_rule_summary=active_rule_summary,
        supporting_evidence=deduped_supporting[:6],
        contradicting_evidence=deduped_contradicting[:6],
        detected_conflicts=relevant_conflicts,
        reasoning_trace=trace,
        llm_provider=llm_provider,
        llm_model=llm_model,
        llm_status=llm_status,
        llm_error=llm_error,
        decision=decision_label,
        answer_completeness=structured_analysis.get("answer_completeness"),
        short_answer=short_ans,
        detailed_explanation=answer,
        structured_analysis=structured_analysis,
    )


def compare_temp_session_documents(
    db: Session,
    *,
    session_id: str,
    as_of_date: date | None,
    user: AuthenticatedUser,
) -> TempSessionCompareResponse:
    """Run or inspect cross-document comparison results strictly within one temp session."""
    _ = _get_owned_active_session(db, session_id, user)
    docs = list_documents_all(db, temporary_session_id=session_id)
    if len(docs) >= 2:
        analyze_and_persist_document_relationships(
            db, as_of_date=as_of_date, temporary_session_id=session_id
        )
    items = _build_session_conflict_items(db, session_id)
    conflict_count = sum(1 for r in items if r.relationship_type in _CONFLICT_REL_TYPES)
    supersession_count = sum(1 for r in items if r.relationship_type in _SUPERSESSION_REL_TYPES)
    duplicate_count = sum(
        1 for r in items if r.relationship_type == GraphEdgeType.DUPLICATE_OF.value
    )
    agreement_count = sum(
        1 for r in items if r.relationship_type == GraphEdgeType.AGREES_WITH.value
    )
    return TempSessionCompareResponse(
        session_id=session_id,
        as_of_date=as_of_date,
        document_count=len(docs),
        conflict_count=conflict_count,
        supersession_count=supersession_count,
        duplicate_count=duplicate_count,
        agreement_count=agreement_count,
        relationships=items,
    )


def list_temp_session_evidence(
    db: Session,
    *,
    session_id: str,
    user: AuthenticatedUser,
    offset: int = 0,
    limit: int = 50,
) -> EvidenceListResponse:
    """List extracted evidence records strictly scoped to an owned temporary session."""
    _ = _get_owned_active_session(db, session_id, user)
    records = list_evidence(
        db,
        offset=offset,
        limit=limit,
        temporary_session_id=session_id,
    )
    total = count_evidence(db, temporary_session_id=session_id)
    return EvidenceListResponse(
        items=[_to_evidence_schema(record) for record in records],
        total=total,
        offset=offset,
        limit=limit,
    )


def list_temp_session_claims(
    db: Session,
    *,
    session_id: str,
    user: AuthenticatedUser,
    offset: int = 0,
    limit: int = 50,
) -> ClaimListResponse:
    """List extracted claims strictly scoped to an owned temporary session."""
    _ = _get_owned_active_session(db, session_id, user)
    records = list_claims(
        db,
        offset=offset,
        limit=limit,
        temporary_session_id=session_id,
    )
    total = count_claims(db, temporary_session_id=session_id)
    return ClaimListResponse(
        items=[_to_claim_response(record) for record in records],
        total=total,
        offset=offset,
        limit=limit,
    )


def clear_temp_session(
    db: Session,
    settings: Settings,
    *,
    session_id: str,
    user: AuthenticatedUser,
) -> TempSessionClearResponse:
    """Atomically delete a temporary session, its uploaded files, and its scoped DB rows."""
    session = _get_owned_active_session(db, session_id, user)
    docs = list_documents_all(db, temporary_session_id=session_id)
    doc_count = len(docs)

    session_upload_dir = Path(settings.UPLOAD_DIR) / "temp_sessions" / session_id
    deleted_files = 0
    if session_upload_dir.exists():
        deleted_files = sum(1 for p in session_upload_dir.rglob("*") if p.is_file())
        shutil.rmtree(session_upload_dir, ignore_errors=True)

    # Clear documents and session row (cascades versions, chunks, evidence, claims, rels)
    deleted_vectors = delete_session_vectors(settings, session_id)
    for doc in docs:
        db.delete(doc)
    db.flush()
    db.delete(session)
    db.commit()

    return TempSessionClearResponse(
        session_id=session_id,
        deleted_documents=doc_count,
        deleted_files=deleted_files,
        message=(
            f"Cleared temporary session {session_id}: removed {doc_count} document(s), "
            f"{deleted_vectors} vector(s), and {deleted_files} disk file(s) without "
            "affecting the permanent knowledge base."
        ),
    )
