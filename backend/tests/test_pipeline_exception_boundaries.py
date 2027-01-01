"""Regression tests for fixture-vs-infrastructure exception boundaries."""
import datetime as dt

import pytest
import tests._shims  # noqa: F401
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import Base
from app.engine import pipeline


def test_fixture_enumeration_failure_propagates(monkeypatch):
    class BrokenAdapter:
        def fixtures(self, day, sport):
            raise RuntimeError("fixture source unavailable")

    monkeypatch.setattr(pipeline, "load_params_for_sport", lambda sport: {})
    with pytest.raises(RuntimeError, match="fixture source unavailable"):
        pipeline.run_pipeline(
            "2027-01-01", "NBA", data=BrokenAdapter(), params={},
        )


def test_sqlalchemy_failure_in_fixture_store_propagates_and_stops_batch(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    now = dt.datetime(2027, 1, 1, 12, tzinfo=dt.timezone.utc)
    visited = []

    class SessionBackedAdapter:
        def __init__(self, db):
            self.db = db

        def fixtures(self, day, sport):
            return [
                {"id": 1, "sport": sport, "kickoff": now},
                {"id": 2, "sport": sport, "kickoff": now + dt.timedelta(hours=1)},
            ]

        def store(self, fx, output, odds):
            visited.append(fx["id"])
            raise SQLAlchemyError("database connection lost")

    with Session(engine) as db:
        adapter = SessionBackedAdapter(db)
        monkeypatch.setattr(
            pipeline, "process",
            lambda fx, data, params: ({"p14": {}}, None),
        )
        with pytest.raises(SQLAlchemyError, match="database connection lost"):
            pipeline.run_pipeline(
                "2027-01-01", "NBA", data=adapter, params={},
            )

    assert visited == [1]
    engine.dispose()
