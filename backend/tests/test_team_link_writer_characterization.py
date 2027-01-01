"""Characterization tests for the existing Soccer provider-team writers.

These tests document current behavior; they do not approve automatic legacy-ID
assignment or connect the shadow observer to production call sites.
"""
import datetime as dt

import pytest
import tests._shims  # noqa: F401
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app import pipeline as legacy_pipeline
from app.engine.historical_backfill import _team, _upsert_fixture
from app.models import Match, Team


def make_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def fixture(**changes):
    value = {
        "fixture_id": 88001,
        "home_api_id": 7101,
        "away_api_id": 7102,
        "home": "Home Club",
        "away": "Away Club",
        "date": dt.datetime(2026, 12, 20, 15, tzinfo=dt.timezone.utc),
        "status": "FT",
        "home_goals": 2,
        "away_goals": 1,
    }
    value.update(changes)
    return value


def test_pipeline_link_writer_assigns_missing_legacy_id_and_city():
    engine = make_db()
    try:
        with Session(engine) as db:
            team = Team(sport="SOC", name="Pipeline Club", short="Pipeline")
            db.add(team)
            db.commit()

            legacy_pipeline._link_api_team(db, team.id, 7101, "London")

            assert team.api_id == 7101
            assert team.city == "London"
            # Characterization only: this writer currently assigns without
            # provenance evidence; a future enforcement change must reverse it.
    finally:
        engine.dispose()


def test_pipeline_link_writer_preserves_conflicting_id_but_can_fill_city():
    engine = make_db()
    try:
        with Session(engine) as db:
            team = Team(sport="SOC", name="Pipeline Conflict", short="Conflict", api_id=7101)
            db.add(team)
            db.commit()

            legacy_pipeline._link_api_team(db, team.id, 7102, "Madrid")

            assert team.api_id == 7101
            assert team.city == "Madrid"
    finally:
        engine.dispose()


def test_historical_team_writer_creates_new_team_with_provider_id():
    engine = make_db()
    try:
        with Session(engine) as db:
            team = _team(db, "Backfill Club", 7201)
            assert team.id is not None
            assert (team.sport, team.name, team.api_id) == ("SOC", "Backfill Club", 7201)
            assert db.scalar(select(Team).where(Team.api_id == 7201)) is team
    finally:
        engine.dispose()


def test_historical_team_writer_assigns_id_to_same_name_unmapped_team():
    engine = make_db()
    try:
        with Session(engine) as db:
            team = Team(sport="SOC", name="Existing Club", short="Existing")
            db.add(team)
            db.commit()

            resolved = _team(db, "Existing Club", 7202)

            assert resolved.id == team.id
            assert resolved.api_id == 7202
    finally:
        engine.dispose()


def test_historical_team_writer_rejects_same_name_different_provider_id():
    engine = make_db()
    try:
        with Session(engine) as db:
            team = Team(sport="SOC", name="Conflict Club", short="Conflict", api_id=7203)
            db.add(team)
            db.commit()

            with pytest.raises(ValueError, match="team identity conflict"):
                _team(db, "Conflict Club", 7204)

            db.flush()
            db.expire_all()
            stored = db.scalar(select(Team).where(Team.name == "Conflict Club"))
            assert stored.api_id == 7203
    finally:
        engine.dispose()


def test_historical_team_writer_reuses_provider_id_owner_when_name_is_unmatched():
    engine = make_db()
    try:
        with Session(engine) as db:
            owner = Team(sport="SOC", name="Provider Owner", short="Owner", api_id=7205)
            db.add(owner)
            db.commit()

            resolved = _team(db, "Different Name", 7205)

            # Characterizes current behavior: a provider-ID hit is reused even
            # when the incoming name has no canonical-name match.
            assert resolved.id == owner.id
            assert resolved.name == "Provider Owner"
            assert db.scalar(select(Team).where(Team.name == "Different Name")) is None
    finally:
        engine.dispose()


def test_upsert_fixture_inserts_match_and_links_both_teams():
    engine = make_db()
    try:
        with Session(engine) as db:
            outcome = _upsert_fixture(db, "epl", fixture())
            db.commit()

            assert outcome == "inserted"
            match = db.scalar(select(Match).where(Match.ext_id == "af-88001"))
            assert match is not None
            assert match.fixture_id == 88001
            home = db.get(Team, match.home_id)
            away = db.get(Team, match.away_id)
            assert (home.api_id, away.api_id) == (7101, 7102)
            assert (match.status, match.home_score, match.away_score) == ("final", 2, 1)
    finally:
        engine.dispose()


def test_upsert_fixture_conflict_does_not_insert_match_or_overwrite_team_id():
    engine = make_db()
    try:
        with Session(engine) as db:
            team = Team(sport="SOC", name="Home Club", short="Home", api_id=7999)
            db.add(team)
            db.commit()

            with pytest.raises(ValueError, match="team identity conflict"):
                _upsert_fixture(db, "epl", fixture())

            db.flush()
            db.expire_all()
            stored = db.scalar(select(Team).where(Team.name == "Home Club"))
            assert stored.api_id == 7999
            assert db.scalar(select(Match).where(Match.ext_id == "af-88001")) is None
            assert db.scalar(select(Team).where(Team.name == "Away Club")) is None
    finally:
        engine.dispose()


def test_upsert_fixture_rejects_same_provider_team_id_before_writes():
    engine = make_db()
    try:
        with Session(engine) as db:
            with pytest.raises(ValueError, match="invalid or identical"):
                _upsert_fixture(db, "epl", fixture(away_api_id=7101))

            assert db.scalar(select(Team)) is None
            assert db.scalar(select(Match)) is None
    finally:
        engine.dispose()


def test_upsert_fixture_requires_caller_rollback_after_late_team_conflict():
    engine = make_db()
    try:
        with Session(engine) as db:
            conflict = Team(sport="SOC", name="Away Club", short="Away", api_id=7998)
            db.add(conflict)
            db.commit()

            with pytest.raises(ValueError, match="team identity conflict"):
                _upsert_fixture(
                    db,
                    "epl",
                    fixture(home="New Home Club", away="Away Club"),
                )

            # _upsert_fixture does not own the transaction. Its first team
            # insert is still pending until the caller rolls back.
            assert db.scalar(select(Team).where(Team.name == "New Home Club")) is not None
            assert db.scalar(select(Match).where(Match.ext_id == "af-88001")) is None

            db.rollback()
            assert db.scalar(select(Team).where(Team.name == "New Home Club")) is None
            assert db.scalar(select(Team).where(Team.name == "Away Club")).api_id == 7998
    finally:
        engine.dispose()
