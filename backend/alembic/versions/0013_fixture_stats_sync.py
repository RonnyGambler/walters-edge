"""Track detailed-statistics retries and provider omissions per fixture.

Revision ID: 0013
Revises: 0012
"""
import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "matches" not in tables or "fixture_stats_sync" in tables:
        return
    op.create_table(
        "fixture_stats_sync",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider", sa.String(length=40), nullable=False, server_default="api_football"),
        sa.Column("fixture_id", sa.Integer(), nullable=False),
        sa.Column("match_id", sa.Integer(), sa.ForeignKey("matches.id"), nullable=False),
        sa.Column("league", sa.String(length=24), nullable=False),
        sa.Column("season", sa.String(length=16), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("provider_omitted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("provider", "fixture_id", name="uq_fixture_stats_provider_fixture"),
    )
    op.create_index("ix_fixture_stats_sync_fixture_id", "fixture_stats_sync", ["fixture_id"])
    op.create_index("ix_fixture_stats_sync_match_id", "fixture_stats_sync", ["match_id"])
    op.create_index("ix_fixture_stats_sync_league", "fixture_stats_sync", ["league"])


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "fixture_stats_sync" not in tables:
        return
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("fixture_stats_sync")}
    for name in (
        "ix_fixture_stats_sync_league",
        "ix_fixture_stats_sync_match_id",
        "ix_fixture_stats_sync_fixture_id",
    ):
        if name in indexes:
            op.drop_index(name, table_name="fixture_stats_sync")
    op.drop_table("fixture_stats_sync")
