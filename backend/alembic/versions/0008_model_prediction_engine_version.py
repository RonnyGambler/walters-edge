"""Track the production engine version on every stored prediction.

Revision ID: 0008
Revises: 0007
"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    # Fresh databases create model_predictions from ORM metadata during app startup.
    if "model_predictions" not in tables:
        return
    columns = {c["name"] for c in sa.inspect(bind).get_columns("model_predictions")}
    if "engine_version" not in columns:
        op.add_column("model_predictions", sa.Column("engine_version", sa.String(length=40), nullable=True))
    indexes = {i["name"] for i in sa.inspect(bind).get_indexes("model_predictions")}
    if "ix_model_predictions_engine_version" not in indexes:
        op.create_index("ix_model_predictions_engine_version", "model_predictions", ["engine_version"])


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "model_predictions" not in tables:
        return
    indexes = {i["name"] for i in sa.inspect(bind).get_indexes("model_predictions")}
    if "ix_model_predictions_engine_version" in indexes:
        op.drop_index("ix_model_predictions_engine_version", table_name="model_predictions")
    columns = {c["name"] for c in sa.inspect(bind).get_columns("model_predictions")}
    if "engine_version" in columns:
        op.drop_column("model_predictions", "engine_version")
