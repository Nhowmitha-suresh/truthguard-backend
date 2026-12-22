"""Add document_access_policies table for document-level IAM.

Revision ID: e7a1c3f49b12
Revises: d4e8f1a9b2c3
Create Date: 2026-12-22 11:30:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e7a1c3f49b12"
down_revision = "d4e8f1a9b2c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_access_policies",
        sa.Column("policy_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("role", sa.String(length=30), nullable=True),
        sa.Column("access_level", sa.String(length=20), nullable=False),
        sa.Column("granted_by", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "access_level IN ('READ', 'ANALYZE', 'MANAGE')",
            name="ck_doc_access_level_valid",
        ),
        sa.CheckConstraint(
            "(user_id IS NOT NULL) OR (role IS NOT NULL)",
            name="ck_doc_access_subject_present",
        ),
        sa.ForeignKeyConstraint(["document_id"], ["documents.document_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("policy_id"),
    )
    op.create_index(
        "ix_doc_access_document_id", "document_access_policies", ["document_id"], unique=False
    )
    op.create_index(
        "ix_doc_access_user_id", "document_access_policies", ["user_id"], unique=False
    )
    op.create_index("ix_doc_access_role", "document_access_policies", ["role"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_doc_access_role", table_name="document_access_policies")
    op.drop_index("ix_doc_access_user_id", table_name="document_access_policies")
    op.drop_index("ix_doc_access_document_id", table_name="document_access_policies")
    op.drop_table("document_access_policies")
