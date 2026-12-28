"""Add immutable shadow predictions for candidate sport engines.

Revision ID: 0009
Revises: 0008
"""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "shadow_predictions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("match_id", sa.Integer(), sa.ForeignKey("matches.id"), nullable=False),
        sa.Column("sport", sa.String(length=4), nullable=False),
        sa.Column("league", sa.String(length=24), nullable=False),
        sa.Column("market", sa.String(length=24), nullable=False),
        sa.Column("engine_version", sa.String(length=64), nullable=False),
        sa.Column("feature_cutoff", sa.DateTime(timezone=True), nullable=False),
        sa.Column("predicted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("prediction", sa.JSON(), nullable=False),
        sa.Column("feature_snapshot", sa.JSON(), nullable=False),
        sa.Column("source_snapshot", sa.JSON(), nullable=False),
        sa.Column("market_snapshot", sa.JSON(), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("match_id", "market", "engine_version",
                            name="uq_shadow_match_market_engine"),
    )
    op.create_index("ix_shadow_predictions_match_id", "shadow_predictions", ["match_id"])
    op.create_index("ix_shadow_predictions_sport", "shadow_predictions", ["sport"])
    op.create_index("ix_shadow_predictions_league", "shadow_predictions", ["league"])
    op.create_index("ix_shadow_predictions_engine_version", "shadow_predictions", ["engine_version"])


def downgrade():
    op.drop_index("ix_shadow_predictions_engine_version", table_name="shadow_predictions")
    op.drop_index("ix_shadow_predictions_league", table_name="shadow_predictions")
    op.drop_index("ix_shadow_predictions_sport", table_name="shadow_predictions")
    op.drop_index("ix_shadow_predictions_match_id", table_name="shadow_predictions")
    op.drop_table("shadow_predictions")
