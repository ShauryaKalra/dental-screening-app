"""consents, contributions, tombstones

Revision ID: 0001
Revises:
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "consents",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("policy_version", sa.String(), nullable=False),
        sa.Column("purposes", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(), nullable=True),
    )
    op.create_table(
        "contributions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("consent_id", sa.String(), sa.ForeignKey("consents.id"), nullable=False),
        sa.Column("storage_key", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("code_hash", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("outcome", sa.String(), nullable=False),
        sa.Column("model_version", sa.String(), nullable=False),
        sa.Column("prediction", sa.String(), nullable=False),
        sa.Column("quality", sa.String(), nullable=False),
    )
    op.create_index("ix_contributions_consent_id", "contributions", ["consent_id"])
    op.create_index("ix_contributions_created_at", "contributions", ["created_at"])
    op.create_index("ix_contributions_code_hash", "contributions", ["code_hash"], unique=True)
    op.create_table(
        "tombstones",
        sa.Column("contribution_id", sa.String(), primary_key=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=False),
        sa.Column("reason", sa.String(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("tombstones")
    op.drop_table("contributions")
    op.drop_table("consents")
