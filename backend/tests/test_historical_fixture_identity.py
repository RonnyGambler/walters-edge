"""Regression tests for provider-fixture adoption of an existing canonical match."""

import datetime as dt

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app.engine.historical_backfill import _upsert_fixture
from app.models import Match, Team

UTC = dt.timezone.utc


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine, tables=[Team.__table__, Match.__table__])
    with Session(engine) as session:
        yield session
    engine.dispose()


def add_team(db, name, api_id):
    team = Team(sport="SOC", name=name, short=name, api_id=api_id)
    db.add(team)
    db.flush()
    return team


def fixture(**changes):
    value = {
        "fixture_id": 9001,
        "home_api_id": 101,
        "away_api_id": 202,
        "home": "Alpha FC",
        "away": "Beta FC",
        "date": dt.datetime(2026, 12, 20, 18, tzinfo=UTC),
        "status": "NS",
        "home_goals": None,
        "away_goals": None,
    }
    value.update(changes)
    return value


def test_existing_ext_id_with_different_canonical_teams_is_rejected_and_rolled_back(db):
    old_home = add_team(db, "Old Home", 301)
    old_away = add_team(db, "Old Away", 302)
    existing = Match(
        sport="SOC", league="epl", ext_id="af-9001",
        home_id=old_home.id, away_id=old_away.id,
        kickoff=dt.datetime(2026, 12, 20, 18, tzinfo=UTC),
        status="scheduled",
    )
    db.add(existing)
    db.flush()
    original_id = existing.id

    with pytest.raises(ValueError, match="fixture identity conflict"):
        with db.begin_nested():
            _upsert_fixture(db, "epl", fixture())

    db.expire_all()
    persisted = db.get(Match, original_id)
    assert persisted is not None
    assert (persisted.home_id, persisted.away_id) == (old_home.id, old_away.id)
    assert db.scalar(select(Team.id).where(Team.api_id == 101)) is None
    assert db.scalar(select(Team.id).where(Team.api_id == 202)) is None


def test_existing_ext_id_with_same_canonical_teams_can_accept_reschedule(db):
    home = add_team(db, "Alpha FC", 101)
    away = add_team(db, "Beta FC", 202)
    original_kickoff = dt.datetime(2026, 12, 20, 18, tzinfo=UTC)
    existing = Match(
        sport="SOC", league="epl", ext_id="af-9001",
        home_id=home.id, away_id=away.id,
        kickoff=original_kickoff, status="scheduled",
    )
    db.add(existing)
    db.flush()

    revised_kickoff = original_kickoff + dt.timedelta(days=1)
    with db.begin_nested():
        outcome = _upsert_fixture(db, "epl", fixture(date=revised_kickoff))

    assert outcome == "updated"
    assert existing.home_id == home.id
    assert existing.away_id == away.id
    assert existing.kickoff == revised_kickoff
    assert existing.fixture_id == 9001
