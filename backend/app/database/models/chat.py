"""SQLAlchemy ORM models for persistent multi-turn AI chat history."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.models.document import utc_now


class ChatConversation(Base):
    """Persistent user-owned chat thread for continuous policy Q&A."""

    __tablename__ = "chat_conversations"
    __table_args__ = (
        Index("ix_chat_conversations_owner_user_id", "owner_user_id"),
        Index("ix_chat_conversations_updated_at", "updated_at"),
    )

    conversation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="New Conversation")
    owner_user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    owner_username: Mapped[str] = mapped_column(String(100), nullable=False)
    temporary_session_id: Mapped[str | None] = mapped_column(
        ForeignKey("temporary_sessions.session_id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    messages: Mapped[list[ChatMessage]] = relationship(
        "ChatMessage",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="ChatMessage.created_at.asc()",
    )


class ChatMessage(Base):
    """Individual user or assistant message inside a persistent ChatConversation."""

    __tablename__ = "chat_messages"
    __table_args__ = (
        Index("ix_chat_messages_conversation_id", "conversation_id"),
        Index("ix_chat_messages_created_at", "created_at"),
    )

    message_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("chat_conversations.conversation_id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    reasoning_id: Mapped[str | None] = mapped_column(String(36), nullable=True, default=None)
    verification_status: Mapped[str | None] = mapped_column(
        String(50), nullable=True, default=None
    )
    abstention_reason: Mapped[str | None] = mapped_column(String(80), nullable=True, default=None)
    citations_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    conversation: Mapped[ChatConversation] = relationship(
        "ChatConversation", back_populates="messages"
    )
