"""Chronological, stake-free walk-forward evaluation for NBA efficiency shadow model."""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

from .nba_efficiency_data import load_nba_league_efficiency, load_nba_team_efficiency
from .nba_model import project_game

UTC = dt.timezone.utc


def _utc(value: dt.datetime) -> dt.datetime:
    if not isinstance(value, dt.datetime):
        raise ValueError("evaluation boundaries must be datetimes")
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _positive_int(value, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")


@dataclass(frozen=True)
class NBAWalkForwardGame:
    provider_game_id: str
    cutoff: dt.datetime
    first_team_id: str
    second_team_id: str
    predicted_first_points: float
    predicted_second_points: float
    actual_first_points: int
    actual_second_points: int
    first_absolute_error: float
    second_absolute_error: float


@dataclass(frozen=True)
class NBAWalkForwardReport:
    provider: str
    start: dt.datetime
    end: dt.datetime
    evaluated: int
    skipped: int
    mean_absolute_error: float | None
    root_mean_squared_error: float | None
    games: tuple[NBAWalkForwardGame, ...]
    engine_version: str = "nba-efficiency-pace-v1"
    invalid_targets: int = 0
    normalizer_versions: tuple[str, ...] = ()


def evaluate_nba_walk_forward(db, provider: str, start: dt.datetime, end: dt.datetime, *,
                              max_games: int = 500, lookback_days: int = 420,
                              team_limit: int = 20, min_team_games: int = 5,
                              min_league_games: int = 30) -> NBAWalkForwardReport:
    """Predict team points for final games from ratings available before tipoff.

    Since the observation schema has no venue flag, team ordering is stable but
    arbitrary and home-court adjustment is neutral. This evaluates point accuracy,
    not home/away winner probabilities, market edge, calibration, or stakes.
    """
    from sqlalchemy import func, select
    from ..models import NBATeamGameObservation

    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider must be a non-empty string")
    _positive_int(max_games, "max_games")
    _positive_int(lookback_days, "lookback_days")
    _positive_int(team_limit, "team_limit")
    _positive_int(min_team_games, "min_team_games")
    _positive_int(min_league_games, "min_league_games")
    start_boundary, end_boundary = _utc(start), _utc(end)
    if start_boundary >= end_boundary:
        raise ValueError("start must be earlier than end")

    # Select the latest provider version first, then apply the evaluation
    # window and final-status filters. Otherwise a corrected date/status can
    # leave an obsolete version inside the window and be scored as ground truth.
    ranked = (
        select(
            NBATeamGameObservation.id.label("observation_id"),
            func.row_number().over(
                partition_by=(
                    NBATeamGameObservation.provider_game_id,
                    NBATeamGameObservation.provider_team_id,
                ),
                order_by=(
                    NBATeamGameObservation.observed_at.desc(),
                    NBATeamGameObservation.id.desc(),
                ),
            ).label("version_rank"),
        )
        .where(NBATeamGameObservation.provider == provider)
        .subquery()
    )
    target_rows = db.scalars(
        select(NBATeamGameObservation)
        .join(ranked, NBATeamGameObservation.id == ranked.c.observation_id)
        .where(
            ranked.c.version_rank == 1,
            NBATeamGameObservation.game_date >= start_boundary,
            NBATeamGameObservation.game_date < end_boundary,
            NBATeamGameObservation.status == "final",
        )
        .order_by(NBATeamGameObservation.game_date, NBATeamGameObservation.id)
    ).all()
    by_game: dict[str, list] = {}
    for row in target_rows:
        by_game.setdefault(row.provider_game_id, []).append(row)

    targets = []
    invalid_targets = 0
    for game_id, pair in by_game.items():
        if len(pair) != 2:
            invalid_targets += 1
            continue
        a, b = pair
        if (not game_id or not a.provider_team_id or not b.provider_team_id
                or a.provider_team_id == b.provider_team_id
                or a.opponent_provider_team_id != b.provider_team_id
                or b.opponent_provider_team_id != a.provider_team_id
                or _utc(a.game_date) != _utc(b.game_date)
                # Target labels must be one coherent provider observation pair.
                # Otherwise a correction from one side can be scored against an
                # older opponent row even though the predictor is point-in-time.
                or _utc(a.observed_at) != _utc(b.observed_at)
                or not isinstance(a.normalizer_version, str)
                or not a.normalizer_version.strip()
                or a.normalizer_version != b.normalizer_version
                or not isinstance(a.points, int) or isinstance(a.points, bool) or a.points <= 0
                or not isinstance(b.points, int) or isinstance(b.points, bool) or b.points <= 0):
            invalid_targets += 1
            continue
        targets.append((game_id, a, b))
    targets.sort(key=lambda item: _utc(item[1].game_date))
    targets = targets[:max_games]

    results: list[NBAWalkForwardGame] = []
    skipped = invalid_targets
    normalizer_versions: set[str] = set()
    for game_id, a, b in targets:
        cutoff = _utc(a.game_date)
        # Deterministic side ordering only; there is no venue information in this schema.
        first_team, second_team = sorted((a, b), key=lambda row: row.provider_team_id)
        first_rating = load_nba_team_efficiency(
            db, provider, first_team.provider_team_id, cutoff,
            lookback_days=lookback_days, limit=team_limit, min_games=min_team_games,
        )
        second_rating = load_nba_team_efficiency(
            db, provider, second_team.provider_team_id, cutoff,
            lookback_days=lookback_days, limit=team_limit, min_games=min_team_games,
        )
        league = load_nba_league_efficiency(
            db, provider, cutoff, lookback_days=lookback_days,
            min_games=min_league_games,
        )
        if first_rating is None or second_rating is None or league is None:
            skipped += 1
            continue
        try:
            projection = project_game(
                home_off_rating=first_rating.offensive_rating,
                home_def_rating=first_rating.defensive_rating,
                away_off_rating=second_rating.offensive_rating,
                away_def_rating=second_rating.defensive_rating,
                home_pace=first_rating.pace,
                away_pace=second_rating.pace,
                league_off_rating=league.offensive_rating,
            )
        except ValueError:
            skipped += 1
            continue
        normalizer_versions.update(first_rating.normalizer_versions)
        normalizer_versions.update(second_rating.normalizer_versions)
        normalizer_versions.update(league.normalizer_versions)
        actual_by_team = {a.provider_team_id: a.points, b.provider_team_id: b.points}
        actual_first = actual_by_team[first_team.provider_team_id]
        actual_second = actual_by_team[second_team.provider_team_id]
        first_error = abs(projection.home_points - actual_first)
        second_error = abs(projection.away_points - actual_second)
        results.append(NBAWalkForwardGame(
            provider_game_id=game_id,
            cutoff=cutoff,
            first_team_id=first_team.provider_team_id,
            second_team_id=second_team.provider_team_id,
            predicted_first_points=projection.home_points,
            predicted_second_points=projection.away_points,
            actual_first_points=actual_first,
            actual_second_points=actual_second,
            first_absolute_error=first_error,
            second_absolute_error=second_error,
        ))

    count = len(results)
    errors = [value for game in results
              for value in (game.first_absolute_error, game.second_absolute_error)]
    mae = sum(errors) / len(errors) if errors else None
    rmse = math.sqrt(sum(value * value for value in errors) / len(errors)) if errors else None
    return NBAWalkForwardReport(
        provider=provider, start=start_boundary, end=end_boundary, evaluated=count,
        skipped=skipped, mean_absolute_error=mae,
        root_mean_squared_error=rmse, games=tuple(results),
        invalid_targets=invalid_targets,
        normalizer_versions=tuple(sorted(normalizer_versions)),
    )
