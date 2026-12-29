"""Isolation between legacy WaltersEngine and versioned WaltersCore prediction rows."""
import datetime as dt

import tests._shims  # noqa: F401
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app import pipeline as legacy_pipeline
from app.models import Match, ModelPrediction, Team


def _database():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    home = Team(sport="NBA", name="Home", short="H")
    away = Team(sport="NBA", name="Away", short="A")
    db.add_all([home, away])
    db.flush()
    kickoff = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=2)
    match = Match(
        sport="NBA", league="nba", ext_id="legacy-isolation",
        home_id=home.id, away_id=away.id, kickoff=kickoff,
    )
    db.add(match)
    db.flush()
    return engine, db, match


def test_legacy_writer_does_not_overwrite_versioned_engine_prediction():
    engine, db, match = _database()
    try:
        row = ModelPrediction(
            match_id=match.id, match_date=match.kickoff, sport="NBA",
            league="nba", market="spread", engine_version="walters-core-v2",
            side="home", line=-2.5, p_raw=0.61, p_cal=0.59,
            odds=1.91, edge_pct=6.0, stake=0.5, calibrated=True,
            outlier=False, updated_at=dt.datetime.now(dt.timezone.utc),
        )
        db.add(row)
        db.commit()

        legacy_pipeline._log_model_pred(
            db, match, "spread", "away", 1.0, 1.0, 8.0, 0.72, 0.50,
            "Legacy away", "legacy model", {"p_raw": 0.72}, 3.5,
        )
        db.flush()

        stored = db.scalar(select(ModelPrediction).where(
            ModelPrediction.match_id == match.id,
            ModelPrediction.market == "spread",
        ))
        assert stored is not None
        assert stored.engine_version == "walters-core-v2"
        assert stored.side == "home"
        assert stored.p_raw == 0.61
        assert stored.stake == 0.5
    finally:
        db.close()
        engine.dispose()


def test_new_legacy_prediction_is_explicitly_unversioned():
    engine, db, match = _database()
    try:
        legacy_pipeline._log_model_pred(
            db, match, "spread", "home", 1.0, 0.0, 0.0, 0.58, 0.50,
            "Legacy home", "legacy model", {"p_raw": 0.58}, -1.5,
        )
        db.flush()

        stored = db.scalar(select(ModelPrediction).where(
            ModelPrediction.match_id == match.id,
            ModelPrediction.market == "spread",
        ))
        assert stored is not None
        assert stored.engine_version is None
        assert stored.p_raw == 0.58
    finally:
        db.close()
        engine.dispose()
