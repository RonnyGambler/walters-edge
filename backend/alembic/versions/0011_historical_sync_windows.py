"""Allow multiple resumable date windows per competition season.

Revision ID: 0011
Revises: 0010
"""
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "historical_sync_state" not in inspector.get_table_names():
        return

    columns = {column["name"] for column in inspector.get_columns("historical_sync_state")}
    uniques = {item["name"] for item in inspector.get_unique_constraints("historical_sync_state")}
    with op.batch_alter_table("historical_sync_state") as batch:
        if "window_key" not in columns:
            batch.add_column(
                sa.Column("window_key", sa.String(length=24), nullable=False, server_default="")
            )
        if "uq_historical_sync_scope" in uniques:
            batch.drop_constraint("uq_historical_sync_scope", type_="unique")
        if "uq_historical_sync_scope" not in uniques or "window_key" not in columns:
            batch.create_unique_constraint(
                "uq_historical_sync_scope",
                ["provider", "sport", "competition", "data_type", "season", "window_key"],
            )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "historical_sync_state" not in inspector.get_table_names():
        return
    rows = bind.execute(sa.text(
        "SELECT provider, sport, competition, data_type, season, COUNT(*) AS n "
        "FROM historical_sync_state GROUP BY provider, sport, competition, data_type, season "
        "HAVING COUNT(*) > 1"
    )).fetchone()
    if rows is not None:
        raise RuntimeError(
            "Cannot downgrade historical sync windows: multiple windows exist for one scope"
        )
    columns = {column["name"] for column in inspector.get_columns("historical_sync_state")}
    uniques = {item["name"] for item in inspector.get_unique_constraints("historical_sync_state")}
    with op.batch_alter_table("historical_sync_state") as batch:
        if "uq_historical_sync_scope" in uniques:
            batch.drop_constraint("uq_historical_sync_scope", type_="unique")
        if "window_key" in columns:
            batch.drop_column("window_key")
        batch.create_unique_constraint(
            "uq_historical_sync_scope",
            ["provider", "sport", "competition", "data_type", "season"],
        )
