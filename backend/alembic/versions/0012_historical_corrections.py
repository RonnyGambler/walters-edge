"""Audit provider corrections to previously verified match results.

Revision ID: 0012
Revises: 0011
"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    # On fresh databases the core matches table is created by ORM metadata at startup.
    if "matches" not in tables or "historical_corrections" in tables:
        return
    op.create_table(
        "historical_corrections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("match_id", sa.Integer(), sa.ForeignKey("matches.id"), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("provider_fixture_id", sa.String(length=80), nullable=False),
        sa.Column("field_name", sa.String(length=32), nullable=False),
        sa.Column("previous_value", sa.JSON(), nullable=False),
        sa.Column("corrected_value", sa.JSON(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_historical_corrections_match_id", "historical_corrections", ["match_id"])


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "historical_corrections" not in tables:
        return
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("historical_corrections")}
    if "ix_historical_corrections_match_id" in indexes:
        op.drop_index("ix_historical_corrections_match_id", table_name="historical_corrections")
    op.drop_table("historical_corrections")
