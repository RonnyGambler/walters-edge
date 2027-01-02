"""Create canonical team and match tables before provider identity claims.

Revision ID: 0022
Revises: 0021

The original application bootstrap created these core tables with
Base.metadata.create_all(), but the Alembic chain did not. This migration
makes a clean Alembic database self-contained while preserving pre-existing
application-created tables.
"""
import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if "teams" not in tables:
        op.create_table(
            "teams",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("sport", sa.String(4), nullable=False),
            sa.Column("name", sa.String(80), nullable=False),
            sa.Column("short", sa.String(80), nullable=False),
            sa.Column("api_id", sa.Integer(), nullable=True),
            sa.Column("city", sa.String(80), nullable=True),
            sa.Column("lat", sa.Float(), nullable=True),
            sa.Column("lon", sa.Float(), nullable=True),
            sa.Column("tz", sa.Float(), nullable=True),
            sa.Column("roof", sa.String(1), nullable=False, server_default=""),
            sa.UniqueConstraint("sport", "name", name="uq_teams_sport_name"),
        )
        op.create_index("ix_teams_sport", "teams", ["sport"])
        op.create_index("ix_teams_api_id", "teams", ["api_id"])
        op.create_index("uq_teams_sport_api_id", "teams", ["sport", "api_id"], unique=True)

    tables = set(sa.inspect(bind).get_table_names())
    if "matches" not in tables:
        if "teams" not in tables:
            raise RuntimeError("cannot create matches before canonical teams")
        op.create_table(
            "matches",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("sport", sa.String(4), nullable=False),
            sa.Column("league", sa.String(24), nullable=False),
            sa.Column("ext_id", sa.String(64), nullable=False),
            sa.Column("home_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
            sa.Column("away_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
            sa.Column("kickoff", sa.DateTime(timezone=True), nullable=False),
            sa.Column("status", sa.String(12), nullable=False, server_default="scheduled"),
            sa.Column("home_score", sa.Integer(), nullable=True),
            sa.Column("away_score", sa.Integer(), nullable=True),
            sa.Column("neutral", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("fixture_id", sa.Integer(), nullable=True),
            sa.UniqueConstraint("league", "ext_id", name="uq_matches_league_ext_id"),
        )
        for name, columns in (
            ("ix_matches_sport", ["sport"]),
            ("ix_matches_league", ["league"]),
            ("ix_matches_home_id", ["home_id"]),
            ("ix_matches_away_id", ["away_id"]),
            ("ix_matches_kickoff", ["kickoff"]),
        ):
            op.create_index(name, "matches", columns)


def downgrade():
    # Core tables may contain application data and predate this migration.
    # Preserve them on downgrade; destructive removal requires operator review.
    pass
