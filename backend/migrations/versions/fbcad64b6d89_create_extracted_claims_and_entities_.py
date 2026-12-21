"""create extracted claims and entities tables

Revision ID: fbcad64b6d89
Revises: d0596c93cefc
Create Date: 2026-12-01 09:28:54.609967

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "fbcad64b6d89"
down_revision: Union[str, Sequence[str], None] = "d0596c93cefc"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "entities",
        sa.Column("entity_id", sa.String(length=36), nullable=False),
        sa.Column("entity_type", sa.String(length=50), nullable=False),
        sa.Column("original_name", sa.String(length=255), nullable=False),
        sa.Column("normalized_name", sa.String(length=255), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("entity_id", name=op.f("pk_entities")),
        sa.UniqueConstraint("entity_type", "normalized_name", name="uq_entity_type_normalized_name"),
    )
    op.create_index("ix_entities_entity_type", "entities", ["entity_type"], unique=False)
    op.create_index("ix_entities_normalized_name", "entities", ["normalized_name"], unique=False)
    op.create_table(
        "extracted_claims",
        sa.Column("claim_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("document_version_id", sa.String(length=36), nullable=False),
        sa.Column("evidence_id", sa.String(length=36), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("predicate", sa.String(length=120), nullable=False),
        sa.Column("object_value", sa.Text(), nullable=False),
        sa.Column("claim_text", sa.Text(), nullable=False),
        sa.Column("claim_sha256", sa.String(length=64), nullable=False),
        sa.Column("claim_type", sa.String(length=50), nullable=False),
        sa.Column("normalized_value", sa.String(length=255), nullable=True),
        sa.Column("normalized_unit", sa.String(length=100), nullable=True),
        sa.Column("normalized_date", sa.Date(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("extraction_method", sa.String(length=50), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name=op.f("ck_extracted_claims_ck_extracted_claims_confidence_range"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.document_id"],
            name=op.f("fk_extracted_claims_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["document_version_id"],
            ["document_versions.version_id"],
            name=op.f("fk_extracted_claims_document_version_id_document_versions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["evidence_records.evidence_id"],
            name=op.f("fk_extracted_claims_evidence_id_evidence_records"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("claim_id", name=op.f("pk_extracted_claims")),
        sa.UniqueConstraint("evidence_id", "claim_sha256", name="uq_claim_evidence_hash"),
    )
    op.create_index(
        "ix_extracted_claims_claim_type", "extracted_claims", ["claim_type"], unique=False
    )
    op.create_index(
        "ix_extracted_claims_document_id", "extracted_claims", ["document_id"], unique=False
    )
    op.create_index(
        "ix_extracted_claims_document_version_id",
        "extracted_claims",
        ["document_version_id"],
        unique=False,
    )
    op.create_index(
        "ix_extracted_claims_evidence_id", "extracted_claims", ["evidence_id"], unique=False
    )
    op.create_table(
        "claim_entities",
        sa.Column("claim_id", sa.String(length=36), nullable=False),
        sa.Column("entity_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["claim_id"],
            ["extracted_claims.claim_id"],
            name=op.f("fk_claim_entities_claim_id_extracted_claims"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["entity_id"],
            ["entities.entity_id"],
            name=op.f("fk_claim_entities_entity_id_entities"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("claim_id", "entity_id", name=op.f("pk_claim_entities")),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("claim_entities")
    op.drop_index("ix_extracted_claims_evidence_id", table_name="extracted_claims")
    op.drop_index("ix_extracted_claims_document_version_id", table_name="extracted_claims")
    op.drop_index("ix_extracted_claims_document_id", table_name="extracted_claims")
    op.drop_index("ix_extracted_claims_claim_type", table_name="extracted_claims")
    op.drop_table("extracted_claims")
    op.drop_index("ix_entities_normalized_name", table_name="entities")
    op.drop_index("ix_entities_entity_type", table_name="entities")
    op.drop_table("entities")
