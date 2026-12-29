"""Add durable historical synchronization state.

Revision ID: 0010
Revises: 0009
"""
import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if "historical_sync_state" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "historical_sync_state",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("sport", sa.String(length=8), nullable=False),
        sa.Column("competition", sa.String(length=40), nullable=False),
        sa.Column("data_type", sa.String(length=24), nullable=False),
        sa.Column("season", sa.String(length=16), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="never_started"),
        sa.Column("cursor", sa.String(length=120), nullable=True),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("records_fetched", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("records_inserted", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("records_updated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("records_skipped", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("records_rejected", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("normalizer_version", sa.String(length=40), nullable=False, server_default="v1"),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("provider", "sport", "competition", "data_type", "season",
                            name="uq_historical_sync_scope"),
    )


def downgrade():
    if "historical_sync_state" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table("historical_sync_state")
