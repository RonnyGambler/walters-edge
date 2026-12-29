"""Chronological, offline evaluation for SOC 1X2 shadow predictions."""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, datetime


OUTCOMES = ("home_win", "draw", "away_win")
MIN_HOLDOUT_SAMPLE = 300


def validate_observation(prediction, result):
    """Return normalized (probabilities, outcome), or raise ValueError."""
    if not isinstance(prediction, dict) or not isinstance(result, dict):
        raise ValueError("prediction and result must be objects")
    probs = []
    for key in OUTCOMES:
        value = prediction.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"invalid probability: {key}")
        value = float(value)
        if not math.isfinite(value) or not 0.0 <= value <= 1.0:
            raise ValueError(f"probability out of range: {key}")
        probs.append(value)
    if abs(sum(probs) - 1.0) > 1e-6:
        raise ValueError("1x2 probabilities must sum to 1")
    outcome = result.get("outcome")
    if outcome not in OUTCOMES:
        raise ValueError("unknown settled outcome")
    return tuple(probs), outcome


def multiclass_metrics(observations):
    """Multiclass Brier (sum over classes, mean over rows) and log loss."""
    if not observations:
        return {"n": 0, "brier": None, "log_loss": None}
    brier_total = 0.0
    loss_total = 0.0
    for probs, outcome in observations:
        target = OUTCOMES.index(outcome)
        brier_total += sum((p - (1.0 if i == target else 0.0)) ** 2
                           for i, p in enumerate(probs))
        loss_total -= math.log(max(probs[target], 1e-15))
    n = len(observations)
    return {"n": n, "brier": brier_total / n, "log_loss": loss_total / n}


def chronological_split(rows, train_fraction=0.7):
    """Split by unique kickoff date; never put the same date in both partitions."""
    if isinstance(train_fraction, bool) or not isinstance(train_fraction, (int, float)) or not 0.5 <= train_fraction <= 0.8:
        raise ValueError("train_fraction must be between 0.5 and 0.8")
    ordered = sorted(rows, key=lambda row: row["kickoff"])
    dates = sorted({row["kickoff"].date() if isinstance(row["kickoff"], datetime)
                    else row["kickoff"] for row in ordered})
    if len(dates) < 2:
        return [], []
    split_index = int(len(dates) * train_fraction)
    split_index = min(max(split_index, 1), len(dates) - 1)
    holdout_start = dates[split_index]
    train = [row for row in ordered
             if (row["kickoff"].date() if isinstance(row["kickoff"], datetime) else row["kickoff"]) < holdout_start]
    holdout = [row for row in ordered
               if (row["kickoff"].date() if isinstance(row["kickoff"], datetime) else row["kickoff"]) >= holdout_start]
    return train, holdout


def season_for(kickoff):
    day = kickoff.date() if isinstance(kickoff, datetime) else kickoff
    start = day.year if day.month >= 7 else day.year - 1
    return f"{start}-{start + 1}"


def _utc_timestamp(value, field):
    """Normalize database timestamps; naive SQLite round-trips are stored as UTC."""
    if not isinstance(value, datetime):
        raise ValueError(f"{field} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=__import__("datetime").timezone.utc)
    return value.astimezone(__import__("datetime").timezone.utc)


def validate_temporal_integrity(row):
    """Independently verify that forecast features/prediction precede kickoff and settlement does not."""
    kickoff = _utc_timestamp(row.get("kickoff"), "kickoff")
    feature_cutoff = _utc_timestamp(row.get("feature_cutoff"), "feature_cutoff")
    predicted_at = _utc_timestamp(row.get("predicted_at"), "predicted_at")
    settled_at = _utc_timestamp(row.get("settled_at"), "settled_at")
    if feature_cutoff >= kickoff:
        raise ValueError("feature_cutoff must be strictly before kickoff")
    if predicted_at < feature_cutoff:
        raise ValueError("predicted_at cannot precede feature_cutoff")
    if predicted_at >= kickoff:
        raise ValueError("predicted_at must be strictly before kickoff")
    if settled_at < kickoff:
        raise ValueError("settled_at cannot precede kickoff")
    return kickoff


def evaluate_shadow_rows(rows, *, train_fraction=0.7, min_group=30):
    """Validate temporal provenance and outcomes before chronological holdout metrics."""
    if isinstance(min_group, bool) or not isinstance(min_group, int) or min_group < 1:
        raise ValueError("min_group must be a positive integer")
    valid, rejected = [], 0
    for row in rows:
        try:
            probs, outcome = validate_observation(row["prediction"], row["result"])
            kickoff = validate_temporal_integrity(row)
            valid.append({**row, "kickoff": kickoff, "probs": probs, "outcome": outcome})
        except (KeyError, TypeError, ValueError):
            rejected += 1

    train, holdout = chronological_split(valid, train_fraction)
    overall = multiclass_metrics([(r["probs"], r["outcome"]) for r in holdout])
    groups = defaultdict(list)
    for row in holdout:
        groups[(row.get("league") or "unknown",
                row.get("season") or season_for(row["kickoff"]),
                row.get("engine_version") or "unknown")].append((row["probs"], row["outcome"]))
    breakdown = []
    for (league, season, version), observations in sorted(groups.items()):
        metrics = multiclass_metrics(observations)
        breakdown.append({
            "league": league, "season": season, "engine_version": version,
            **metrics, "meets_min_group_sample": metrics["n"] >= min_group,
        })
    train_dates = [r["kickoff"].date() if isinstance(r["kickoff"], datetime) else r["kickoff"] for r in train]
    holdout_dates = [r["kickoff"].date() if isinstance(r["kickoff"], datetime) else r["kickoff"] for r in holdout]
    return {
        "status": "descriptive_only",
        "sport": "SOC", "market": "1x2",
        "n_valid": len(valid), "n_rejected": rejected,
        "n_train": len(train), "n_holdout": len(holdout),
        "minimum_holdout_sample": MIN_HOLDOUT_SAMPLE,
        "meets_minimum_holdout_sample": len(holdout) >= MIN_HOLDOUT_SAMPLE,
        "train_end": max(train_dates).isoformat() if train_dates else None,
        "holdout_start": min(holdout_dates).isoformat() if holdout_dates else None,
        "holdout_metrics": overall,
        "groups": breakdown,
        "min_group_sample": min_group,
        "activation_allowed": False,
        "notes": [
            "Holdout is strictly later than the training dates.",
            "Group metrics are descriptive; groups below min_group are low-sample.",
            "Rows without valid pre-kickoff feature/prediction timestamps or post-kickoff settlement are rejected.",
            "A holdout below 300 observations is insufficient for performance conclusions.",
            "No calibration, live prediction, stake, or activation is performed.",
        ],
    }
