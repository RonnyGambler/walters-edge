"""SQLite integration tests for Alembic 0021 and append-only odds triggers."""
import datetime as dt
import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError


MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "alembic"
    / "versions"
    / "0021_odds_append_only_storage.py"
)
SPEC = importlib.util.spec_from_file_location("odds_append_only_0021", MIGRATION_PATH)
MIGRATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MIGRATION)

NOW = dt.datetime(2026, 12, 31, 12, 0)


def _run_migration(connection, operation):
    context = MigrationContext.configure(connection)
    with Operations.context(context):
        operation()


def _seed(connection):
    connection.execute(text("""
        INSERT INTO odds_market_snapshots (
            provider, provider_event_id, bookmaker_key, bookmaker_title,
            market_key, period, observed_at, received_at, raw_payload_hash,
            normalizer_version, created_at
        ) VALUES (
            'test-provider', 'event-1', 'book-a', 'Book A',
            'h2h', 'provider_default', :observed, :received, :payload_hash,
            'test-v1', :created
        )
    """), {
        "observed": NOW,
        "received": NOW,
        "payload_hash": "a" * 64,
        "created": NOW,
    })
    connection.execute(text("""
        INSERT INTO odds_observations (
            snapshot_id, outcome_key, outcome_name, line, line_key,
            odds_decimal, observation_fingerprint, created_at
        ) VALUES (
            1, 'home', 'Home', NULL, '__NULL__',
            1.95, :fingerprint, :created
        )
    """), {"fingerprint": "b" * 64, "created": NOW})


@pytest.fixture
def migrated_odds_db():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        _run_migration(connection, MIGRATION.upgrade)
    try:
        yield engine
    finally:
        engine.dispose()


def test_migration_creates_expected_tables_indexes_and_four_triggers(migrated_odds_db):
    inspector = inspect(migrated_odds_db)
    assert {"odds_market_snapshots", "odds_observations"} <= set(inspector.get_table_names())
    assert {item["name"] for item in inspector.get_indexes("odds_market_snapshots")} >= {
        "ix_odds_snapshot_event_market_time",
        "ix_odds_snapshot_book_market_time",
    }
    assert {item["name"] for item in inspector.get_indexes("odds_observations")} >= {
        "ix_odds_observations_snapshot",
    }
    with migrated_odds_db.connect() as connection:
        trigger_names = {
            row[0]
            for row in connection.execute(text(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'"
            ))
        }
    assert trigger_names == {
        "trg_odds_market_snapshots_no_update",
        "trg_odds_market_snapshots_no_delete",
        "trg_odds_observations_no_update",
        "trg_odds_observations_no_delete",
    }


@pytest.mark.parametrize("statement", [
    "UPDATE odds_market_snapshots SET bookmaker_title = 'Changed' WHERE id = 1",
    "DELETE FROM odds_market_snapshots WHERE id = 1",
    "UPDATE odds_observations SET odds_decimal = 2.10 WHERE id = 1",
    "DELETE FROM odds_observations WHERE id = 1",
])
def test_database_rejects_direct_update_and_delete(migrated_odds_db, statement):
    with migrated_odds_db.begin() as connection:
        _seed(connection)
    with migrated_odds_db.connect() as connection:
        with pytest.raises(DBAPIError, match="odds history is append-only"):
            connection.execute(text(statement))


def test_downgrade_removes_odds_tables_and_triggers(migrated_odds_db):
    with migrated_odds_db.begin() as connection:
        _run_migration(connection, MIGRATION.downgrade)
    inspector = inspect(migrated_odds_db)
    assert "odds_market_snapshots" not in inspector.get_table_names()
    assert "odds_observations" not in inspector.get_table_names()
    with migrated_odds_db.connect() as connection:
        count = connection.scalar(text(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'trigger' "
            "AND name LIKE 'trg_odds_%'"
        ))
    assert count == 0
