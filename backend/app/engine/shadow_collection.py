"""Scheduled, read-only-input collection of pregame SOC shadow predictions.

This collector uses only verified local historical xG rows. It performs no provider
requests, calibration activation, stake calculation, or live prediction writes.
NBA collection remains disabled until a verified Match-to-provider-game mapping exists.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import aliased

from ..models import Match, ShadowPrediction, Team
from .shadow_engine_registry import get_shadow_engine
from .shadow_predictions import record_shadow_prediction
from .soccer_xg import SoccerXGEngine
from .soccer_xg_data import load_verified_league_xg, load_verified_team_xg


UTC = dt.timezone.utc
SOC_ENGINE = SoccerXGEngine()


def _utc(value: dt.datetime) -> dt.datetime:
    if not isinstance(value, dt.datetime):
        raise ValueError("now must be a datetime")
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


@dataclass(frozen=True)
class ShadowCollectionReport:
    sport: str
    considered: int
    recorded: int
    already_recorded: int
    insufficient_history: int
    invalid: int
    engine_version: str


def collect_soccer_shadow_predictions(
    db,
    *,
    now: dt.datetime | None = None,
    window_hours: int = 12,
    max_fixtures: int = 100,
    min_team_matches: int = 5,
    min_league_fixtures: int = 30,
) -> ShadowCollectionReport:
    """Persist one immutable SOC 1X2 shadow forecast per eligible future fixture.

    All feature loaders use the collection timestamp, not the target kickoff, so
    records that arrive later but before kickoff cannot leak into this forecast.
    """
    for value, name in ((window_hours, "window_hours"),
                        (max_fixtures, "max_fixtures"),
                        (min_team_matches, "min_team_matches"),
                        (min_league_fixtures, "min_league_fixtures")):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be a positive integer")
    cutoff = _utc(now or dt.datetime.now(UTC))
    engine = get_shadow_engine("SOC")
    home_team, away_team = aliased(Team), aliased(Team)
    matches = db.scalars(
        select(Match)
        .join(home_team, home_team.id == Match.home_id)
        .join(away_team, away_team.id == Match.away_id)
        .where(
            Match.sport == "SOC",
            Match.status == "scheduled",
            Match.kickoff > cutoff,
            Match.kickoff <= cutoff + dt.timedelta(hours=window_hours),
            home_team.sport == "SOC",
            away_team.sport == "SOC",
            Match.home_id != Match.away_id,
        )
        .order_by(Match.kickoff.asc(), Match.id.asc())
        .limit(max_fixtures)
    ).all()

    recorded = already_recorded = insufficient = invalid = 0
    for match in matches:
        existing = db.scalar(select(ShadowPrediction.id).where(
            ShadowPrediction.match_id == match.id,
            ShadowPrediction.market == "1x2",
            ShadowPrediction.engine_version == engine.version,
        ))
        if existing is not None:
            already_recorded += 1
            continue

        baseline = load_verified_league_xg(
            db, match.league, cutoff, min_fixtures=min_league_fixtures,
        )
        home_history = load_verified_team_xg(
            db, match.home_id, cutoff, limit=20,
        )
        away_history = load_verified_team_xg(
            db, match.away_id, cutoff, limit=20,
        )
        if (baseline is None or len(home_history) < min_team_matches
                or len(away_history) < min_team_matches):
            insufficient += 1
            continue
        try:
            ratings = SOC_ENGINE.fit(
                [*home_history, *away_history],
                as_of=cutoff,
                league_xg=baseline.league_xg,
            )
            result = engine.project(
                ratings=ratings,
                home_id=match.home_id,
                away_id=match.away_id,
                home_multiplier=baseline.home_multiplier,
            )
            projection = result.projection
            prediction = {
                "home_xg": projection.home_xg,
                "away_xg": projection.away_xg,
                "home_win": projection.home_win,
                "draw": projection.draw,
                "away_win": projection.away_win,
                "over_2_5": projection.over_2_5,
                "under_2_5": projection.under_2_5,
                "both_teams_score": projection.both_teams_score,
                "model_version": projection.model_version,
            }
            feature_snapshot = {
                "as_of": cutoff.isoformat(),
                "league": match.league,
                "league_fixture_ids": list(baseline.fixture_ids),
                "league_fixtures": baseline.fixtures,
                "league_xg": baseline.league_xg,
                "league_home_xg": baseline.home_xg,
                "league_away_xg": baseline.away_xg,
                "league_home_multiplier": baseline.home_multiplier,
                "home_multiplier": baseline.home_multiplier,
                "home_history_fixture_ids": [row.fixture_id for row in home_history],
                "away_history_fixture_ids": [row.fixture_id for row in away_history],
            }
            source_snapshot = {
                "provider": "api_football",
                "availability_policy": "team_stat_updated_at_strictly_before_collection_time",
                "league_fixture_ids": list(baseline.fixture_ids),
                "home_team_fixture_ids": [row.fixture_id for row in home_history],
                "away_team_fixture_ids": [row.fixture_id for row in away_history],
                "home_team_observations": [
                    {"fixture_id": row.fixture_id, "played_at": row.played_at.isoformat(),
                     "xg_for": row.xg_for, "xg_against": row.xg_against}
                    for row in home_history
                ],
                "away_team_observations": [
                    {"fixture_id": row.fixture_id, "played_at": row.played_at.isoformat(),
                     "xg_for": row.xg_for, "xg_against": row.xg_against}
                    for row in away_history
                ],
            }
            record_shadow_prediction(
                db,
                match_id=match.id,
                market="1x2",
                engine_version=result.engine_version,
                feature_cutoff=cutoff,
                predicted_at=cutoff,
                prediction=prediction,
                feature_snapshot=feature_snapshot,
                source_snapshot=source_snapshot,
            )
            recorded += 1
        except ValueError:
            invalid += 1

    return ShadowCollectionReport(
        sport="SOC",
        considered=len(matches),
        recorded=recorded,
        already_recorded=already_recorded,
        insufficient_history=insufficient,
        invalid=invalid,
        engine_version=engine.version,
    )
