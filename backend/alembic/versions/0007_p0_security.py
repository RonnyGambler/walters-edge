"""P0 security: one-time WebSocket tickets and atomic distributed task locks.

Revision ID: 0005
Revises: 0004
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
        op.create_index("ix_ws_tickets_user_id", "ws_tickets", ["user_id"])
        op.create_index("ix_ws_tickets_expires_at", "ws_tickets", ["expires_at"])
    if "task_locks" not in tables:
        op.create_table(
            "task_locks",
            sa.Column("name", sa.String(200), primary_key=True),
            sa.Column("owner_token", sa.String(64), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_task_locks_expires_at", "task_locks", ["expires_at"])


def downgrade():
    op.drop_index("ix_task_locks_expires_at", table_name="task_locks")
    op.drop_table("task_locks")
    op.drop_index("ix_ws_tickets_expires_at", table_name="ws_tickets")
    op.drop_index("ix_ws_tickets_user_id", table_name="ws_tickets")
    op.drop_table("ws_tickets")
