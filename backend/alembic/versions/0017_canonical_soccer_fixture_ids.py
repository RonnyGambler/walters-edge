"""Normalize legacy live API-Football fixture keys to the canonical provider namespace.

Revision ID: 0017
Revises: 0016
"""
import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if "matches" not in sa.inspect(bind).get_table_names():
        return
    columns = {item["name"] for item in sa.inspect(bind).get_columns("matches")}
    if not {"sport", "league", "ext_id", "fixture_id"}.issubset(columns):
        return

    conflict = bind.execute(sa.text(
        "SELECT legacy.id, canonical.id, legacy.league, legacy.fixture_id "
        "FROM matches AS legacy "
        "JOIN matches AS canonical "
        "ON canonical.league = legacy.league "
        "AND canonical.ext_id = 'af-' || CAST(legacy.fixture_id AS VARCHAR) "
        "AND canonical.id <> legacy.id "
        "WHERE legacy.sport = 'SOC' "
        "AND legacy.fixture_id IS NOT NULL "
        "AND legacy.ext_id = CAST(legacy.fixture_id AS VARCHAR) "
        "LIMIT 1"
    )).first()
    if conflict is not None:
        raise RuntimeError(
            "cannot normalize legacy API-Football fixture identity: "
            f"match_id={conflict[0]}, conflicting_match_id={conflict[1]}, "
            f"league={conflict[2]!r}, fixture_id={conflict[3]}; reconcile duplicate fixtures first"
        )

    bind.execute(sa.text(
        "UPDATE matches "
        "SET ext_id = 'af-' || CAST(fixture_id AS VARCHAR) "
        "WHERE sport = 'SOC' "
        "AND fixture_id IS NOT NULL "
        "AND ext_id = CAST(fixture_id AS VARCHAR)"
    ))


def downgrade():
    # Canonical provider-scoped IDs are shared with the historical worker.
    # Reverting them to bare numeric IDs would reintroduce cross-provider ambiguity.
    pass
