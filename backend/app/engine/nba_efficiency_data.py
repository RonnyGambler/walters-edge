"""As-of NBA efficiency inputs from append-only, provider-stamped observations.

Only completed games and observation versions available strictly before tipoff
are eligible. This module performs no provider I/O and fails closed when the
sample is too small or paired box-score rows are ambiguous.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

UTC = dt.timezone.utc


def _utc(value: dt.datetime) -> dt.datetime:
    if not isinstance(value, dt.datetime):
        raise ValueError("cutoff must be a datetime")
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _positive_int(value, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")


def _nonnegative_int(value, name: str) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _possessions(row) -> float | None:
    values = (row.field_goals_attempted, row.free_throws_attempted,
              row.offensive_rebounds, row.turnovers)
    if not all(_nonnegative_int(value, name) for value, name in zip(
        values, ("field_goals_attempted", "free_throws_attempted",
                 "offensive_rebounds", "turnovers")
    )):
        return None
    estimate = (row.field_goals_attempted + 0.44 * row.free_throws_attempted
                - row.offensive_rebounds + row.turnovers)
    return estimate if math.isfinite(estimate) and estimate > 0 else None


@dataclass(frozen=True)
class NBATeamEfficiency:
    provider: str
    provider_team_id: str
    as_of: dt.datetime
    games: int
    offensive_rating: float
    defensive_rating: float
    pace: float
    game_ids: tuple[str, ...]
    normalizer_versions: tuple[str, ...]


def load_nba_team_efficiency(db, provider: str, provider_team_id: str,
                             cutoff: dt.datetime, *, lookback_days: int = 420,
                             limit: int = 20, min_games: int = 5) -> NBATeamEfficiency | None:
    """Build pregame team ratings using latest known paired rows from prior games.

    A version is eligible only when both game_date and observed_at are strictly
    earlier than cutoff. Later corrections cannot rewrite an earlier backtest.
    """
    from sqlalchemy import func, select
    from ..models import NBATeamGameObservation

    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider must be a non-empty string")
    if not isinstance(provider_team_id, str) or not provider_team_id.strip():
        raise ValueError("provider_team_id must be a non-empty string")
    _positive_int(lookback_days, "lookback_days")
    _positive_int(limit, "limit")
    _positive_int(min_games, "min_games")
    target = _utc(cutoff)
    since = target - dt.timedelta(days=lookback_days)

    # Rank every version known by the historical cutoff before applying
    # game-date/status filters. Filtering first could resurrect an obsolete
    # final row when a later correction moves the game or changes its status.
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
        .where(
            NBATeamGameObservation.provider == provider,
            NBATeamGameObservation.observed_at < target,
        )
        .subquery()
    )
    stmt = (
        select(NBATeamGameObservation)
        .join(ranked, NBATeamGameObservation.id == ranked.c.observation_id)
        .where(
            ranked.c.version_rank == 1,
            NBATeamGameObservation.game_date >= since,
            NBATeamGameObservation.game_date < target,
            NBATeamGameObservation.status == "final",
        )
    )
    rows = db.scalars(stmt).all()

    by_game: dict[str, list] = {}
    for row in rows:
        by_game.setdefault(row.provider_game_id, []).append(row)

    eligible = []
    for game_id, pair in by_game.items():
        if len(pair) != 2:
            continue
        first, second = pair
        if (not first.provider_game_id or not first.provider_team_id
                or not second.provider_team_id or not first.opponent_provider_team_id
                or not second.opponent_provider_team_id
                or not first.normalizer_version or not second.normalizer_version):
            continue
        if first.provider_team_id == second.provider_team_id:
            continue
        if (first.opponent_provider_team_id != second.provider_team_id
                or second.opponent_provider_team_id != first.provider_team_id):
            continue
        if (first.game_date != second.game_date
                or _utc(first.observed_at) != _utc(second.observed_at)):
            continue
        if not all(_nonnegative_int(row.points, "points") and row.points > 0
                   for row in pair):
            continue
        first_poss, second_poss = _possessions(first), _possessions(second)
        if first_poss is None or second_poss is None:
            continue
        eligible.append((game_id, first, second, first_poss, second_poss))

    eligible.sort(key=lambda item: _utc(item[1].game_date), reverse=True)
    team_games = []
    for game_id, first, second, first_poss, second_poss in eligible:
        if first.provider_team_id == provider_team_id:
            own, opponent, own_poss, opponent_poss = first, second, first_poss, second_poss
        elif second.provider_team_id == provider_team_id:
            own, opponent, own_poss, opponent_poss = second, first, second_poss, first_poss
        else:
            continue
        team_games.append((
            game_id,
            own.points / own_poss * 100.0,
            opponent.points / opponent_poss * 100.0,
            (own_poss + opponent_poss) / 2.0,
            own.normalizer_version,
            opponent.normalizer_version,
        ))

    team_games = team_games[:limit]
    if len(team_games) < min_games:
        return None
    count = len(team_games)
    offensive = sum(row[1] for row in team_games) / count
    defensive = sum(row[2] for row in team_games) / count
    pace = sum(row[3] for row in team_games) / count
    if not all(math.isfinite(value) and value > 0
               for value in (offensive, defensive, pace)):
        return None
    return NBATeamEfficiency(
        provider=provider,
        provider_team_id=provider_team_id,
        as_of=target,
        games=count,
        offensive_rating=offensive,
        defensive_rating=defensive,
        pace=pace,
        game_ids=tuple(row[0] for row in team_games),
        # Provenance covers both sides of every paired box score used.
        normalizer_versions=tuple(sorted({version for row in team_games for version in row[4:6]})),
    )


@dataclass(frozen=True)
class NBALeagueEfficiency:
    provider: str
    as_of: dt.datetime
    games: int
    offensive_rating: float
    pace: float
    game_ids: tuple[str, ...]
    normalizer_versions: tuple[str, ...]


def load_nba_league_efficiency(db, provider: str, cutoff: dt.datetime, *,
                               lookback_days: int = 420, limit: int = 500,
                               min_games: int = 30) -> NBALeagueEfficiency | None:
    """Calculate a league efficiency/pace baseline from paired, as-of games."""
    from sqlalchemy import func, select
    from ..models import NBATeamGameObservation

    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider must be a non-empty string")
    _positive_int(lookback_days, "lookback_days")
    _positive_int(limit, "limit")
    _positive_int(min_games, "min_games")
    target = _utc(cutoff)
    since = target - dt.timedelta(days=lookback_days)
    # Rank every version known by the historical cutoff before applying
    # game-date/status filters, preventing stale final rows from resurfacing.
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
        .where(
            NBATeamGameObservation.provider == provider,
            NBATeamGameObservation.observed_at < target,
        )
        .subquery()
    )
    stmt = (
        select(NBATeamGameObservation)
        .join(ranked, NBATeamGameObservation.id == ranked.c.observation_id)
        .where(
            ranked.c.version_rank == 1,
            NBATeamGameObservation.game_date >= since,
            NBATeamGameObservation.game_date < target,
            NBATeamGameObservation.status == "final",
        )
    )
    rows = db.scalars(stmt).all()

    by_game: dict[str, list] = {}
    for row in rows:
        by_game.setdefault(row.provider_game_id, []).append(row)

    eligible = []
    for game_id, pair in by_game.items():
        if len(pair) != 2:
            continue
        first, second = pair
        if (not game_id or not first.provider_team_id or not second.provider_team_id
                or not first.normalizer_version or not second.normalizer_version):
            continue
        if first.provider_team_id == second.provider_team_id:
            continue
        if (first.opponent_provider_team_id != second.provider_team_id
                or second.opponent_provider_team_id != first.provider_team_id
                or first.game_date != second.game_date
                or _utc(first.observed_at) != _utc(second.observed_at)):
            continue
        if not all(_nonnegative_int(row.points, "points") and row.points > 0
                   for row in pair):
            continue
        first_poss, second_poss = _possessions(first), _possessions(second)
        if first_poss is None or second_poss is None:
            continue
        eligible.append((game_id, first, second, first_poss, second_poss))

    eligible.sort(key=lambda item: _utc(item[1].game_date), reverse=True)
    eligible = eligible[:limit]
    if len(eligible) < min_games:
        return None
    total_points = sum(item[1].points + item[2].points for item in eligible)
    total_possessions = sum(item[3] + item[4] for item in eligible)
    offensive = total_points / total_possessions * 100.0
    pace = sum((item[3] + item[4]) / 2.0 for item in eligible) / len(eligible)
    if not all(math.isfinite(value) and value > 0 for value in (offensive, pace)):
        return None
    return NBALeagueEfficiency(
        provider=provider,
        as_of=target,
        games=len(eligible),
        offensive_rating=offensive,
        pace=pace,
        game_ids=tuple(item[0] for item in eligible),
        normalizer_versions=tuple(sorted({
            row.normalizer_version for item in eligible for row in item[1:3]
        })),
    )


@dataclass(frozen=True)
class CanonicalNBATeamEfficiency:
    """Team efficiency derived only from verified canonical NBA observations."""
    canonical_team_id: int
    as_of: dt.datetime
    games: int
    offensive_rating: float
    defensive_rating: float
    pace: float
    match_ids: tuple[int, ...]
    providers: tuple[str, ...]
    normalizer_versions: tuple[str, ...]


@dataclass(frozen=True)
class CanonicalNBALeagueEfficiency:
    """League baseline derived only from verified canonical NBA observations."""
    as_of: dt.datetime
    games: int
    offensive_rating: float
    pace: float
    match_ids: tuple[int, ...]
    providers: tuple[str, ...]
    normalizer_versions: tuple[str, ...]


def _canonical_pairs_and_rows(db, cutoff: dt.datetime, *, providers: tuple[str, ...],
                              lookback_days: int, limit: int):
    """Resolve canonical pairs at one historical information cutoff."""
    from sqlalchemy import select
    from ..models import NBATeamGameObservation
    from .nba_canonical_observation_projection import load_canonical_nba_observation_pairs

    if (not isinstance(providers, (tuple, list)) or not providers
            or any(not isinstance(value, str) or not value.strip() for value in providers)):
        raise ValueError("at least one explicit provider is required")
    rows_by_id = {}
    projected = []
    for provider in providers:
        pairs = load_canonical_nba_observation_pairs(
            db, provider=provider, as_of=cutoff, known_at=cutoff,
            lookback_days=lookback_days, limit=limit,
        )
        ids = [row_id for pair in pairs for row_id in pair.observation_ids]
        if not ids:
            continue
        rows = db.scalars(
            select(NBATeamGameObservation).where(
                NBATeamGameObservation.id.in_(ids),
                NBATeamGameObservation.provider == provider,
            )
        ).all()
        provider_rows = {row.id: row for row in rows}
        for pair in pairs:
            if any(row_id not in provider_rows for row_id in pair.observation_ids):
                continue
            first, second = (provider_rows[row_id] for row_id in pair.observation_ids)
            projected.append((pair, first, second))
    # Same canonical match may be present in more than one provider. Keep one
    # deterministic provider-scoped source, never blend duplicate game rows.
    by_match = {}
    for item in sorted(projected, key=lambda item: (item[0].canonical_match_id, item[0].provider)):
        by_match.setdefault(item[0].canonical_match_id, item)
    return sorted(by_match.values(), key=lambda item: item[0].game_date, reverse=True)


def load_canonical_nba_team_efficiency(
    db, canonical_team_id: int, cutoff: dt.datetime, *,
    providers: tuple[str, ...], lookback_days: int = 420,
    limit: int = 20, min_games: int = 5,
) -> CanonicalNBATeamEfficiency | None:
    """Calculate a canonical team's pregame ratings from verified historical pairs.

    Provider claims and observations must both have been known strictly before
    cutoff. Cross-provider duplicate matches are counted once, using a stable
    provider ordering rather than combining potentially different box scores.
    """
    if isinstance(canonical_team_id, bool) or not isinstance(canonical_team_id, int) or canonical_team_id < 1:
        raise ValueError("canonical_team_id must be a positive integer")
    _positive_int(lookback_days, "lookback_days")
    _positive_int(limit, "limit")
    _positive_int(min_games, "min_games")
    target = _utc(cutoff)
    games = []
    for pair, first, second in _canonical_pairs_and_rows(
        db, target, providers=providers, lookback_days=lookback_days, limit=500,
    ):
        if canonical_team_id == pair.canonical_team_ids[0]:
            own, opponent = first, second
        elif canonical_team_id == pair.canonical_team_ids[1]:
            own, opponent = second, first
        else:
            continue
        own_poss, opponent_poss = _possessions(own), _possessions(opponent)
        if own_poss is None or opponent_poss is None or not _nonnegative_int(own.points, "points") or not _nonnegative_int(opponent.points, "points") or own.points <= 0 or opponent.points <= 0:
            continue
        games.append((pair, own, opponent, own_poss, opponent_poss))
    games = games[:limit]
    if len(games) < min_games:
        return None
    count = len(games)
    offensive = sum(item[1].points / item[3] * 100.0 for item in games) / count
    defensive = sum(item[2].points / item[4] * 100.0 for item in games) / count
    pace = sum((item[3] + item[4]) / 2.0 for item in games) / count
    if not all(math.isfinite(value) and value > 0 for value in (offensive, defensive, pace)):
        return None
    return CanonicalNBATeamEfficiency(
        canonical_team_id=canonical_team_id, as_of=target, games=count,
        offensive_rating=offensive, defensive_rating=defensive, pace=pace,
        match_ids=tuple(item[0].canonical_match_id for item in games),
        providers=tuple(sorted({item[0].provider for item in games})),
        normalizer_versions=tuple(sorted({
            row.normalizer_version for item in games for row in item[1:3]
        })),
    )


def load_canonical_nba_league_efficiency(
    db, cutoff: dt.datetime, *, providers: tuple[str, ...],
    lookback_days: int = 420, limit: int = 500, min_games: int = 30,
) -> CanonicalNBALeagueEfficiency | None:
    """Calculate a weighted league baseline from verified canonical game pairs."""
    _positive_int(lookback_days, "lookback_days")
    _positive_int(limit, "limit")
    _positive_int(min_games, "min_games")
    target = _utc(cutoff)
    games = _canonical_pairs_and_rows(
        db, target, providers=providers, lookback_days=lookback_days, limit=limit,
    )[:limit]
    eligible = []
    for pair, first, second in games:
        first_poss, second_poss = _possessions(first), _possessions(second)
        if first_poss is None or second_poss is None:
            continue
        if not _nonnegative_int(first.points, "points") or not _nonnegative_int(second.points, "points") or first.points <= 0 or second.points <= 0:
            continue
        eligible.append((pair, first, second, first_poss, second_poss))
    if len(eligible) < min_games:
        return None
    total_points = sum(item[1].points + item[2].points for item in eligible)
    total_possessions = sum(item[3] + item[4] for item in eligible)
    offensive = total_points / total_possessions * 100.0
    pace = sum((item[3] + item[4]) / 2.0 for item in eligible) / len(eligible)
    if not all(math.isfinite(value) and value > 0 for value in (offensive, pace)):
        return None
    return CanonicalNBALeagueEfficiency(
        as_of=target, games=len(eligible), offensive_rating=offensive, pace=pace,
        match_ids=tuple(item[0].canonical_match_id for item in eligible),
        providers=tuple(sorted({item[0].provider for item in eligible})),
        normalizer_versions=tuple(sorted({
            row.normalizer_version for item in eligible for row in item[1:3]
        })),
    )
