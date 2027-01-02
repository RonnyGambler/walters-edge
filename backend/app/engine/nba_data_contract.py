"""Provider-neutral, read-only NBA box-score contract.

Rows are accepted only when the provider identifies a completed game and both
teams' box-score records are present. This module does not fetch data or write
to the database; it creates as-of-safe inputs for the experimental NBA model.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from math import isfinite


UTC = dt.timezone.utc
MODEL_INPUT_VERSION = "nba-boxscore-contract-v1"
FTA_POSSESSION_FACTOR = 0.44


@dataclass(frozen=True)
class NBATeamGame:
    provider: str
    provider_game_id: str
    provider_team_id: str
    opponent_provider_team_id: str
    game_date: dt.datetime
    observed_at: dt.datetime
    status: str
    points: int
    field_goals_attempted: int
    free_throws_attempted: int
    offensive_rebounds: int
    turnovers: int


@dataclass(frozen=True)
class NBATeamRates:
    team_id: str
    games: int
    points: int
    possessions: float
    offensive_rating: float
    defensive_rating: float
    pace: float
    as_of: dt.datetime
    source_providers: tuple[str, ...]
    contract_version: str = MODEL_INPUT_VERSION


def _aware(value: dt.datetime, field: str) -> dt.datetime:
    if not isinstance(value, dt.datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(UTC)


def validate_team_game(row: NBATeamGame) -> NBATeamGame:
    if not isinstance(row, NBATeamGame):
        raise ValueError("row must be an NBATeamGame")
    if not all(isinstance(v, str) and v.strip() for v in (
        row.provider, row.provider_game_id, row.provider_team_id,
        row.opponent_provider_team_id,
    )):
        raise ValueError("provider and provider IDs are required")
    if row.provider_team_id == row.opponent_provider_team_id:
        raise ValueError("team and opponent IDs must differ")
    _aware(row.game_date, "game_date")
    _aware(row.observed_at, "observed_at")
    if row.status.lower() not in {"final", "completed"}:
        raise ValueError("only completed games are eligible")
    for name in ("points", "field_goals_attempted", "free_throws_attempted",
                 "offensive_rebounds", "turnovers"):
        value = getattr(row, name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    if row.points <= 0:
        raise ValueError("points must be > 0")
    if row.field_goals_attempted <= 0:
        raise ValueError("field_goals_attempted must be > 0")
    return row


def estimated_possessions(row: NBATeamGame) -> float:
    validate_team_game(row)
    possessions = (
        row.field_goals_attempted
        + FTA_POSSESSION_FACTOR * row.free_throws_attempted
        - row.offensive_rebounds
        + row.turnovers
    )
    if not isfinite(possessions) or possessions <= 0:
        raise ValueError("estimated possessions must be finite and > 0")
    return float(possessions)


def paired_games(rows: list[NBATeamGame], *, as_of: dt.datetime) -> list[tuple[NBATeamGame, NBATeamGame]]:
    """Return verified home/away-independent team pairs available before as_of.

    A provider/game must have exactly two reciprocal team rows. Duplicate,
    conflicting, incomplete, or post-cutoff observations are rejected.
    """
    cutoff = _aware(as_of, "as_of")
    grouped: dict[tuple[str, str], list[NBATeamGame]] = defaultdict(list)
    seen: set[tuple[str, str, str]] = set()
    duplicate_games: set[tuple[str, str]] = set()
    for raw in rows:
        row = validate_team_game(raw)
        game_date, observed_at = _aware(row.game_date, "game_date"), _aware(row.observed_at, "observed_at")
        if game_date >= cutoff or observed_at >= cutoff:
            continue
        key = (row.provider, row.provider_game_id, row.provider_team_id)
        game_key = (row.provider, row.provider_game_id)
        if key in seen:
            duplicate_games.add(game_key)
            continue
        seen.add(key)
        grouped[game_key].append(row)

    pairs = []
    for game_key, game_rows in grouped.items():
        if game_key in duplicate_games:
            continue
        if len(game_rows) != 2:
            continue
        a, b = game_rows
        if (a.provider_team_id != b.opponent_provider_team_id
                or b.provider_team_id != a.opponent_provider_team_id
                or _aware(a.game_date, "game_date") != _aware(b.game_date, "game_date")
                or _aware(a.observed_at, "observed_at") != _aware(b.observed_at, "observed_at")):
            continue
        try:
            estimated_possessions(a)
            estimated_possessions(b)
        except ValueError:
            continue
        pairs.append((a, b))
    return sorted(pairs, key=lambda pair: _aware(pair[0].game_date, "game_date"))


def team_rates_asof(
    rows: list[NBATeamGame], team_id: str, *, as_of: dt.datetime, min_games: int = 5
) -> NBATeamRates | None:
    """Aggregate paired team rates using only games and observations before cutoff."""
    if not isinstance(team_id, str) or not team_id.strip():
        raise ValueError("team_id is required")
    if isinstance(min_games, bool) or not isinstance(min_games, int) or min_games < 1:
        raise ValueError("min_games must be a positive integer")
    pairs = paired_games(rows, as_of=as_of)
    selected = []
    for a, b in pairs:
        if a.provider_team_id == team_id:
            selected.append((a, b))
        elif b.provider_team_id == team_id:
            selected.append((b, a))
    if len(selected) < min_games:
        return None

    points_for = points_against = possessions_for = possessions_against = 0.0
    providers = set()
    for own, opponent in selected:
        points_for += own.points
        points_against += opponent.points
        possessions_for += estimated_possessions(own)
        possessions_against += estimated_possessions(opponent)
        providers.add(own.provider)
    if min(possessions_for, possessions_against) <= 0:
        return None
    games = len(selected)
    return NBATeamRates(
        team_id=team_id,
        games=games,
        points=int(points_for),
        possessions=possessions_for,
        offensive_rating=100.0 * points_for / possessions_for,
        defensive_rating=100.0 * points_against / possessions_against,
        pace=(possessions_for + possessions_against) / (2.0 * games),
        as_of=_aware(as_of, "as_of"),
        source_providers=tuple(sorted(providers)),
    )
