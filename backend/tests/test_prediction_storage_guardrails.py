"""Persistence guardrails for model predictions and financial stake fields."""
import pytest

import tests._shims  # noqa: F401
from app.engine.pipeline import validate_prediction_for_storage


def prediction(
    *, stake=0.5, units=None, calibrated=True, complete=True,
    outlier=False, rotation_risk=False, odds=1.91, p_cal=0.6, p_raw=0.58,
    p_implied=0.5, edge=6.0, max_units=2.0, side="home",
):
    return {
        "units": stake if units is None else units,
        "p9": {"calibrated": calibrated},
        "p12": {"max_units": max_units},
        "p14": {
            "side": side, "stake": stake, "odds": odds,
            "p_raw": p_raw, "p_cal": p_cal,
            "p_implied_novig": p_implied, "edge_pct": edge,
            "flags": {
                "data_completeness": complete,
                "outlier": outlier,
                "rotation_risk": rotation_risk,
            },
        },
    }


def test_valid_calibrated_prediction_can_be_persisted():
    assert validate_prediction_for_storage(prediction()) is True


def test_incomplete_prediction_can_be_persisted_only_without_stake():
    record = prediction(stake=0.0, units=0.0, calibrated=False, complete=False, side="none", odds=None, p_cal=None, p_raw=None, p_implied=None, edge=None)
    record.pop("p9")
    assert validate_prediction_for_storage(record) is True


@pytest.mark.parametrize("record", [
    prediction(stake=True, units=True),
    prediction(stake=-0.1, units=-0.1),
    prediction(stake=float("nan"), units=float("nan")),
    prediction(stake=2.1, units=2.1, max_units=2.0),
    prediction(stake=0.5, units=0.4),
    prediction(stake=0.5, units=0.5, calibrated=False),
    prediction(stake=0.5, units=0.5, complete=False),
    prediction(stake=0.5, units=0.5, outlier=True),
    prediction(stake=0.5, units=0.5, odds=None),
    prediction(stake=0.5, units=0.5, p_cal=None),
    prediction(stake=0.5, units=0.5, p_cal=1.1),
    prediction(stake=0.5, units=0.5, p_raw=float("inf")),
    prediction(stake=0.5, units=0.5, edge=5.49),
    prediction(stake=0.5, units=0.5, edge=13.0, outlier=False),
    prediction(stake=2.0, units=2.0, edge=6.0),
    prediction(stake=0.5, units=0.5, edge=10.0),
    prediction(stake=1.0, units=1.0, edge=8.0, rotation_risk=True),
])
def test_unsafe_prediction_records_fail_closed(record):
    with pytest.raises(ValueError):
        validate_prediction_for_storage(record)


def test_zero_stake_record_rejects_malformed_guardrail_flags():
    record = prediction(stake=0.0, units=0.0)
    record["p14"]["flags"]["outlier"] = 1
    with pytest.raises(ValueError, match="flags must be booleans"):
        validate_prediction_for_storage(record)
