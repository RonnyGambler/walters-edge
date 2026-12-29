"""Append-only NBA team-game box-score observations.

Revision ID: 0014
Revises: 0013
"""
import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "nba_team_game_observations" in tables:
        return
    op.create_table(
        "nba_team_game_observations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("provider_game_id", sa.String(length=80), nullable=False),
        sa.Column("provider_team_id", sa.String(length=80), nullable=False),
        sa.Column("opponent_provider_team_id", sa.String(length=80), nullable=False),
        sa.Column("game_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("field_goals_attempted", sa.Integer(), nullable=False),
        sa.Column("free_throws_attempted", sa.Integer(), nullable=False),
        sa.Column("offensive_rebounds", sa.Integer(), nullable=False),
        sa.Column("turnovers", sa.Integer(), nullable=False),
        sa.Column("normalizer_version", sa.String(length=40), nullable=False),
        sa.UniqueConstraint(
            "provider", "provider_game_id", "provider_team_id", "observed_at",
            name="uq_nba_team_game_observation_version",
        ),
    )
    op.create_index("ix_nba_team_game_observations_provider", "nba_team_game_observations", ["provider"])
    op.create_index("ix_nba_team_game_observations_game", "nba_team_game_observations", ["provider_game_id"])
    op.create_index("ix_nba_team_game_observations_team", "nba_team_game_observations", ["provider_team_id"])
    op.create_index("ix_nba_team_game_observations_game_date", "nba_team_game_observations", ["game_date"])
    op.create_index("ix_nba_team_game_observations_observed_at", "nba_team_game_observations", ["observed_at"])


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "nba_team_game_observations" not in tables:
        return
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("nba_team_game_observations")}
    for name in (
        "ix_nba_team_game_observations_observed_at",
        "ix_nba_team_game_observations_game_date",
        "ix_nba_team_game_observations_team",
        "ix_nba_team_game_observations_game",
        "ix_nba_team_game_observations_provider",
    ):
        if name in indexes:
            op.drop_index(name, table_name="nba_team_game_observations")
    op.drop_table("nba_team_game_observations")
