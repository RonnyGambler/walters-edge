"""Pregame shadow candidate pipeline for the verified soccer xG + Poisson models.

This module is intentionally opt-in: callers must provide an explicit feature
cutoff. It never writes active predictions or stakes.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import asdict
from math import isfinite

from .soccer_xg import MODEL_VERSION as XG_VERSION, SoccerXGEngine
from .soccer_xg_data import load_verified_league_xg, load_verified_team_xg
from .soccer_score_model import MODEL_VERSION as POISSON_VERSION, predict_scoreline
from .shadow_predictions import record_shadow_prediction, validate_shadow_input


UTC = dt.timezone.utc
ENGINE_VERSION = f"{XG_VERSION}+{POISSON_VERSION}"


def _utc(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def generate_soccer_shadow_prediction(
    db,
    match,
    *,
    feature_cutoff: dt.datetime,
    predicted_at: dt.datetime | None = None,
):
    """Build and persist one pregame candidate using only data available by cutoff.

    Insufficient verified league/team xG history causes abstention (None). The
    caller owns the surrounding DB transaction and commit.
    """
    cutoff = _utc(feature_cutoff)
    generated = _utc(predicted_at or dt.datetime.now(UTC))
    kickoff = _utc(match.kickoff)
    if match.sport != "SOC" or match.status == "final":
        raise ValueError("shadow xG pipeline only accepts non-final soccer matches")
    if cutoff >= kickoff or generated >= kickoff or generated < cutoff:
        raise ValueError("feature cutoff and prediction time must be pregame and ordered")

    league = load_verified_league_xg(db, match.league, cutoff)
    if league is None:
        return None
    home_rows = load_verified_team_xg(db, match.home_id, cutoff, limit=10)
    away_rows = load_verified_team_xg(db, match.away_id, cutoff, limit=10)
    if len(home_rows) < 5 or len(away_rows) < 5:
        return None

    engine = SoccerXGEngine(min_matches=5)
    ratings = engine.fit(
        [*home_rows, *away_rows], as_of=cutoff, league_xg=league.league_xg
    )
    try:
        home_xg, away_xg = engine.expected_goals(
            ratings, match.home_id, match.away_id,
            home_multiplier=league.home_multiplier,
        )
    except ValueError:
        return None
    if not all(isfinite(v) and v > 0 for v in (home_xg, away_xg)):
        return None

    probabilities = predict_scoreline(home_xg, away_xg)
    prediction = asdict(probabilities)
    feature_snapshot = {
        "league_xg": league.league_xg,
        "league_home_xg": league.home_xg,
        "league_away_xg": league.away_xg,
        "league_home_multiplier": league.home_multiplier,
        "league_fixtures": league.fixtures,
        "home_team": asdict(ratings.teams[match.home_id]),
        "away_team": asdict(ratings.teams[match.away_id]),
    }
    source_snapshot = {
        "provider": "api_football",
        "league_baseline_fixtures": league.fixtures,
        "home_team_xg_fixtures": len(home_rows),
        "away_team_xg_fixtures": len(away_rows),
        "feature_cutoff": cutoff.isoformat(),
        "data_policy": "verified paired team stats; completed matches strictly before cutoff",
    }
    validate_shadow_input(
        kickoff=kickoff,
        feature_cutoff=cutoff,
        predicted_at=generated,
        prediction=prediction,
        feature_snapshot=feature_snapshot,
        source_snapshot=source_snapshot,
    )
    return record_shadow_prediction(
        db,
        match_id=match.id,
        market="1x2",
        engine_version=ENGINE_VERSION,
        feature_cutoff=cutoff,
        predicted_at=generated,
        prediction=prediction,
        feature_snapshot=feature_snapshot,
        source_snapshot=source_snapshot,
    )
