"""Exact provider-identity handling for SOC injury snapshot projection."""
from types import SimpleNamespace

import tests._shims  # noqa: F401
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app.models import InjuryRec, Team
from app import pipeline


def _install_provider(monkeypatch, rows):
    result = SimpleNamespace(
        data=rows,
        provider="api_football_injuries",
        cached=False,
        stale_seconds=None,
    )
    monkeypatch.setattr(pipeline.registry, "call", lambda category, **kwargs: result)
    monkeypatch.setattr(pipeline.cache, "mark_source", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline.cache, "set_json", lambda *args, **kwargs: None)


def test_refresh_injuries_resolves_soc_team_by_exact_provider_id(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    _install_provider(monkeypatch, [{
        "sport": "SOC",
        "team": "Alias that must not drive identity",
        "player": "Example Player",
        "team_api_id": 39,
        "player_api_id": 8123,
        "status": "questionable",
        "is_qb": False,
        "value": 0.0,
    }])

    with Session(engine) as db:
        canonical = Team(sport="SOC", name="Canonical FC", short="Canonical FC", api_id=39)
        misleading_name = Team(sport="SOC", name="Alias that must not drive identity",
                               short="Alias that must not drive identity", api_id=40)
        db.add_all([canonical, misleading_name])
        db.commit()

        pipeline.refresh_injuries(db)

        stored = db.scalars(select(InjuryRec)).all()
        assert len(stored) == 1
        assert stored[0].team_id == canonical.id
        assert stored[0].player == "Example Player"
        assert stored[0].status == "questionable"
        assert db.get(Team, misleading_name.id) is not None

    engine.dispose()


def test_refresh_injuries_rejects_unmapped_soc_team_without_erasing_snapshot(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    _install_provider(monkeypatch, [{
        "sport": "SOC",
        "team": "Unknown Club",
        "player": "Example Player",
        "team_api_id": 99999,
        "player_api_id": 8123,
        "status": "out",
        "is_qb": False,
        "value": 0.0,
    }])

    with Session(engine) as db:
        team = Team(sport="SOC", name="Known FC", short="Known FC", api_id=39)
        db.add(team)
        db.flush()
        previous = InjuryRec(team_id=team.id, player="Previous report", status="doubtful",
                             is_qb=False, value=0.0, source="previous", fetched_at=pipeline.now())
        db.add(previous)
        db.commit()
        previous_id = previous.id

        pipeline.refresh_injuries(db)

        stored = db.scalars(select(InjuryRec)).all()
        assert len(stored) == 1
        assert stored[0].id == previous_id
        assert stored[0].player == "Previous report"
        assert db.scalars(select(Team).where(Team.sport == "SOC")).all() == [team]

    engine.dispose()


def test_refresh_injuries_rejects_missing_player_provider_id_without_erasing_snapshot(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    _install_provider(monkeypatch, [{
        "sport": "SOC",
        "team": "Known FC",
        "player": "Example Player",
        "team_api_id": 39,
        "status": "out",
        "is_qb": False,
        "value": 0.0,
    }])

    with Session(engine) as db:
        team = Team(sport="SOC", name="Known FC", short="Known FC", api_id=39)
        db.add(team)
        db.flush()
        previous = InjuryRec(team_id=team.id, player="Previous report", status="doubtful",
                             is_qb=False, value=0.0, source="previous", fetched_at=pipeline.now())
        db.add(previous)
        db.commit()
        previous_id = previous.id

        pipeline.refresh_injuries(db)

        stored = db.scalars(select(InjuryRec)).all()
        assert len(stored) == 1
        assert stored[0].id == previous_id
        assert stored[0].player == "Previous report"

    engine.dispose()
