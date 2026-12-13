"""v6.1: authorized_users, refresh_tokens, audit_log, combo_history (idempotente).

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"

UUID = postgresql.UUID(as_uuid=True)
GEN = sa.text("gen_random_uuid()")      # integrado en PostgreSQL ≥ 13


def upgrade():
    have = set(sa.inspect(op.get_bind()).get_table_names())
    if "authorized_users" not in have:
        op.create_table("authorized_users",
            sa.Column("id", UUID, primary_key=True, server_default=GEN),
            sa.Column("email", sa.String(254), nullable=False, unique=True),
            sa.Column("hashed_password", sa.Text, nullable=False),
            sa.Column("role", sa.String(10), nullable=False, server_default="user"),
            sa.Column("status", sa.String(10), nullable=False, server_default="active"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("last_login", sa.DateTime(timezone=True)),
            sa.Column("notes", sa.Text),
            sa.CheckConstraint("role in ('admin','user')", name="ck_user_role"),
            sa.CheckConstraint("status in ('active','suspended','deleted')", name="ck_user_status"))
    if "refresh_tokens" not in have:
        op.create_table("refresh_tokens",
            sa.Column("id", UUID, primary_key=True, server_default=GEN),
            sa.Column("user_id", UUID, sa.ForeignKey("authorized_users.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("token_hash", sa.String(64), nullable=False, index=True),
            sa.Column("family_id", UUID, nullable=False, index=True),
            sa.Column("rotation_counter", sa.Integer, server_default="0"),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("revoked", sa.Boolean, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()))
    if "audit_log" not in have:
        op.create_table("audit_log",
            sa.Column("id", UUID, primary_key=True, server_default=GEN),
            sa.Column("admin_email", sa.String(254), nullable=False),
            sa.Column("action", sa.String(32), nullable=False),
            sa.Column("target_email", sa.String(254)),
            sa.Column("timestamp", sa.DateTime(timezone=True), server_default=sa.func.now(), index=True),
            sa.Column("metadata", sa.JSON))
    if "combo_history" not in have:
        op.create_table("combo_history",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("date", sa.String(10), nullable=False, index=True),
            sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False, index=True, server_default=sa.func.now()),
            sa.Column("n_legs", sa.Integer, server_default="0"),
            sa.Column("payload", sa.JSON, nullable=False))


def downgrade():
    for t in ("combo_history", "audit_log", "refresh_tokens", "authorized_users"):
        op.drop_table(t)
