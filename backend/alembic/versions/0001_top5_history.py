"""top5_history: una fila por cada versión generada del Top 5.

Revision ID: 0001
Revises:
Las demás tablas las crea `init_db()` al arrancar la API (Base.metadata.create_all); esta migración añade el
historial de forma versionada e idempotente (no falla si la tabla ya existe).
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    if "top5_history" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "top5_history",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("date", sa.String(10), nullable=False, index=True),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("n_candidates", sa.Integer, nullable=False, server_default="0"),
        sa.Column("payload", sa.JSON, nullable=False),
    )


def downgrade():
    op.drop_table("top5_history")
