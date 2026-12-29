"""Write-once storage for offline candidate-engine predictions."""
from __future__ import annotations

import datetime as dt
import math
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..models import Match, ShadowPrediction


UTC = dt.timezone.utc


class ShadowPredictionConflict(ValueError):
    """A different prediction already exists for this match/market/model version."""


def _utc(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _validate_finite(value: Any, path: str = "prediction") -> None:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            raise ValueError(f"{path} must contain only finite numbers")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            _validate_finite(item, f"{path}.{key}")
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _validate_finite(item, f"{path}[{index}]")


def validate_shadow_input(*, kickoff: dt.datetime, feature_cutoff: dt.datetime,
                          predicted_at: dt.datetime, prediction: dict[str, Any],
                          feature_snapshot: dict[str, Any],
                          source_snapshot: dict[str, Any]) -> None:
    """Fail closed unless all model inputs are traceable and strictly pregame."""
    if not isinstance(prediction, dict) or not prediction:
        raise ValueError("prediction must be a non-empty object")
    if not isinstance(feature_snapshot, dict) or not feature_snapshot:
        raise ValueError("feature_snapshot must be a non-empty object")
    if not isinstance(source_snapshot, dict) or not source_snapshot:
        raise ValueError("source_snapshot must be a non-empty object")
    cutoff, start, generated = map(_utc, (feature_cutoff, kickoff, predicted_at))
    if cutoff >= start:
        raise ValueError("feature_cutoff must be strictly before kickoff")
    if generated < cutoff:
        raise ValueError("predicted_at cannot precede feature_cutoff")
    if generated >= start:
        raise ValueError("predicted_at must be strictly before kickoff")
    _validate_finite(prediction)


def record_shadow_prediction(db, *, match_id: int, market: str, engine_version: str,
                             feature_cutoff: dt.datetime, predicted_at: dt.datetime,
                             prediction: dict[str, Any],
                             feature_snapshot: dict[str, Any],
                             source_snapshot: dict[str, Any],
                             market_snapshot: dict[str, Any] | None = None) -> ShadowPrediction:
    """Persist once; identical retries are idempotent and changed calls fail."""
    match = db.get(Match, match_id)
    if match is None:
        raise ValueError("match does not exist")
    validate_shadow_input(
        kickoff=match.kickoff, feature_cutoff=feature_cutoff,
        predicted_at=predicted_at, prediction=prediction,
        feature_snapshot=feature_snapshot, source_snapshot=source_snapshot,
    )
    if not market or len(market) > 24 or not engine_version or len(engine_version) > 64:
        raise ValueError("market and engine_version are required and bounded")

    key = (
        ShadowPrediction.match_id == match_id,
        ShadowPrediction.market == market,
        ShadowPrediction.engine_version == engine_version,
    )
    expected = {
        "prediction": prediction,
        "feature_snapshot": feature_snapshot,
        "source_snapshot": source_snapshot,
        "market_snapshot": market_snapshot,
        "feature_cutoff": _utc(feature_cutoff),
        "predicted_at": _utc(predicted_at),
    }

    def existing_or_conflict():
        existing = db.scalar(select(ShadowPrediction).where(*key))
        if existing is None:
            return None
        actual = {
            "prediction": existing.prediction,
            "feature_snapshot": existing.feature_snapshot,
            "source_snapshot": existing.source_snapshot,
            "market_snapshot": existing.market_snapshot,
            "feature_cutoff": _utc(existing.feature_cutoff),
            "predicted_at": _utc(existing.predicted_at),
        }
        if actual != expected:
            raise ShadowPredictionConflict(
                "shadow prediction is immutable; use a new engine version"
            )
        return existing

    existing = existing_or_conflict()
    if existing is not None:
        return existing

    row = ShadowPrediction(
        match_id=match.id, sport=match.sport, league=match.league,
        market=market, engine_version=engine_version,
        feature_cutoff=_utc(feature_cutoff), predicted_at=_utc(predicted_at),
        prediction=prediction, feature_snapshot=feature_snapshot,
        source_snapshot=source_snapshot, market_snapshot=market_snapshot,
    )
    try:
        # A savepoint prevents a uniqueness race from rolling back unrelated caller work.
        with db.begin_nested():
            db.add(row)
            db.flush()
        return row
    except IntegrityError as exc:
        existing = existing_or_conflict()
        if existing is not None:
            return existing
        raise ShadowPredictionConflict(
            "concurrent shadow prediction already recorded"
        ) from exc
