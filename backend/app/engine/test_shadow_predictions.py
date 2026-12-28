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
