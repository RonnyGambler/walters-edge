"""Regression coverage for fixture-scoped savepoints in Soccer live sync."""

import datetime as dt

import tests._shims  # noqa: F401
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import cache
from app.db import Base
from app.engine import competition_resolver, pipeline as engine_pipeline
from app.ingest.api_football import LEAGUE_IDS
from app.models import Match, Team


class FakeApiFootball:
    def __init__(self, fixtures):
        self._fixtures = fixtures

    def fixtures(self, day):
        return {"data": self._fixtures}


def provider_fixture(fixture_id, home_name, home_id, away_name, away_id):
    return {
        "league": {"id": next(iter(LEAGUE_IDS.values())), "round": "Regular Season"},
        "fixture": {
            "id": fixture_id,
            "date": "2027-01-02T15:00:00+00:00",
            "status": {"short": "NS"},
        },
        "teams": {
            "home": {"name": home_name, "id": home_id},
            "away": {"name": away_name, "id": away_id},
        },
        "goals": {"home": None, "away": None},
    }


def test_soc_sync_savepoint_discards_partial_rejected_fixture_and_keeps_next_valid(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    try:
        with Session(engine) as db:
            Base.metadata.create_all(engine)
            db.add(Team(sport="SOC", name="Existing Away", short="Existing Away", api_id=7998))
            db.commit()

            fixtures = [
                # Home is new and is flushed before the away-team identity conflict.
                provider_fixture(88001, "Rejected Home", 7101, "Existing Away", 7102),
                provider_fixture(88002, "Valid Home", 7201, "Valid Away", 7202),
            ]
            cache_writes = []
            monkeypatch.setattr(engine_pipeline, "run", lambda value: value)
            monkeypatch.setattr(competition_resolver, "resolve_all", lambda *args: {})
            monkeypatch.setattr(cache, "set_json", lambda *args: cache_writes.append(args))

            data = engine_pipeline.Data(
                db,
                clients={"af": FakeApiFootball(fixtures), "od": object(), "om": object()},
            )
            data._soc_sync("2027-01-02")
            db.commit()

            assert db.scalar(select(Team).where(Team.name == "Rejected Home")) is None
            assert db.scalar(select(Match).where(Match.ext_id == "af-88001")) is None

            valid = db.scalar(select(Match).where(Match.ext_id == "af-88002"))
            assert valid is not None
            assert db.get(Team, valid.home_id).name == "Valid Home"
            assert db.get(Team, valid.away_id).name == "Valid Away"
            assert [entry[0] for entry in cache_writes] == ["round:epl:88002"]
    finally:
        engine.dispose()
