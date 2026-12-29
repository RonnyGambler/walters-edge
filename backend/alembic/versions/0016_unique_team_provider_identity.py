"""Enforce one provider team identity per sport.

Revision ID: 0016
Revises: 0015
"""
import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

INDEX_NAME = "uq_teams_sport_api_id"


def upgrade():
    bind = op.get_bind()
    if "teams" not in sa.inspect(bind).get_table_names():
        return
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("teams")}
    if INDEX_NAME in indexes:
        return

    duplicates = bind.execute(sa.text(
        "SELECT sport, api_id, COUNT(*) AS row_count "
        "FROM teams WHERE api_id IS NOT NULL "
        "GROUP BY sport, api_id HAVING COUNT(*) > 1"
    )).first()
    if duplicates is not None:
        raise RuntimeError(
            "cannot enforce provider team identity uniqueness: "
            f"sport={duplicates[0]!r}, api_id={duplicates[1]!r}, "
            f"rows={duplicates[2]}; reconcile duplicate team mappings first"
        )

    op.create_index(INDEX_NAME, "teams", ["sport", "api_id"], unique=True)


def downgrade():
    bind = op.get_bind()
    if "teams" not in sa.inspect(bind).get_table_names():
        return
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("teams")}
    if INDEX_NAME in indexes:
        op.drop_index(INDEX_NAME, table_name="teams")
