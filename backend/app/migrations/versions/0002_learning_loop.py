"""reviews, manifests, model versions, monitoring counts, final label

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("contributions") as batch:
        batch.add_column(sa.Column("final_label", sa.String(), nullable=True))
    op.create_table(
        "reviews",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("contribution_id", sa.String(), sa.ForeignKey("contributions.id"), nullable=False),
        sa.Column("reviewer", sa.String(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("note", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("contribution_id", "reviewer"),
    )
    op.create_index("ix_reviews_contribution_id", "reviews", ["contribution_id"])
    op.create_table(
        "manifests",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("path", sa.String(), nullable=False),
        sa.Column("n_images", sa.Integer(), nullable=False),
        sa.Column("image_ids", sa.String(), nullable=False),
        sa.Column("config", sa.String(), nullable=False),
    )
    op.create_table(
        "model_versions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("artifact_path", sa.String(), nullable=False),
        sa.Column("classes", sa.String(), nullable=False),
        sa.Column("metrics", sa.String(), nullable=False),
        sa.Column("manifest_id", sa.String(), sa.ForeignKey("manifests.id"), nullable=True),
        sa.Column("base_version", sa.String(), nullable=True),
        sa.Column("gate_verdict", sa.String(), nullable=True),
        sa.Column("notes", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("promoted_at", sa.DateTime(), nullable=True),
    )
    op.create_table(
        "monitor_counts",
        sa.Column("model_version", sa.String(), primary_key=True),
        sa.Column("day", sa.String(), primary_key=True),
        sa.Column("status", sa.String(), primary_key=True),
        sa.Column("label", sa.String(), primary_key=True),
        sa.Column("conf_bin", sa.Integer(), primary_key=True),
        sa.Column("count", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("monitor_counts")
    op.drop_table("model_versions")
    op.drop_table("manifests")
    op.drop_table("reviews")
    with op.batch_alter_table("contributions") as batch:
        batch.drop_column("final_label")
