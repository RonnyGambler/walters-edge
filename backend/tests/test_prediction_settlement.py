"""Regression tests for side-relative spread settlement across legacy and versioned rows."""
import datetime as dt

import pytest
import tests._shims  # noqa: F401
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app import pipeline
from app.models import Match, ModelPrediction, Team


@pytest.mark.parametrize(
    ("side", "selected_line", "home_score", "away_score", "expected"),
    [
        ("away", 3.5, 100, 98, "win"),
        ("away", 3.5, 100, 95, "loss"),
        ("away", -3.0, 100, 103, "push"),
        ("home", -3.5, 105, 100, "win"),
        ("home", -3.5, 103, 100, "loss"),
    ],
)
def test_spread_settlement_uses_selected_side_line(
    side, selected_line, home_score, away_score, expected
):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    try:
        home = Team(sport="NBA", name="Home", short="H")
        away = Team(sport="NBA", name="Away", short="A")
        db.add_all([home, away])
        db.flush()
        kickoff = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=2)
        match = Match(
            sport="NBA", league="nba", ext_id="settlement-side-test",
            home_id=home.id, away_id=away.id, kickoff=kickoff,
            status="final", home_score=home_score, away_score=away_score,
        )
        db.add(match)
        db.flush()
        original_updated_at = kickoff - dt.timedelta(minutes=10)
        row = ModelPrediction(
            match_id=match.id, match_date=kickoff, sport="NBA", league="nba",
            market="spread", side=side, line=selected_line, odds=1.91,
            p_raw=0.55, p_cal=0.55, edge_pct=0.0, stake=0.0,
            calibrated=False, outlier=False, engine_version="walters-core-v2",
            updated_at=original_updated_at,
        )
        db.add(row)
        db.commit()

        assert pipeline.settle_predictions(db) == 1

        stored = db.scalar(select(ModelPrediction).where(
            ModelPrediction.match_id == match.id,
            ModelPrediction.market == "spread",
        ))
        assert stored.result == expected
        stored_stamp = stored.updated_at
        if stored_stamp.tzinfo is None:
            stored_stamp = stored_stamp.replace(tzinfo=dt.timezone.utc)
        assert stored_stamp == original_updated_at
    finally:
        db.close()
        engine.dispose()
