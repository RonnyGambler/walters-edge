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
from .fixture_stats_worker import sync_fixture_stats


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
    enrichment_summary: dict | None = None,
):
    """Build and persist one pregame candidate using only data available by cutoff.

    Insufficient verified league/team xG history causes abstention (None). The
    caller owns the surrounding DB transaction and commit.
    """
    cutoff = _utc(feature_cutoff)
    generated = _utc(predicted_at or dt.datetime.now(UTC))
    kickoff = _utc(match.kickoff)
    if match.sport != "SOC" or match.status != "scheduled":
        raise ValueError("shadow xG pipeline only accepts scheduled soccer matches")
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
        "league_fixture_ids": list(league.fixture_ids),
        "home_team": asdict(ratings.teams[match.home_id]),
        "away_team": asdict(ratings.teams[match.away_id]),
    }
    source_snapshot = {
        "provider": "api_football",
        "league_baseline_fixtures": league.fixtures,
        "home_team_xg_fixtures": len(home_rows),
        "away_team_xg_fixtures": len(away_rows),
        "home_team_fixture_ids": [row.fixture_id for row in home_rows],
        "away_team_fixture_ids": [row.fixture_id for row in away_rows],
        "home_team_observations": [
            {"fixture_id": row.fixture_id, "played_at": _utc(row.played_at).isoformat(),
             "xg_for": row.xg_for, "xg_against": row.xg_against}
            for row in home_rows
        ],
        "away_team_observations": [
            {"fixture_id": row.fixture_id, "played_at": _utc(row.played_at).isoformat(),
             "xg_for": row.xg_for, "xg_against": row.xg_against}
            for row in away_rows
        ],
        "feature_cutoff": cutoff.isoformat(),
        "data_policy": "verified paired team stats; completed matches strictly before cutoff",
    }
    if enrichment_summary is not None:
        source_snapshot["historical_enrichment"] = dict(enrichment_summary)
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



def enrich_and_generate_soccer_shadow_prediction(
    db,
    match,
    *,
    feature_cutoff: dt.datetime,
    predicted_at: dt.datetime | None = None,
    max_fixtures: int = 10,
    api=None,
):
    """Opt-in, team-scoped historical enrichment followed by a shadow-only prediction.

    The worker is restricted to the target teams and fixtures strictly before
    feature_cutoff. The caller owns the transaction and must commit or rollback.
    This function never invokes the live pipeline or changes stakes.
    """
    cutoff = _utc(feature_cutoff)
    generated = _utc(predicted_at or dt.datetime.now(UTC))
    kickoff = _utc(match.kickoff)
    if match.sport != "SOC" or match.status == "final":
        raise ValueError("shadow xG pipeline only accepts non-final soccer matches")
    if cutoff >= kickoff or generated >= kickoff or generated < cutoff:
        raise ValueError("feature cutoff and prediction time must be pregame and ordered")
    if not isinstance(max_fixtures, int) or isinstance(max_fixtures, bool) or not 1 <= max_fixtures <= 100:
        raise ValueError("max_fixtures must be between 1 and 100")

    enrichment = sync_fixture_stats(
        db,
        league=match.league,
        season=(kickoff.year if kickoff.month >= 7 else kickoff.year - 1),
        max_fixtures=max_fixtures,
        api=api,
        at=generated,
        before=cutoff,
        team_ids=(match.home_id, match.away_id),
    )
    return generate_soccer_shadow_prediction(
        db,
        match,
        feature_cutoff=cutoff,
        predicted_at=generated,
        enrichment_summary=enrichment,
    )
