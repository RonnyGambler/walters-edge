"""P0 security: one-time WebSocket tickets and atomic distributed task locks.

Revision ID: 0007
Revises: 0006
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "ws_tickets" not in tables:
        op.create_table(
            "ws_tickets",
            sa.Column("token_hash", sa.String(64), primary_key=True),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("authorized_users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        )
    if "task_locks" not in tables:
        op.create_table(
            "task_locks",
            sa.Column("name", sa.String(200), primary_key=True),
            sa.Column("owner_token", sa.String(64), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        )

    # Reconcile indexes independently of table creation. This also repairs a
    # pre-existing ORM-created table or a partially provisioned schema.
    for table, expected in (
        ("ws_tickets", {
            "ix_ws_tickets_user_id": ["user_id"],
            "ix_ws_tickets_expires_at": ["expires_at"],
        }),
        ("task_locks", {
            "ix_task_locks_expires_at": ["expires_at"],
        }),
    ):
        indexes = {item["name"] for item in sa.inspect(bind).get_indexes(table)}
        for name, columns in expected.items():
            if name not in indexes:
                op.create_index(name, table, columns)


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for table, names in (
        ("task_locks", ("ix_task_locks_expires_at",)),
        ("ws_tickets", ("ix_ws_tickets_expires_at", "ix_ws_tickets_user_id")),
    ):
        if table not in tables:
            continue
        indexes = {item["name"] for item in sa.inspect(bind).get_indexes(table)}
        for name in names:
            if name in indexes:
                op.drop_index(name, table_name=table)
        op.drop_table(table)
