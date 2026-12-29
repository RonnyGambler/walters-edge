import datetime as dt

import pytest

from app.engine.shadow_predictions import validate_shadow_input


UTC = dt.timezone.utc
KICKOFF = dt.datetime(2026, 12, 30, 20, tzinfo=UTC)


def _valid():
    return dict(
        kickoff=KICKOFF,
        feature_cutoff=KICKOFF - dt.timedelta(minutes=5),
        predicted_at=KICKOFF - dt.timedelta(minutes=4),
        prediction={"home_win": 0.52, "away_win": 0.28, "draw": 0.20},
        feature_snapshot={"home_xg": 1.4, "away_xg": 1.1},
        source_snapshot={"provider": "api_football", "fixture_id": 123},
    )


def test_shadow_input_accepts_traceable_pregame_prediction():
    validate_shadow_input(**_valid())


def test_shadow_input_rejects_cutoff_at_or_after_kickoff():
    values = _valid()
    values["feature_cutoff"] = KICKOFF
    with pytest.raises(ValueError, match="strictly before"):
        validate_shadow_input(**values)


def test_shadow_input_rejects_empty_provenance():
    values = _valid()
    values["source_snapshot"] = {}
    with pytest.raises(ValueError, match="source_snapshot"):
        validate_shadow_input(**values)


def test_shadow_input_rejects_nonfinite_prediction():
    values = _valid()
    values["prediction"]["home_win"] = float("nan")
    with pytest.raises(ValueError, match="finite"):
        validate_shadow_input(**values)


def test_shadow_input_rejects_generation_before_feature_cutoff():
    values = _valid()
    values["predicted_at"] = values["feature_cutoff"] - dt.timedelta(seconds=1)
    with pytest.raises(ValueError, match="cannot precede"):
        validate_shadow_input(**values)



def test_shadow_input_rejects_nested_nonfinite_prediction():
    values = _valid()
    values["prediction"]["scoreline"] = {"2-1": float("inf")}
    with pytest.raises(ValueError, match="finite"):
        validate_shadow_input(**values)



def test_shadow_record_is_idempotent_and_immutable():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.db import Base
    from app.engine.shadow_predictions import (
        ShadowPredictionConflict, record_shadow_prediction,
    )
    from app.models import Match, ShadowPrediction, Team

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        home = Team(sport="SOC", name="Home FC", short="Home")
        away = Team(sport="SOC", name="Away FC", short="Away")
        db.add_all([home, away])
        db.flush()
        match = Match(
            sport="SOC", league="epl", ext_id="shadow-test-1",
            home_id=home.id, away_id=away.id, kickoff=KICKOFF,
        )
        db.add(match)
        db.flush()

        values = _valid()
        first = record_shadow_prediction(
            db, match_id=match.id, market="1x2",
            engine_version="soccer-poisson-xg-v1",
            feature_cutoff=values["feature_cutoff"],
            predicted_at=values["predicted_at"],
            prediction=values["prediction"],
            feature_snapshot=values["feature_snapshot"],
            source_snapshot=values["source_snapshot"],
        )
        second = record_shadow_prediction(
            db, match_id=match.id, market="1x2",
            engine_version="soccer-poisson-xg-v1",
            feature_cutoff=values["feature_cutoff"],
            predicted_at=values["predicted_at"],
            prediction=values["prediction"],
            feature_snapshot=values["feature_snapshot"],
            source_snapshot=values["source_snapshot"],
        )
        assert first.id == second.id
        assert db.query(ShadowPrediction).count() == 1

        changed = dict(values["prediction"], home_win=0.55)
        with pytest.raises(ShadowPredictionConflict, match="immutable"):
            record_shadow_prediction(
                db, match_id=match.id, market="1x2",
                engine_version="soccer-poisson-xg-v1",
                feature_cutoff=values["feature_cutoff"],
                predicted_at=values["predicted_at"],
                prediction=changed,
                feature_snapshot=values["feature_snapshot"],
                source_snapshot=values["source_snapshot"],
            )
    engine.dispose()


def test_shadow_input_rejects_prediction_at_or_after_kickoff():
    values = _valid()
    values["predicted_at"] = KICKOFF
    with pytest.raises(ValueError, match="strictly before kickoff"):
        validate_shadow_input(**values)
