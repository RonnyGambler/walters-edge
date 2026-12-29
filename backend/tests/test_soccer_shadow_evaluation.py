import datetime as dt

import pytest

from app.engine.soccer_shadow_evaluation import (
    chronological_split, evaluate_shadow_rows, multiclass_metrics,
    season_for, validate_observation,
)


UTC = dt.timezone.utc


def _row(day, outcome="home_win", league="epl", version="xg-v1",
         prediction=None):
    return {
        "kickoff": dt.datetime(2026, 8, day, 18, tzinfo=UTC),
        "feature_cutoff": dt.datetime(2026, 8, day, 17, tzinfo=UTC),
        "predicted_at": dt.datetime(2026, 8, day, 17, 1, tzinfo=UTC),
        "settled_at": dt.datetime(2026, 8, day, 20, tzinfo=UTC),
        "league": league, "season": "2026-2027", "engine_version": version,
        "prediction": prediction or {"home_win": .6, "draw": .2, "away_win": .2},
        "result": {"outcome": outcome},
    }


def test_validates_multiclass_probabilities_and_outcome():
    probs, outcome = validate_observation(
        {"home_win": .6, "draw": .2, "away_win": .2},
        {"outcome": "draw"},
    )
    assert probs == (.6, .2, .2)
    assert outcome == "draw"


@pytest.mark.parametrize("prediction", [
    {"home_win": .6, "draw": .2, "away_win": .3},
    {"home_win": float("nan"), "draw": .2, "away_win": .2},
    {"home_win": 1.1, "draw": -.1, "away_win": 0},
    {"home_win": True, "draw": 0, "away_win": 0},
])
def test_rejects_invalid_probability_vectors(prediction):
    with pytest.raises(ValueError):
        validate_observation(prediction, {"outcome": "home_win"})


def test_multiclass_metrics_perfect_forecast_is_zero():
    metrics = multiclass_metrics([((1.0, 0.0, 0.0), "home_win")])
    assert metrics["n"] == 1
    assert metrics["brier"] == 0
    assert metrics["log_loss"] == pytest.approx(0)


def test_chronological_split_never_splits_same_date():
    rows = [_row(day) for day in (1, 1, 2, 3, 4, 5, 6, 7, 8, 9)]
    train, holdout = chronological_split(rows, .6)
    assert max(r["kickoff"].date() for r in train) < min(r["kickoff"].date() for r in holdout)


def test_evaluation_reports_holdout_and_groups_without_activation():
    rows = [_row(day, "home_win" if day % 2 else "draw") for day in range(1, 11)]
    rows += [_row(day, "away_win", league="laliga", version="xg-v2") for day in range(1, 11)]
    report = evaluate_shadow_rows(rows, min_group=3)
    assert report["status"] == "descriptive_only"
    assert report["n_valid"] == 20
    assert report["n_holdout"] > 0
    assert report["holdout_metrics"]["brier"] is not None
    assert len(report["groups"]) == 2
    assert report["activation_allowed"] is False


def test_bad_rows_are_rejected_and_season_is_summer_based():
    rows = [_row(day) for day in range(1, 8)]
    rows.append(_row(8, prediction={"home_win": .4, "draw": .4, "away_win": .4}))
    report = evaluate_shadow_rows(rows)
    assert report["n_rejected"] == 1
    assert season_for(dt.date(2026, 2, 1)) == "2025-2026"


def test_report_flags_holdout_below_300_as_insufficient():
    rows = [_row(day) for day in range(1, 11)]
    report = evaluate_shadow_rows(rows)
    assert report["minimum_holdout_sample"] == 300
    assert report["meets_minimum_holdout_sample"] is False


def test_rejects_invalid_min_group():
    with pytest.raises(ValueError):
        evaluate_shadow_rows([_row(day) for day in range(1, 8)], min_group=0)


@pytest.mark.parametrize("field, value", [
    ("feature_cutoff", dt.datetime(2026, 8, 1, 18, tzinfo=UTC)),
    ("predicted_at", dt.datetime(2026, 8, 1, 18, tzinfo=UTC)),
    ("predicted_at", dt.datetime(2026, 8, 1, 16, tzinfo=UTC)),
    ("settled_at", dt.datetime(2026, 8, 1, 17, tzinfo=UTC)),
])
def test_evaluation_rejects_temporal_leakage(field, value):
    row = _row(1)
    row[field] = value
    report = evaluate_shadow_rows([row])
    assert report["n_valid"] == 0
    assert report["n_rejected"] == 1
