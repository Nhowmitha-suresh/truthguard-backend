"""add_temporary_sessions

Revision ID: c9a4d7e21b80
Revises: b7e3c91d2f40
Create Date: 2026-12-10 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9a4d7e21b80"
down_revision: str | Sequence[str] | None = "b7e3c91d2f40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create temporary_sessions table and link nullable documents.temporary_session_id FK."""
    op.create_table(
        "temporary_sessions",
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("owner_user_id", sa.String(length=36), nullable=True),
        sa.Column("owner_username", sa.String(length=120), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'CLEARED', 'EXPIRED')",
            name=op.f("ck_temporary_sessions_ck_temp_session_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.user_id"],
            name=op.f("fk_temporary_sessions_owner_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("session_id", name=op.f("pk_temporary_sessions")),
    )
    op.create_index(
        "ix_temporary_sessions_owner_user_id",
        "temporary_sessions",
        ["owner_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_temporary_sessions_owner_username",
        "temporary_sessions",
        ["owner_username"],
        unique=False,
    )
    op.create_index(
        "ix_temporary_sessions_status",
        "temporary_sessions",
        ["status"],
        unique=False,
    )

    conn = op.get_bind()
    is_sqlite = conn.dialect.name == "sqlite"
    if is_sqlite:
        op.execute(sa.text("PRAGMA foreign_keys=OFF"))
        op.execute(
            sa.text(
                "ALTER TABLE documents ADD COLUMN temporary_session_id "
                "VARCHAR(36) REFERENCES temporary_sessions(session_id) ON DELETE CASCADE"
            )
        )
        op.create_index(
            "ix_documents_temporary_session_id",
            "documents",
            ["temporary_session_id"],
            unique=False,
        )
        op.execute(sa.text("PRAGMA foreign_keys=ON"))
    else:
        with op.batch_alter_table("documents") as batch_op:
            batch_op.add_column(
                sa.Column("temporary_session_id", sa.String(length=36), nullable=True)
            )
            batch_op.create_index(
                "ix_documents_temporary_session_id",
                ["temporary_session_id"],
                unique=False,
            )
            batch_op.create_foreign_key(
                op.f("fk_documents_temporary_session_id_temporary_sessions"),
                "temporary_sessions",
                ["temporary_session_id"],
                ["session_id"],
                ondelete="CASCADE",
            )


def downgrade() -> None:
    """Drop documents.temporary_session_id FK and temporary_sessions table."""
    conn = op.get_bind()
    is_sqlite = conn.dialect.name == "sqlite"
    if is_sqlite:
        op.execute(sa.text("PRAGMA foreign_keys=OFF"))
        op.drop_index("ix_documents_temporary_session_id", table_name="documents")
        with op.batch_alter_table("documents") as batch_op:
            batch_op.drop_column("temporary_session_id")
        op.execute(sa.text("PRAGMA foreign_keys=ON"))
    else:
        with op.batch_alter_table("documents") as batch_op:
            batch_op.drop_constraint(
                op.f("fk_documents_temporary_session_id_temporary_sessions"),
                type_="foreignkey",
            )
            batch_op.drop_index("ix_documents_temporary_session_id")
            batch_op.drop_column("temporary_session_id")

    op.drop_index("ix_temporary_sessions_status", table_name="temporary_sessions")
    op.drop_index("ix_temporary_sessions_owner_username", table_name="temporary_sessions")
    op.drop_index("ix_temporary_sessions_owner_user_id", table_name="temporary_sessions")
    op.drop_table("temporary_sessions")
