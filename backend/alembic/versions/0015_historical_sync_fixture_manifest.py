"""Persist exact provider fixture identities for historical reconciliation.

Revision ID: 0015
Revises: 0014
"""
import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if "historical_sync_state" not in sa.inspect(bind).get_table_names():
        return
    columns = {column["name"] for column in sa.inspect(bind).get_columns("historical_sync_state")}
    if "provider_record_ids" not in columns:
        op.add_column(
            "historical_sync_state",
            sa.Column(
                "provider_record_ids",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            ),
        )


def downgrade():
    bind = op.get_bind()
    if "historical_sync_state" not in sa.inspect(bind).get_table_names():
        return
    columns = {column["name"] for column in sa.inspect(bind).get_columns("historical_sync_state")}
    if "provider_record_ids" in columns:
        op.drop_column("historical_sync_state", "provider_record_ids")
