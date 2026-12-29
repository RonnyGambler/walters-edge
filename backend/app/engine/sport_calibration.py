"""Independent offline calibration candidates for each sport.

Candidates are deliberately inactive. Production activation remains a separate,
reviewed operation after model-version and holdout checks.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Iterable

from . import calibration as cal

SUPPORTED_SPORTS = {"NBA", "SOC"}

def load_versioned_prediction_rows(db, sport: str) -> tuple[list[tuple], str]:
    """Load settled predictions only when their stored forecast timestamp predates kickoff."""
    from sqlalchemy import select
    from ..models import ModelPrediction

    key = str(sport or "").upper()
    if key not in SUPPORTED_SPORTS:
        raise ValueError("sport must be NBA or SOC")
    version = cal.production_engine_version(key)
    query = (
        select(
            ModelPrediction.match_date,
            ModelPrediction.p_raw,
            ModelPrediction.result,
            ModelPrediction.engine_version,
        )
        .where(
            ModelPrediction.sport == key,
            ModelPrediction.market == "spread",
            ModelPrediction.result.in_(("win", "loss")),
            ModelPrediction.p_raw.is_not(None),
            ModelPrediction.engine_version == version,
            ModelPrediction.updated_at < ModelPrediction.match_date,
        )
        .order_by(ModelPrediction.match_date, ModelPrediction.id)
    )
    rows = db.execute(query).all()
    versions = {row.engine_version for row in rows if row.engine_version}
    if len(versions) > 1:
        raise RuntimeError(f"{key}: se encontraron varias versiones de motor: {sorted(versions)}")
    return (
        [(row.match_date, row.p_raw, int(row.result == "win")) for row in rows],
        next(iter(versions)) if versions else version,
    )



def _date(value):
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        return dt.date.fromisoformat(value[:10])
    raise ValueError("prediction date is required")


def prepare_predictions(rows: Iterable[tuple]) -> list[tuple]:
    """Validate and chronologically sort (date, p_raw, result) observations."""
    out = []
    for row in rows:
        if len(row) != 3:
            continue
        try:
            day = _date(row[0])
            if isinstance(row[1], bool) or isinstance(row[2], bool):
                continue
            probability = float(row[1])
            result = row[2]
        except (TypeError, ValueError, OverflowError):
            continue
        # Do not coerce fractional labels (e.g. 0.8 -> 0) into valid outcomes.
        if (not math.isfinite(probability) or not 0 < probability < 1
                or not isinstance(result, int) or result not in (0, 1)):
            continue
        out.append((day, probability, result))
    return sorted(out, key=lambda item: item[0])


def split_by_date(data: list[tuple], train_fraction: float = 0.60) -> tuple[list[tuple], list[tuple]]:
    """Split chronological observations by whole dates, never by row count."""
    if not 0.5 <= train_fraction <= 0.8:
        raise ValueError("train_fraction must be between 0.5 and 0.8")
    if not data:
        return [], []
    unique_days = sorted({row[0] for row in data})
    day_cut = int(len(unique_days) * train_fraction)
    if day_cut < 1 or day_cut >= len(unique_days):
        return [], []
    train_days = set(unique_days[:day_cut])
    train = [row for row in data if row[0] in train_days]
    holdout = [row for row in data if row[0] not in train_days]
    return train, holdout


def build_candidate(sport: str, rows: Iterable[tuple], *, engine_version: str,
                    source: str, min_rows: int = 300, train_fraction: float = 0.60) -> dict:
    """Fit and evaluate one sport in chronological order; never activate automatically."""
    sport = str(sport).upper()
    if sport not in SUPPORTED_SPORTS:
        raise ValueError("sport must be NBA or SOC")
    if not engine_version or not source:
        raise ValueError("engine_version and source are required")
    if min_rows < 20 or not 0.5 <= train_fraction <= 0.8:
        raise ValueError("invalid calibration sample/split configuration")

    data = prepare_predictions(rows)
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    provenance = {
        "source": source,
        "sport": sport,
        "engine_version": engine_version,
        "n_versioned": len(data) if source == "versioned_production_predictions" else 0,
        "n_oos": 0,
        "verified": source == "versioned_production_predictions",
    }
    inactive = {
        "sport": sport, "engine_version": engine_version,
        "A": 1.0, "B": 0.0, "active": False, "n": len(data),
        "trained_at": now, "metrics": {}, "provenance": provenance,
        "eligible_for_admin_activation": False,
    }
    if len(data) < min_rows:
        inactive["reason"] = f"datos insuficientes para {sport}: {len(data)} < {min_rows}"
        return inactive

    # Keep all observations from each calendar date in one partition.
    train, holdout = split_by_date(data, train_fraction)
    if not train or not holdout:
        inactive["reason"] = "fechas insuficientes para separar train/holdout"
        return inactive
    if len(train) < 10 or len(holdout) < 10:
        inactive["reason"] = "muestra insuficiente en train/holdout"
        return inactive

    try:
        a, b = cal.fit_platt([p for _, p, _ in train], [y for _, _, y in train])
    except ValueError as exc:
        inactive["reason"] = f"train no calibrable para {sport}: {exc}"
        return inactive
    raw = [p for _, p, _ in holdout]
    ys = [y for _, _, y in holdout]
    calibrated = [cal.sigmoid(a * cal.logit(p) + b) for p in raw]
    provenance["n_oos"] = len(holdout)
    metrics = {
        "brier_before": cal.brier(raw, ys),
        "brier_after": cal.brier(calibrated, ys),
        "logloss_before": cal.log_loss(raw, ys),
        "logloss_after": cal.log_loss(calibrated, ys),
        "n_train": len(train),
        "n_holdout": len(holdout),
        "train_end": train[-1][0].isoformat(),
        "holdout_start": holdout[0][0].isoformat(),
    }
    improved = cal.should_activate(
        metrics["brier_before"], metrics["brier_after"],
        metrics["logloss_before"], metrics["logloss_after"],
    )
    # Fit final coefficients on all chronological OOS observations only after
    # the holdout evaluation has been recorded. Candidate remains inactive.
    try:
        final_a, final_b = cal.fit_platt([p for _, p, _ in data], [y for _, _, y in data])
    except ValueError as exc:
        inactive["reason"] = f"muestra completa no calibrable para {sport}: {exc}"
        return inactive
    enough_oos = len(holdout) >= cal.MIN_VERSIONED_CALIBRATION_ROWS
    eligible = bool(
        improved and enough_oos and provenance["verified"]
        and provenance["n_versioned"] >= cal.MIN_VERSIONED_CALIBRATION_ROWS
    )
    inactive.update({
        "A": final_a, "B": final_b, "metrics": metrics,
        "eligible_for_admin_activation": eligible,
        "reason": (
            "mejora ambas métricas en holdout; requiere revisión y activación manual"
            if eligible else
            "holdout insuficiente: se requieren al menos 300 observaciones OOS"
            if not enough_oos else
            "no mejora simultáneamente Brier y log-loss en holdout"
            if not improved else
            "procedencia versionada no válida para activación"
        ),
    })
    return inactive
