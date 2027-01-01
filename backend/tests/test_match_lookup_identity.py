"""Regression tests for fail-closed canonical match lookup."""

import datetime as dt

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.models import Match, Team
from app.pipeline import find_match

UTC = dt.timezone.utc
KICKOFF = dt.datetime(2026, 12, 20, 18, tzinfo=UTC)


def make_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine, tables=[Team.__table__, Match.__table__])
    return engine


def add_team(db, sport, name):
    row = Team(sport=sport, name=name, short=name)
    db.add(row)
    db.flush()
    return row


def add_match(db, sport, league, ext_id, home, away, kickoff=KICKOFF):
    row = Match(
        sport=sport, league=league, ext_id=ext_id,
        home_id=home.id, away_id=away.id, kickoff=kickoff,
    )
    db.add(row)
    db.flush()
    return row


def test_exact_external_id_with_different_teams_is_rejected():
    engine = make_db()
    try:
        with Session(engine) as db:
            home, away = add_team(db, "SOC", "Alpha"), add_team(db, "SOC", "Beta")
            other_home, other_away = add_team(db, "SOC", "Gamma"), add_team(db, "SOC", "Delta")
            add_match(db, "SOC", "epl", "shared-id", home, away)
            try:
                find_match(db, "epl", "shared-id", other_home, other_away, KICKOFF)
            except ValueError as exc:
                assert "match identity conflict" in str(exc)
            else:
                raise AssertionError("ambiguous exact external ID must fail closed")
    finally:
        engine.dispose()


def test_exact_external_id_with_matching_sport_and_teams_resolves():
    engine = make_db()
    try:
        with Session(engine) as db:
            home, away = add_team(db, "NBA", "Celtics"), add_team(db, "NBA", "Knicks")
            existing = add_match(db, "NBA", "nba", "event-1", home, away)
            assert find_match(db, "nba", "event-1", home, away, KICKOFF) is existing
    finally:
        engine.dispose()


def test_cross_provider_fallback_is_scoped_to_expected_sport():
    engine = make_db()
    try:
        with Session(engine) as db:
            home, away = add_team(db, "SOC", "Alpha"), add_team(db, "SOC", "Beta")
            wrong_sport = add_match(db, "NBA", "other", "event-2", home, away)
            assert find_match(db, "epl", "different-provider-id", home, away, KICKOFF) is None
            assert wrong_sport.sport == "NBA"
    finally:
        engine.dispose()


def test_cross_provider_fallback_abstains_when_multiple_fixtures_match():
    engine = make_db()
    try:
        with Session(engine) as db:
            home, away = add_team(db, "NBA", "Celtics"), add_team(db, "NBA", "Knicks")
            add_match(db, "NBA", "nba", "doubleheader-a", home, away, KICKOFF - dt.timedelta(hours=2))
            add_match(db, "NBA", "nba", "doubleheader-b", home, away, KICKOFF + dt.timedelta(hours=2))
            assert find_match(db, "nba", "new-provider-id", home, away, KICKOFF) is None
    finally:
        engine.dispose()


def test_cross_provider_fallback_returns_one_unique_same_sport_fixture():
    engine = make_db()
    try:
        with Session(engine) as db:
            home, away = add_team(db, "SOC", "Alpha"), add_team(db, "SOC", "Beta")
            existing = add_match(db, "SOC", "epl", "api-football-id", home, away)
            assert find_match(db, "epl", "other-provider-id", home, away, KICKOFF) is existing
    finally:
        engine.dispose()
