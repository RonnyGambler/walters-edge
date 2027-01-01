"""Transaction isolation for per-fixture prediction persistence."""
import datetime as dt

import tests._shims  # noqa: F401
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app.engine import pipeline
from app.models import Match, ModelPrediction, Team


def test_failed_fixture_rolls_back_its_partial_writes_without_losing_prior_fixtures(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    now = dt.datetime(2026, 12, 29, 12, tzinfo=dt.timezone.utc)
    with Session(engine) as db:
        home = Team(sport="NBA", name="Home", short="H")
        away = Team(sport="NBA", name="Away", short="A")
        db.add_all([home, away])
        db.flush()
        matches = [
            Match(sport="NBA", league="nba", ext_id=f"fixture-{i}",
                  home_id=home.id, away_id=away.id,
                  kickoff=now + dt.timedelta(hours=i))
            for i in (1, 2)
        ]
        db.add_all(matches)
        db.commit()

        fixtures = [
            {"id": match.id, "sport": "NBA", "kickoff": match.kickoff}
            for match in matches
        ]

        class FakeData:
            def __init__(self, session):
                self.db = session

            def fixtures(self, day, sport):
                return fixtures

            def store(self, fx, output, odds):
                self.db.add(ModelPrediction(
                    match_id=fx["id"], match_date=fx["kickoff"],
                    market="spread", side="none", stake=0.0,
                ))
                self.db.flush()
                if fx["id"] == fixtures[1]["id"]:
                    raise RuntimeError("simulated failure after partial write")

        monkeypatch.setattr(
            pipeline, "process",
            lambda fx, data, params: ({"p14": {}}, None),
        )
        result = pipeline.run_pipeline(
            "2026-12-29", "NBA", db=db, data=FakeData(db), params={},
        )
        db.commit()

        stored = db.scalars(
            select(ModelPrediction).order_by(ModelPrediction.match_id)
        ).all()
        assert len(result) == 1
        assert len(stored) == 1
        assert stored[0].match_id == fixtures[0]["id"]
    engine.dispose()


def test_live_soccer_sync_uses_canonical_provider_fixture_identity(monkeypatch):
    import app.engine.competition_resolver as resolver
    from app.engine.pipeline import Data
    from app.ingest.api_football import LEAGUE_IDS

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    league_id = LEAGUE_IDS["epl"]
    fixture = {
        "fixture": {
            "id": 777, "date": "2026-12-30T15:00:00Z",
            "status": {"short": "NS"},
        },
        "league": {"id": league_id, "round": "Regular Season"},
        "teams": {
            "home": {"id": 7001, "name": "Canonical Home"},
            "away": {"id": 7002, "name": "Canonical Away"},
        },
        "goals": {"home": None, "away": None},
    }

    class FakeApi:
        async def leagues(self, query):
            return {"data": []}

        async def fixtures(self, day):
            return {"data": [fixture]}

    class NoopClient:
        pass

    monkeypatch.setattr(resolver, "resolve_all", lambda *args, **kwargs: {})

    with Session(engine) as db:
        # SQLite does not always start the DBAPI transaction before SAVEPOINT.
        # Explicit BEGIN makes the outer rollback semantics deterministic.
        db.connection().exec_driver_sql("BEGIN")
        data = Data(db, clients={"af": FakeApi(), "od": NoopClient(), "om": NoopClient()})
        data._soc_sync("2026-12-30")
        db.commit()
        first = db.scalars(select(Match)).all()
        assert len(first) == 1
        assert first[0].ext_id == "af-777"
        assert first[0].fixture_id == 777

        data._soc_sync("2026-12-30")
        db.commit()
        assert len(db.scalars(select(Match)).all()) == 1
    engine.dispose()


def test_live_soccer_sync_rejects_invalid_provider_team_identity(monkeypatch):
    from app.engine.pipeline import Data
    from app.ingest.api_football import LEAGUE_IDS
    import app.engine.competition_resolver as resolver

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    fixture = {
        "fixture": {
            "id": 778, "date": "2026-12-30T15:00:00Z",
            "status": {"short": "NS"},
        },
        "league": {"id": LEAGUE_IDS["epl"], "round": "Regular Season"},
        "teams": {
            "home": {"id": 7001, "name": "Duplicate Club"},
            "away": {"id": 7001, "name": "Duplicate Club"},
        },
        "goals": {"home": None, "away": None},
    }

    class FakeApi:
        async def leagues(self, query):
            return {"data": []}

        async def fixtures(self, day):
            return {"data": [fixture]}

    class NoopClient:
        pass

    monkeypatch.setattr(resolver, "resolve_all", lambda *args, **kwargs: {})
    with Session(engine) as db:
        data = Data(db, clients={"af": FakeApi(), "od": NoopClient(), "om": NoopClient()})
        data._soc_sync("2026-12-30")
        db.commit()
        assert db.scalars(select(Match)).all() == []
        assert db.scalars(select(Team)).all() == []
    engine.dispose()


def test_run_all_commits_once_per_sport_day_batch_even_when_empty(monkeypatch):
    from unittest.mock import Mock, call

    db = Mock()
    batches = []
    monkeypatch.setattr(pipeline.W, "ORDER", ["SOC", "NBA"])
    monkeypatch.setattr(
        pipeline, "run_pipeline",
        lambda day, sport, db=None: batches.append((day, sport)) or [],
    )

    result = pipeline.run_all(db, days=(0, 1))

    assert result == 0
    assert [sport for _, sport in batches] == ["SOC", "NBA", "SOC", "NBA"]
    assert db.commit.call_count == 4


def test_run_all_stops_at_failed_batch_commit_without_claiming_later_batches(monkeypatch):
    from unittest.mock import Mock

    db = Mock()
    db.commit.side_effect = [None, RuntimeError("batch commit failed")]
    batches = []
    monkeypatch.setattr(pipeline.W, "ORDER", ["SOC", "NBA", "NFL"])
    monkeypatch.setattr(
        pipeline, "run_pipeline",
        lambda day, sport, db=None: batches.append((day, sport)) or [],
    )

    import pytest
    with pytest.raises(RuntimeError, match="batch commit failed"):
        pipeline.run_all(db, days=(0, 1))

    assert [sport for _, sport in batches] == ["SOC", "NBA"]
    assert db.commit.call_count == 2


def test_run_all_keeps_prior_batch_commit_when_later_batch_fails(monkeypatch):
    import pytest
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session
    from app.db import Base
    from app.models import Match, ModelPrediction, Team

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    now = dt.datetime(2026, 12, 29, 12, tzinfo=dt.timezone.utc)
    with Session(engine) as db:
        home = Team(sport="NBA", name="Batch Home", short="BH")
        away = Team(sport="NBA", name="Batch Away", short="BA")
        db.add_all([home, away])
        db.flush()
        match = Match(
            sport="NBA", league="nba", ext_id="batch-checkpoint",
            home_id=home.id, away_id=away.id, kickoff=now,
        )
        db.add(match)
        db.commit()

        real_commit = db.commit
        commits = 0

        def fail_second_commit():
            nonlocal commits
            if commits == 1:
                raise RuntimeError("second sport batch commit failed")
            real_commit()
            commits += 1

        db.commit = fail_second_commit
        monkeypatch.setattr(pipeline.W, "ORDER", ["SOC", "NBA"])
        def persist_one(day, sport, db=None):
            if sport == "SOC":
                db.add(ModelPrediction(
                    match_id=match.id, match_date=match.kickoff,
                    market="spread", side="none", stake=0.0,
                ))
                db.flush()
            return [{}]

        monkeypatch.setattr(pipeline, "run_pipeline", persist_one)
        with pytest.raises(RuntimeError, match="second sport batch commit failed"):
            pipeline.run_all(db, days=(0,))

        db.rollback()
        rows = db.scalars(select(ModelPrediction)).all()
        assert len(rows) == 1

    engine.dispose()


def test_live_soccer_sync_does_not_publish_unconsumed_round_cache_before_outer_commit(monkeypatch):
    import app.engine.competition_resolver as resolver
    from app import cache
    from app.engine.pipeline import Data
    from app.ingest.api_football import LEAGUE_IDS

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    fixture = {
        "fixture": {
            "id": 779, "date": "2026-12-30T15:00:00Z",
            "status": {"short": "NS"},
        },
        "league": {"id": LEAGUE_IDS["epl"], "round": "Regular Season"},
        "teams": {
            "home": {"id": 7101, "name": "Round Home"},
            "away": {"id": 7102, "name": "Round Away"},
        },
        "goals": {"home": None, "away": None},
    }

    class FakeApi:
        async def leagues(self, query):
            return {"data": []}

        async def fixtures(self, day):
            return {"data": [fixture]}

    class NoopClient:
        pass

    published = []
    monkeypatch.setattr(resolver, "resolve_all", lambda *args, **kwargs: {})
    monkeypatch.setattr(cache, "set_json", lambda *args, **kwargs: published.append(args))
    with Session(engine) as db:
        # SQLite may release a SAVEPOINT as the outermost transaction unless
        # the DBAPI transaction is explicitly begun before the sync.
        db.connection().exec_driver_sql("BEGIN")
        data = Data(db, clients={"af": FakeApi(), "od": NoopClient(), "om": NoopClient()})
        data._soc_sync("2026-12-30")
        assert db.scalars(select(Match)).all()
        db.rollback()
        assert db.scalars(select(Match)).all() == []

    assert published == []
    engine.dispose()



def test_run_pipeline_uses_custom_data_session_for_fixture_savepoint(monkeypatch):
    """A custom adapter's db session must own fixture-level rollback even without db=."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    now = dt.datetime(2026, 12, 29, 12, tzinfo=dt.timezone.utc)
    with Session(engine) as db:
        home = Team(sport="NBA", name="Adapter Home", short="AH")
        away = Team(sport="NBA", name="Adapter Away", short="AA")
        db.add_all([home, away])
        db.flush()
        matches = [
            Match(sport="NBA", league="nba", ext_id=f"adapter-fixture-{i}",
                  home_id=home.id, away_id=away.id,
                  kickoff=now + dt.timedelta(hours=i))
            for i in (1, 2)
        ]
        db.add_all(matches)
        db.commit()

        fixtures = [
            {"id": match.id, "sport": "NBA", "kickoff": match.kickoff}
            for match in matches
        ]

        class SessionBackedAdapter:
            def __init__(self, session):
                self.db = session

            def fixtures(self, day, sport):
                return fixtures

            def store(self, fx, output, odds):
                self.db.add(ModelPrediction(
                    match_id=fx["id"], match_date=fx["kickoff"],
                    market="spread", side="none", stake=0.0,
                ))
                self.db.flush()
                if fx["id"] == fixtures[1]["id"]:
                    raise RuntimeError("adapter fixture write failed")

        monkeypatch.setattr(
            pipeline, "process",
            lambda fx, data, params: ({"p14": {}}, None),
        )
        result = pipeline.run_pipeline(
            "2026-12-29", "NBA", data=SessionBackedAdapter(db), params={},
        )
        stored = db.scalars(
            select(ModelPrediction).order_by(ModelPrediction.match_id)
        ).all()
        assert len(result) == 1
        assert len(stored) == 1
        assert stored[0].match_id == fixtures[0]["id"]
    engine.dispose()
