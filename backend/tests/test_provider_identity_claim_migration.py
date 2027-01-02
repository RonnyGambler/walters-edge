"""SQLite integration tests for canonical bootstrap and Alembic 0023 identity claims."""
import datetime as dt
import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.engine.provider_identity_claim_store import (
    load_provider_identity_claim_events,
    resolve_provider_identity_claim,
    resolve_persisted_nba_game_identity,
)

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1] / "alembic" / "versions"
    / "0023_provider_identity_claim_events.py"
)
SPEC = importlib.util.spec_from_file_location("provider_identity_0023", MIGRATION_PATH)
MIGRATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MIGRATION)

NOW = dt.datetime(2027, 1, 1, 12, 0)


def _run(connection, operation):
    context = MigrationContext.configure(connection)
    with Operations.context(context):
        operation()


def _seed_targets(connection):
    connection.execute(text(
        "INSERT INTO teams (id, sport, name, short, roof) VALUES "
        "(1, 'NBA', 'Home', 'H', ''), (2, 'NBA', 'Away', 'A', '')"
    ))
    connection.execute(text(
        "INSERT INTO matches (id, sport, league, ext_id, home_id, away_id, kickoff, status) "
        "VALUES (10, 'NBA', 'NBA', 'canonical-10', 1, 2, :kickoff, 'scheduled')"
    ), {"kickoff": NOW})


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        core_path = (
            Path(__file__).resolve().parents[1] / "alembic" / "versions"
            / "0022_core_team_match_tables.py"
        )
        core_spec = importlib.util.spec_from_file_location("core_team_match_0022", core_path)
        core_migration = importlib.util.module_from_spec(core_spec)
        core_spec.loader.exec_module(core_migration)
        _run(connection, core_migration.upgrade)
        _run(connection, MIGRATION.upgrade)
    try:
        with engine.begin() as connection:
            _seed_targets(connection)
        yield engine
    finally:
        engine.dispose()


def _insert(connection, **overrides):
    values = {
        "event_id": "event-0001",
        "sport": "NBA",
        "entity_type": "team",
        "provider": "feed-a",
        "external_id": "opaque-team-01",
        "status": "verified",
        "valid_from": NOW,
        "valid_to": None,
        "recorded_at": NOW,
        "canonical_team_id": 1,
        "canonical_match_id": None,
        "evidence_ref": "sha256:" + "a" * 64,
        "source": "test-fixture",
        "reviewer": None,
        "supersedes_event_id": None,
    }
    values.update(overrides)
    connection.execute(text(
        "INSERT INTO provider_identity_claim_events ("
        "event_id, sport, entity_type, provider, external_id, status, "
        "valid_from, valid_to, recorded_at, canonical_team_id, canonical_match_id, "
        "evidence_ref, source, reviewer, supersedes_event_id"
        ") VALUES ("
        ":event_id, :sport, :entity_type, :provider, :external_id, :status, "
        ":valid_from, :valid_to, :recorded_at, :canonical_team_id, :canonical_match_id, "
        ":evidence_ref, :source, :reviewer, :supersedes_event_id)"
    ), values)


def test_schema_has_exact_key_index_and_expected_foreign_keys(db):
    inspector = inspect(db)
    assert "provider_identity_claim_events" in inspector.get_table_names()
    assert {item["name"] for item in inspector.get_indexes("provider_identity_claim_events")} == {
        "ix_provider_identity_exact_key_time"
    }
    fks = inspector.get_foreign_keys("provider_identity_claim_events")
    assert any(fk["referred_table"] == "teams" for fk in fks)
    assert any(fk["referred_table"] == "matches" for fk in fks)
    assert any(fk["referred_table"] == "provider_identity_claim_events" for fk in fks)


@pytest.mark.parametrize("overrides", [
    {"entity_type": "player"},
    {"entity_type": "match"},
    {"status": "verified", "entity_type": "game", "canonical_team_id": 1, "canonical_match_id": None},
    {"status": "verified", "entity_type": "team", "canonical_team_id": None, "canonical_match_id": 10},
    {"status": "revoked", "canonical_team_id": 1},
    {"status": "unresolved", "canonical_match_id": 10},
    {"valid_to": NOW},
])
def test_database_rejects_invalid_entity_status_target_or_interval(db, overrides):
    with db.begin() as connection:
        with pytest.raises(IntegrityError):
            _insert(connection, **overrides)


def test_game_claim_uses_canonical_match_fk(db):
    with db.begin() as connection:
        _insert(
            connection, entity_type="game", external_id="opaque-game-1",
            canonical_team_id=None, canonical_match_id=10,
        )
    with db.connect() as connection:
        row = connection.execute(text(
            "SELECT entity_type, canonical_match_id FROM provider_identity_claim_events"
        )).one()
    assert row == ("game", 10)


def test_two_independent_claims_for_same_provider_key_are_preserved(db):
    with db.begin() as connection:
        _insert(connection, canonical_team_id=1)
        _insert(
            connection, event_id="event-0002", canonical_team_id=2,
            recorded_at=NOW + dt.timedelta(minutes=1),
        )
    with db.connect() as connection:
        assert connection.scalar(text(
            "SELECT COUNT(*) FROM provider_identity_claim_events"
        )) == 2


def test_supersession_requires_exact_same_provider_key(db):
    with db.begin() as connection:
        _insert(connection)
    with db.begin() as connection:
        with pytest.raises(IntegrityError):
            _insert(
                connection, event_id="event-0002", provider="other-feed",
                recorded_at=NOW + dt.timedelta(minutes=1),
                supersedes_event_id="event-0001",
            )


def test_branching_successors_remain_visible(db):
    with db.begin() as connection:
        _insert(connection)
        _insert(
            connection, event_id="event-0002", canonical_team_id=2,
            recorded_at=NOW + dt.timedelta(minutes=1),
            supersedes_event_id="event-0001",
        )
        _insert(
            connection, event_id="event-0003", canonical_team_id=1,
            recorded_at=NOW + dt.timedelta(minutes=2),
            supersedes_event_id="event-0001",
        )
    with db.connect() as connection:
        assert connection.scalar(text(
            "SELECT COUNT(*) FROM provider_identity_claim_events "
            "WHERE supersedes_event_id = 'event-0001'"
        )) == 2


@pytest.mark.parametrize("statement", [
    "UPDATE provider_identity_claim_events SET status = 'revoked' WHERE event_id = 'event-0001'",
    "DELETE FROM provider_identity_claim_events WHERE event_id = 'event-0001'",
])
def test_database_rejects_update_and_delete(db, statement):
    with db.begin() as connection:
        _insert(connection)
    with db.connect() as connection:
        with pytest.raises(DBAPIError, match="provider identity claims are append-only"):
            connection.execute(text(statement))


def test_downgrade_removes_table_and_triggers(db):
    with db.begin() as connection:
        _run(connection, MIGRATION.downgrade)
    assert "provider_identity_claim_events" not in inspect(db).get_table_names()
    with db.connect() as connection:
        assert connection.scalar(text(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'trigger' "
            "AND name LIKE 'trg_provider_identity_claim_events_%'"
        )) == 0



def test_read_adapter_loads_all_competing_claims_without_sql_winner(db):
    with db.begin() as connection:
        _insert(connection)
        _insert(
            connection, event_id="event-0002", canonical_team_id=2,
            recorded_at=NOW + dt.timedelta(minutes=1),
        )
    known_at = (NOW + dt.timedelta(minutes=2)).replace(tzinfo=dt.timezone.utc)
    identity_valid_at = NOW.replace(tzinfo=dt.timezone.utc)
    with Session(db) as session:
        events = load_provider_identity_claim_events(
            session, sport="NBA", entity_type="team", provider="feed-a",
            external_id="opaque-team-01", known_at=known_at,
        )
        resolution = resolve_provider_identity_claim(
            session, sport="NBA", entity_type="team", provider="feed-a",
            external_id="opaque-team-01", identity_valid_at=identity_valid_at,
            known_at=known_at,
        )
    assert [event.canonical_id for event in events] == [1, 2]
    assert resolution.status == "conflict"
    assert resolution.candidate_ids == (1, 2)


def test_read_adapter_applies_strict_recorded_at_cutoff(db):
    with db.begin() as connection:
        _insert(connection)
    exact_cutoff = NOW.replace(tzinfo=dt.timezone.utc)
    with Session(db) as session:
        hidden = load_provider_identity_claim_events(
            session, sport="NBA", entity_type="team", provider="feed-a",
            external_id="opaque-team-01", known_at=exact_cutoff,
        )
        visible = resolve_provider_identity_claim(
            session, sport="NBA", entity_type="team", provider="feed-a",
            external_id="opaque-team-01", identity_valid_at=exact_cutoff,
            known_at=exact_cutoff + dt.timedelta(seconds=1),
        )
    assert hidden == ()
    assert visible.status == "verified"
    assert visible.canonical_id == 1


def test_read_adapter_rejects_unpersisted_player_claims(db):
    with Session(db) as session:
        with pytest.raises(ValueError, match="must be team or game"):
            load_provider_identity_claim_events(
                session, sport="NBA", entity_type="player", provider="feed-a",
                external_id="opaque-player-01",
                known_at=NOW.replace(tzinfo=dt.timezone.utc),
            )



def _seed_verified_nba_game_claims(connection, *, away_target=2):
    _insert(
        connection, event_id="claim-home", external_id="provider-home",
        canonical_team_id=1,
    )
    _insert(
        connection, event_id="claim-away", external_id="provider-away",
        canonical_team_id=away_target,
    )
    _insert(
        connection, event_id="claim-game", entity_type="game",
        external_id="provider-game", canonical_team_id=None,
        canonical_match_id=10,
    )


def test_persisted_nba_projection_verifies_exact_game_and_team_pair(db):
    with db.begin() as connection:
        _seed_verified_nba_game_claims(connection)
    with Session(db) as session:
        result = resolve_persisted_nba_game_identity(
            session, provider="feed-a", provider_game_id="provider-game",
            provider_home_team_id="provider-home",
            provider_away_team_id="provider-away",
            identity_valid_at=(NOW + dt.timedelta(minutes=1)).replace(tzinfo=dt.timezone.utc),
            known_at=(NOW + dt.timedelta(minutes=2)).replace(tzinfo=dt.timezone.utc),
        )
    assert result.status == "verified"
    assert result.canonical_match_id == 10
    assert result.canonical_team_ids == (1, 2)


def test_persisted_nba_projection_accepts_reversed_participant_orientation(db):
    with db.begin() as connection:
        _seed_verified_nba_game_claims(connection)
    with Session(db) as session:
        result = resolve_persisted_nba_game_identity(
            session, provider="feed-a", provider_game_id="provider-game",
            provider_home_team_id="provider-away",
            provider_away_team_id="provider-home",
            identity_valid_at=(NOW + dt.timedelta(minutes=1)).replace(tzinfo=dt.timezone.utc),
            known_at=(NOW + dt.timedelta(minutes=2)).replace(tzinfo=dt.timezone.utc),
        )
    assert result.status == "verified"
    assert result.canonical_match_id == 10


def test_persisted_nba_projection_rejects_participant_mismatch(db):
    with db.begin() as connection:
        connection.execute(text(
            "INSERT INTO teams (id, sport, name, short, roof) "
            "VALUES (3, 'NBA', 'Third', 'T', '')"
        ))
        _seed_verified_nba_game_claims(connection, away_target=3)
    with Session(db) as session:
        result = resolve_persisted_nba_game_identity(
            session, provider="feed-a", provider_game_id="provider-game",
            provider_home_team_id="provider-home",
            provider_away_team_id="provider-away",
            identity_valid_at=(NOW + dt.timedelta(minutes=1)).replace(tzinfo=dt.timezone.utc),
            known_at=(NOW + dt.timedelta(minutes=2)).replace(tzinfo=dt.timezone.utc),
        )
    assert result.status == "conflict"
    assert result.reason == "canonical_participants_mismatch"
