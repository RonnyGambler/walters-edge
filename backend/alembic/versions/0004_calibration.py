"""Calibración: model_predictions + predictions.units a Float (0.5u se truncaba con Integer).

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())
    # matches is created by Base.metadata.create_all during app startup on a fresh DB.
    if "model_predictions" not in tables and "matches" in tables:
        op.create_table(
            "model_predictions",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("match_id", sa.Integer, sa.ForeignKey("matches.id"), index=True),
            sa.Column("match_date", sa.DateTime(timezone=True), index=True),
            sa.Column("sport", sa.String(4), nullable=True),
            sa.Column("league", sa.String(24), nullable=True),
            sa.Column("market", sa.String(12)),
            sa.Column("side", sa.String(8)),
            sa.Column("line", sa.Float, nullable=True),
            sa.Column("odds", sa.Float, nullable=True),
            sa.Column("p_raw", sa.Float, nullable=True),
            sa.Column("p_cal", sa.Float, nullable=True),
            sa.Column("calibrated", sa.Boolean, server_default=sa.false()),
            sa.Column("p_implied_novig", sa.Float, nullable=True),
            sa.Column("edge_pct", sa.Float, nullable=True),
            sa.Column("stake", sa.Float, server_default="0"),
            sa.Column("outlier", sa.Boolean, server_default=sa.false()),
            sa.Column("competition", sa.String(24), nullable=True),
            sa.Column("flags", sa.JSON, nullable=True),
            sa.Column("result", sa.String(6), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("match_id", "market"),
        )
    # On a fresh database the ORM creates this table on application startup;
    # do not make the pre-startup Alembic run fail if it does not exist yet.
    if "predictions" in insp.get_table_names():
        columns = {column["name"]: column["type"] for column in insp.get_columns("predictions")}
        if "units" in columns and not isinstance(columns["units"], sa.Float):
            op.alter_column("predictions", "units", type_=sa.Float, existing_type=columns["units"], postgresql_using="units::double precision")


def downgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "model_predictions" in insp.get_table_names():
        op.drop_table("model_predictions")
    if "predictions" in insp.get_table_names():
        columns = {column["name"]: column["type"] for column in insp.get_columns("predictions")}
        if "units" in columns and isinstance(columns["units"], sa.Float):
            op.alter_column("predictions", "units", type_=sa.Integer, existing_type=columns["units"])
