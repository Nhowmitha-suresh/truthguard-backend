"""Add persistent chat_conversations and chat_messages tables.

Revision ID: d4e8f1a9b2c3
Revises: c9a4d7e21b80
Create Date: 2026-12-18 16:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d4e8f1a9b2c3"
down_revision = "c9a4d7e21b80"
branch_labels = None
depends_on = None


def _ensure_index(inspector: sa.Inspector, table: str, index_name: str, cols: list[str]) -> None:
    existing_idx = {idx["name"] for idx in inspector.get_indexes(table)}
    if index_name not in existing_idx:
        op.create_index(index_name, table, cols)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "chat_conversations" not in existing_tables:
        op.create_table(
            "chat_conversations",
            sa.Column("conversation_id", sa.String(length=36), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("owner_user_id", sa.String(length=36), nullable=False),
            sa.Column("owner_username", sa.String(length=100), nullable=False),
            sa.Column("temporary_session_id", sa.String(length=36), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["temporary_session_id"],
                ["temporary_sessions.session_id"],
                ondelete="SET NULL",
            ),
            sa.PrimaryKeyConstraint("conversation_id"),
        )
    else:
        conv_cols = {c["name"] for c in inspector.get_columns("chat_conversations")}
        required_conv = {
            "conversation_id",
            "title",
            "owner_user_id",
            "owner_username",
            "temporary_session_id",
            "created_at",
            "updated_at",
        }
        missing_conv = required_conv - conv_cols
        if missing_conv:
            raise RuntimeError(
                f"Existing chat_conversations table missing columns: {sorted(missing_conv)}"
            )

    _ensure_index(
        inspector,
        "chat_conversations",
        "ix_chat_conversations_owner_user_id",
        ["owner_user_id"],
    )
    _ensure_index(
        inspector,
        "chat_conversations",
        "ix_chat_conversations_updated_at",
        ["updated_at"],
    )

    if "chat_messages" not in existing_tables:
        op.create_table(
            "chat_messages",
            sa.Column("message_id", sa.String(length=36), nullable=False),
            sa.Column("conversation_id", sa.String(length=36), nullable=False),
            sa.Column("role", sa.String(length=20), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("reasoning_id", sa.String(length=36), nullable=True),
            sa.Column("verification_status", sa.String(length=50), nullable=True),
            sa.Column("abstention_reason", sa.String(length=80), nullable=True),
            sa.Column("citations_json", sa.JSON(), nullable=False),
            sa.Column("metadata_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["conversation_id"],
                ["chat_conversations.conversation_id"],
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("message_id"),
        )
    else:
        msg_cols = {c["name"] for c in inspector.get_columns("chat_messages")}
        required_msg = {
            "message_id",
            "conversation_id",
            "role",
            "content",
            "reasoning_id",
            "verification_status",
            "abstention_reason",
            "citations_json",
            "metadata_json",
            "created_at",
        }
        missing_msg = required_msg - msg_cols
        if missing_msg:
            raise RuntimeError(
                f"Existing chat_messages table missing columns: {sorted(missing_msg)}"
            )

    _ensure_index(
        inspector,
        "chat_messages",
        "ix_chat_messages_conversation_id",
        ["conversation_id"],
    )
    _ensure_index(
        inspector,
        "chat_messages",
        "ix_chat_messages_created_at",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_chat_messages_created_at", table_name="chat_messages")
    op.drop_index("ix_chat_messages_conversation_id", table_name="chat_messages")
    op.drop_table("chat_messages")
    op.drop_index("ix_chat_conversations_updated_at", table_name="chat_conversations")
    op.drop_index("ix_chat_conversations_owner_user_id", table_name="chat_conversations")
    op.drop_table("chat_conversations")
