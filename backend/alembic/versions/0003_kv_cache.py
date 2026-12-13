"""v7: kv_cache (sustituye a Redis en Render + Neon).

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    if "kv_cache" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table("kv_cache", sa.Column("key", sa.String(200), primary_key=True), sa.Column("value", sa.JSON), sa.Column("expires_at", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_table("kv_cache")
