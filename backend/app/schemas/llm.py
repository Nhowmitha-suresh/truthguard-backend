"""Schemas for direct multi-turn LLM chat and operational provider telemetry."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.graph import GraphResponseSchema
from app.schemas.temp_sessions import (
    TempSessionConflictItem,
    TempSessionSourceEvidenceItem,
)


class LLMChatMessage(BaseModel):
    """Single message in a multi-turn conversation."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=16000)


class LLMChatRequest(BaseModel):
    """Request payload for direct conversational inference with the active LLM."""

    model_config = ConfigDict(extra="forbid")

    messages: list[LLMChatMessage] = Field(min_length=1, max_length=40)
    system_prompt: str | None = Field(default=None, max_length=4000)
    as_of_date: date | None = None
    session_id: str | None = None
    conversation_id: str | None = None
    selected_document_ids: list[str] | None = None


class LLMChatResponse(BaseModel):
    """Response payload from direct LLM conversation."""

    model_config = ConfigDict(extra="forbid")

    reply: str
    provider: str
    model: str
    execution_mode: str
    execution_mode_label: str
    is_deterministic: bool = False
    latency_ms: int = Field(default=0, ge=0)
    timestamp: datetime
    mode_used: Literal["GENERAL_CHAT", "POLICY_KB_GROUNDED", "POLICY_KB_ABSTAINED"] = "GENERAL_CHAT"
    classification: str | None = None
    abstention_reason: str | None = None
    as_of_date: date | None = None
    citations: list[TempSessionSourceEvidenceItem] = Field(default_factory=list)
    contradicting_evidence: list[TempSessionSourceEvidenceItem] = Field(default_factory=list)
    detected_conflicts: list[TempSessionConflictItem] = Field(default_factory=list)
    conversation_id: str | None = None
    message_id: str | None = None
    decision: str | None = None
    answer_completeness: (
        Literal["VERIFIED", "PARTIALLY_VERIFIED", "UNRESOLVED", "CONTRADICTED"] | None
    ) = None
    short_answer: str | None = None
    detailed_explanation: str | None = None
    structured_analysis: dict[str, Any] | None = None
    response_time_ms: int | None = Field(default=None, ge=0)
    selected_document_ids: list[str] = Field(default_factory=list)
    related_claims: list[dict[str, Any]] = Field(default_factory=list)
    document_versions: list[dict[str, Any]] = Field(default_factory=list)
    inline_graph: GraphResponseSchema | None = None


class ChatConversationCreateRequest(BaseModel):
    """Create a persistent multi-turn chat thread."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(default="New Conversation", min_length=1, max_length=255)
    temporary_session_id: str | None = None


class ChatConversationUpdateRequest(BaseModel):
    """Rename an existing persistent chat thread."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)


class ChatMessageResponse(BaseModel):
    """Persisted message inside a conversation."""

    model_config = ConfigDict(extra="forbid")

    message_id: str
    conversation_id: str
    role: Literal["user", "assistant"]
    content: str
    verification_status: str | None = None
    abstention_reason: str | None = None
    citations: list[TempSessionSourceEvidenceItem] = Field(default_factory=list)
    response_time_ms: int | None = Field(default=None, ge=0)
    created_at: datetime


class ChatConversationSummary(BaseModel):
    """Summary item for conversation sidebar."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    title: str
    temporary_session_id: str | None = None
    message_count: int = 0
    created_at: datetime
    updated_at: datetime


class ChatConversationDetailResponse(ChatConversationSummary):
    """Full conversation with chronological messages."""

    messages: list[ChatMessageResponse] = Field(default_factory=list)


class ChatConversationListResponse(BaseModel):
    """List of user-owned conversations."""

    model_config = ConfigDict(extra="forbid")

    items: list[ChatConversationSummary]
    total: int = Field(ge=0)


class LLMProviderStatusResponse(BaseModel):
    """Non-secret runtime status and verified inference telemetry for the LLM provider."""

    model_config = ConfigDict(extra="forbid")

    active_provider: str
    configured_model: str
    execution_mode: str
    execution_mode_label: str
    connection_status: Literal["UNVERIFIED", "CONNECTED", "ERROR", "DETERMINISTIC"]
    api_key_configured: bool
    available_providers: list[str] = Field(
        default_factory=lambda: ["gemini", "openai_compatible", "deterministic"]
    )
    last_success_at: datetime | None = None
    last_error_at: datetime | None = None
    last_error_message: str | None = None
    last_error_category: str | None = None
    total_live_calls: int = Field(default=0, ge=0)
    total_live_errors: int = Field(default=0, ge=0)


class LLMConnectionTestResponse(BaseModel):
    """Result of executing an actual minimal live inference probe against the active provider."""

    model_config = ConfigDict(extra="forbid")

    connected: bool
    provider: str
    model: str
    execution_mode: str
    connection_status: Literal["UNVERIFIED", "CONNECTED", "ERROR", "DETERMINISTIC"]
    latency_ms: int = Field(default=0, ge=0)
    response_preview: str | None = None
    error: str | None = None
    checked_at: datetime
