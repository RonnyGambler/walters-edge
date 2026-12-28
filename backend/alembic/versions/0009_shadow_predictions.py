"""Add immutable shadow predictions when the application match schema exists.

Revision ID: 0009
Revises: 0008

The legacy application creates its core sports tables from ORM metadata at startup.
Fresh CI databases therefore have no matches table during the pre-startup Alembic
pass. Match this repository's existing migration convention: defer this table
until the core schema exists; Base.metadata.create_all creates it on first boot.
"""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    # Core tables (including matches) are created by app init_db() on fresh DBs.
    # If this is a fresh pre-startup migration run, let ORM metadata create the
    # table later with the full FK and constraints.
    if "matches" not in tables or "shadow_predictions" in tables:
        return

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
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "shadow_predictions" not in tables:
        return
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("shadow_predictions")}
    for name in (
        "ix_shadow_predictions_engine_version",
        "ix_shadow_predictions_league",
        "ix_shadow_predictions_sport",
        "ix_shadow_predictions_match_id",
    ):
        if name in indexes:
            op.drop_index(name, table_name="shadow_predictions")
    op.drop_table("shadow_predictions")
