"""Migration regression tests for canonical soccer provider fixture IDs."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext


MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "alembic" / "versions" / "0017_canonical_soccer_fixture_ids.py"
)
SPEC = importlib.util.spec_from_file_location("migration_0017", MIGRATION_PATH)
MIGRATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MIGRATION)


def run_upgrade(connection):
    context = MigrationContext.configure(connection)
    with Operations.context(context):
        MIGRATION.upgrade()


def legacy_matches(engine):
    with engine.begin() as connection:
        connection.execute(sa.text(
            "CREATE TABLE matches (id INTEGER PRIMARY KEY, sport VARCHAR(4), "
            "league VARCHAR(24), ext_id VARCHAR(64), fixture_id INTEGER)"
        ))


def test_migration_normalizes_only_matching_legacy_soccer_provider_keys():
    engine = sa.create_engine("sqlite:///:memory:")
    legacy_matches(engine)
    with engine.begin() as connection:
        connection.execute(sa.text(
            "INSERT INTO matches (id,sport,league,ext_id,fixture_id) VALUES "
            "(1,'SOC','epl','123',123), "
            "(2,'SOC','epl','af-124',124), "
            "(3,'NBA','nba','123',123), "
            "(4,'SOC','epl','legacy-777',777)"
        ))
        run_upgrade(connection)
        rows = connection.execute(
            sa.text("SELECT id, ext_id FROM matches ORDER BY id")
        ).all()
    assert rows == [(1, "af-123"), (2, "af-124"), (3, "123"), (4, "legacy-777")]
    engine.dispose()


def test_migration_refuses_to_create_duplicate_canonical_fixture_identity():
    engine = sa.create_engine("sqlite:///:memory:")
    legacy_matches(engine)
    with engine.begin() as connection:
        connection.execute(sa.text(
            "INSERT INTO matches (id,sport,league,ext_id,fixture_id) VALUES "
            "(1,'SOC','epl','123',123), "
            "(2,'SOC','epl','af-123',123)"
        ))
    with pytest.raises(RuntimeError, match="reconcile duplicate fixtures"):
        with engine.begin() as connection:
            run_upgrade(connection)
    with engine.connect() as connection:
        row = connection.execute(
            sa.text("SELECT ext_id FROM matches WHERE id=1")
        ).scalar_one()
    assert row == "123"
    engine.dispose()
