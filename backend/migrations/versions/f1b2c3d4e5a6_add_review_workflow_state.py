"""Add review_workflow_states table for reviewer assignment and decision history.

Revision ID: f1b2c3d4e5a6
Revises: e7a1c3f49b12
Create Date: 2026-12-22 12:30:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f1b2c3d4e5a6"
down_revision = "e7a1c3f49b12"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "review_workflow_states",
        sa.Column("review_id", sa.String(length=36), nullable=False),
        sa.Column(
            "workflow_status",
            sa.String(length=20),
            nullable=False,
            server_default="PENDING",
        ),
        sa.Column("assigned_reviewer_id", sa.String(length=36), nullable=True),
        sa.Column("assigned_reviewer_username", sa.String(length=120), nullable=True),
        sa.Column("decision_history", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["review_id"],
            ["human_review_cases.review_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["assigned_reviewer_id"], ["users.user_id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("review_id"),
    )


def downgrade() -> None:
    op.drop_table("review_workflow_states")
