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
