"""Direct LLM conversation and operational provider status endpoints."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.health import get_app_settings
from app.config import Settings
from app.database.models.chat import ChatConversation, ChatMessage
from app.database.session import get_db
from app.exceptions import LLMClientError
from app.llm.factory import create_llm_client
from app.llm.telemetry import get_llm_telemetry_snapshot
from app.logging_config import get_logger
from app.repositories.documents import list_documents_all
from app.schemas.enums import ExecutionMode, ProcessingStatus
from app.schemas.llm import (
    ChatConversationCreateRequest,
    ChatConversationDetailResponse,
    ChatConversationListResponse,
    ChatConversationSummary,
    ChatConversationUpdateRequest,
    ChatMessageResponse,
    LLMChatMessage,
    LLMChatRequest,
    LLMChatResponse,
    LLMConnectionTestResponse,
    LLMProviderStatusResponse,
)
from app.schemas.temp_sessions import TempSessionSourceEvidenceItem
from app.security.auth import AuthenticatedUser, get_current_user
from app.services.document_access import assert_document_access, get_accessible_document_ids
from app.services.kb_chat import answer_policy_question_from_kb, should_use_kb_retrieval
from app.services.temp_sessions import _get_owned_active_session

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/llm", tags=["llm"])


@router.get(
    "/status",
    response_model=LLMProviderStatusResponse,
    summary="Inspect non-secret LLM provider operational status and telemetry",
)
def llm_status_endpoint(
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> LLMProviderStatusResponse:
    snap = get_llm_telemetry_snapshot(settings)
    return LLMProviderStatusResponse(**snap)


@router.post(
    "/test-connection",
    response_model=LLMConnectionTestResponse,
    summary="Execute a real minimal inference probe against the configured LLM provider",
)
def test_llm_connection_endpoint(
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> LLMConnectionTestResponse:
    checked_at = datetime.now(UTC)
    if settings.execution_mode is ExecutionMode.DETERMINISTIC:
        return LLMConnectionTestResponse(
            connected=False,
            provider="deterministic",
            model="rule-based-deterministic",
            execution_mode="deterministic",
            connection_status="DETERMINISTIC",
            latency_ms=0,
            response_preview=None,
            error="System is running in Deterministic test mode; live inference is disabled.",
            checked_at=checked_at,
        )

    snap = get_llm_telemetry_snapshot(settings)
    try:
        client = create_llm_client(settings)
        res = client.chat(
            [{"role": "user", "content": "Reply with exactly: OK"}],
            system_prompt="Respond briefly to confirm API connectivity.",
        )
        return LLMConnectionTestResponse(
            connected=True,
            provider=res.provider,
            model=res.model,
            execution_mode=res.execution_mode.value,
            connection_status="CONNECTED",
            latency_ms=res.latency_ms,
            response_preview=res.reply[:120],
            error=None,
            checked_at=datetime.now(UTC),
        )
    except LLMClientError as exc:
        logger.warning("llm_connection_probe_failed", error=exc.message[:250])
        return LLMConnectionTestResponse(
            connected=False,
            provider=str(snap["active_provider"]),
            model=str(snap["configured_model"]),
            execution_mode=settings.execution_mode.value,
            connection_status="ERROR",
            latency_ms=0,
            response_preview=None,
            error=exc.message,
            checked_at=datetime.now(UTC),
        )


def _ensure_chat_tables(db: Session) -> None:
    bind = db.get_bind()
    ChatConversation.__table__.create(bind=bind, checkfirst=True)
    ChatMessage.__table__.create(bind=bind, checkfirst=True)


def _get_owned_conversation(
    db: Session,
    conversation_id: str,
    user: AuthenticatedUser,
) -> ChatConversation:
    conv = db.get(ChatConversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    if conv.owner_user_id != user.user_id:
        raise HTTPException(status_code=403, detail="Access denied to another user's conversation.")
    return conv


def _serialize_chat_message(msg: ChatMessage) -> ChatMessageResponse:
    cits = [TempSessionSourceEvidenceItem.model_validate(c) for c in (msg.citations_json or [])]
    meta = msg.metadata_json or {}
    raw_rt = meta.get("response_time_ms")
    response_time_ms = int(raw_rt) if isinstance(raw_rt, (int, float)) else None
    return ChatMessageResponse(
        message_id=msg.message_id,
        conversation_id=msg.conversation_id,
        role=msg.role,  # type: ignore[arg-type]
        content=msg.content,
        verification_status=msg.verification_status,
        abstention_reason=msg.abstention_reason,
        citations=cits,
        response_time_ms=response_time_ms,
        created_at=msg.created_at,
    )


@router.post(
    "/conversations",
    response_model=ChatConversationSummary,
    summary="Create a persistent multi-turn conversation thread",
)
def create_conversation_endpoint(
    payload: ChatConversationCreateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatConversationSummary:
    if payload.temporary_session_id:
        _get_owned_active_session(db, payload.temporary_session_id, user)
    now = datetime.now(UTC)
    conv = ChatConversation(
        conversation_id=str(uuid4()),
        title=payload.title.strip() or "New Conversation",
        owner_user_id=user.user_id,
        owner_username=user.username,
        temporary_session_id=payload.temporary_session_id,
        created_at=now,
        updated_at=now,
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return ChatConversationSummary(
        conversation_id=conv.conversation_id,
        title=conv.title,
        temporary_session_id=conv.temporary_session_id,
        message_count=0,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


@router.get(
    "/conversations",
    response_model=ChatConversationListResponse,
    summary="List persistent conversations owned by the current user",
)
def list_conversations_endpoint(
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatConversationListResponse:
    _ensure_chat_tables(db)
    convs = list(
        db.scalars(
            select(ChatConversation)
            .where(ChatConversation.owner_user_id == user.user_id)
            .order_by(ChatConversation.updated_at.desc())
        ).all()
    )
    items = [
        ChatConversationSummary(
            conversation_id=c.conversation_id,
            title=c.title,
            temporary_session_id=c.temporary_session_id,
            message_count=len(c.messages),
            created_at=c.created_at,
            updated_at=c.updated_at,
        )
        for c in convs
    ]
    return ChatConversationListResponse(items=items, total=len(items))


@router.get(
    "/conversations/{conversation_id}",
    response_model=ChatConversationDetailResponse,
    summary="Retrieve a persistent conversation and its chronological messages",
)
def get_conversation_endpoint(
    conversation_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatConversationDetailResponse:
    conv = _get_owned_conversation(db, conversation_id, user)
    msgs = [_serialize_chat_message(m) for m in conv.messages]
    return ChatConversationDetailResponse(
        conversation_id=conv.conversation_id,
        title=conv.title,
        temporary_session_id=conv.temporary_session_id,
        message_count=len(msgs),
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=msgs,
    )


@router.patch(
    "/conversations/{conversation_id}",
    response_model=ChatConversationSummary,
    summary="Rename a persistent conversation owned by the current user",
)
def rename_conversation_endpoint(
    conversation_id: str,
    payload: ChatConversationUpdateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatConversationSummary:
    conv = _get_owned_conversation(db, conversation_id, user)
    conv.title = payload.title.strip()[:200] or "New Conversation"
    conv.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(conv)
    return ChatConversationSummary(
        conversation_id=conv.conversation_id,
        title=conv.title,
        temporary_session_id=conv.temporary_session_id,
        message_count=len(conv.messages),
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


@router.delete(
    "/conversations/{conversation_id}",
    summary="Delete a persistent conversation owned by the current user",
)
def delete_conversation_endpoint(
    conversation_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    conv = _get_owned_conversation(db, conversation_id, user)
    db.delete(conv)
    db.commit()
    return {"status": "deleted", "conversation_id": conversation_id}


def _resolve_followup_query(question: str, history: list[LLMChatMessage]) -> str:
    """Resolve short follow-up prompts using prior user turn context for fresh KB retrieval."""
    stripped = (question or "").strip()
    if len(stripped.split()) <= 5 and len(history) >= 2:
        prev_user = next(
            (m.content.strip() for m in reversed(history[:-1]) if m.role == "user"),
            "",
        )
        if prev_user:
            return f"{prev_user} — Follow-up: {stripped}"
    return stripped


@router.post(
    "/chat",
    response_model=LLMChatResponse,
    summary="Send a multi-turn general AI or policy-grounded chat request to the active LLM",
)
def llm_chat_endpoint(
    payload: LLMChatRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> LLMChatResponse:
    req_start = time.perf_counter()
    last_user_msg = next(
        (m.content.strip() for m in reversed(payload.messages) if m.role == "user"),
        "",
    )
    _ensure_chat_tables(db)
    conv: ChatConversation | None = None
    if payload.conversation_id:
        conv = _get_owned_conversation(db, payload.conversation_id, user)
    elif last_user_msg:
        conv = ChatConversation(
            conversation_id=str(uuid4()),
            owner_user_id=user.user_id,
            owner_username=user.username,
            title=last_user_msg[:80],
            temporary_session_id=payload.session_id,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        db.add(conv)
        db.flush()

    if conv is not None and last_user_msg:
        user_row = ChatMessage(
            message_id=str(uuid4()),
            conversation_id=conv.conversation_id,
            role="user",
            content=last_user_msg,
            created_at=datetime.now(UTC),
        )
        db.add(user_row)
        if conv.title == "New Conversation":
            conv.title = last_user_msg[:80]
        conv.updated_at = datetime.now(UTC)
        db.commit()

    if payload.session_id:
        _get_owned_active_session(db, payload.session_id, user)
    accessible_doc_ids = get_accessible_document_ids(db, user)
    selected_doc_ids = list(dict.fromkeys(payload.selected_document_ids or []))
    session_doc_ids: set[str] = set()
    if payload.session_id:
        session_doc_ids = {
            d.document_id
            for d in list_documents_all(db, temporary_session_id=payload.session_id)
        }
    if selected_doc_ids:
        for doc_id in selected_doc_ids:
            if doc_id not in session_doc_ids:
                assert_document_access(db, user, doc_id)

    perm_docs = list_documents_all(db, temporary_session_id=None, include_temporary=False)
    if accessible_doc_ids is not None:
        perm_docs = [d for d in perm_docs if d.document_id in accessible_doc_ids]
    temp_docs = (
        list_documents_all(db, temporary_session_id=payload.session_id)
        if payload.session_id
        else []
    )
    kb_docs = perm_docs + temp_docs
    if selected_doc_ids:
        selected_set = set(selected_doc_ids)
        kb_docs = [d for d in kb_docs if d.document_id in selected_set]
    has_kb_docs = any(
        d.status == ProcessingStatus.COMPLETED.value and not d.injection_flagged for d in kb_docs
    )
    effective_query = _resolve_followup_query(last_user_msg, payload.messages)
    resp: LLMChatResponse
    if selected_doc_ids or should_use_kb_retrieval(
        effective_query, payload.messages, has_kb_docs=has_kb_docs
    ):
        try:
            resp = answer_policy_question_from_kb(
                db,
                settings,
                question=effective_query,
                as_of_date=payload.as_of_date,
                session_id=payload.session_id,
                allowed_doc_ids=accessible_doc_ids,
                selected_document_ids=selected_doc_ids,
            )
        except LLMClientError as exc:
            logger.warning("llm_policy_chat_failed", error=exc.message[:250])
            raise HTTPException(status_code=502, detail=exc.message) from exc
    else:
        try:
            client = create_llm_client(settings)
            res = client.chat(
                [{"role": m.role, "content": m.content} for m in payload.messages],
                system_prompt=payload.system_prompt,
            )
        except LLMClientError as exc:
            logger.warning("llm_chat_request_failed", error=exc.message[:250])
            raise HTTPException(status_code=502, detail=exc.message) from exc

        resp = LLMChatResponse(
            reply=res.reply,
            provider=res.provider,
            model=res.model,
            execution_mode=res.execution_mode.value,
            execution_mode_label=res.execution_mode_label,
            is_deterministic=res.execution_mode is ExecutionMode.DETERMINISTIC,
            latency_ms=res.latency_ms,
            timestamp=datetime.now(UTC),
            mode_used="GENERAL_CHAT",
        )

    total_response_ms = max(1, int(round((time.perf_counter() - req_start) * 1000)))
    resp = resp.model_copy(update={"response_time_ms": total_response_ms})

    if conv is not None:
        asst_id = str(uuid4())
        asst_row = ChatMessage(
            message_id=asst_id,
            conversation_id=conv.conversation_id,
            role="assistant",
            content=resp.reply,
            verification_status=resp.classification,
            abstention_reason=resp.abstention_reason,
            citations_json=[c.model_dump(mode="json") for c in resp.citations],
            metadata_json={
                "mode_used": resp.mode_used,
                "model": resp.model,
                "provider": resp.provider,
                "as_of_date": resp.as_of_date.isoformat() if resp.as_of_date else None,
                "detected_conflicts": [
                    c.model_dump(mode="json") for c in resp.detected_conflicts
                ],
                "decision": resp.decision,
                "short_answer": resp.short_answer,
                "detailed_explanation": resp.detailed_explanation,
                "response_time_ms": total_response_ms,
            },
            created_at=datetime.now(UTC),
        )
        db.add(asst_row)
        conv.updated_at = datetime.now(UTC)
        db.commit()
        resp = resp.model_copy(
            update={"conversation_id": conv.conversation_id, "message_id": asst_id}
        )
    return resp
