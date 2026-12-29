"""Canonical NBA provider adapter and bounded historical-window planner.

Provider-specific HTTP clients must map their payloads to this canonical shape.
This module performs no network access and never schedules a league-wide backfill.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Mapping

from .nba_data_contract import NBATeamGame, validate_team_game


UTC = dt.timezone.utc
NORMALIZER_VERSION = "nba-canonical-v1"


def _parse_timestamp(value: Any, field: str) -> dt.datetime:
    if isinstance(value, dt.datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{field} must be ISO-8601") from exc
    else:
        raise ValueError(f"{field} must be an ISO-8601 timestamp")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone offset")
    return parsed.astimezone(UTC)


def normalize_provider_game(payload: Mapping[str, Any], *, provider: str,
                            observed_at: dt.datetime | str) -> tuple[NBATeamGame, NBATeamGame]:
    """Normalize one provider game after an explicit field mapping by its client."""
    if not isinstance(payload, Mapping):
        raise ValueError("provider game must be a mapping")
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider is required")
    game_id = payload.get("game_id")
    status = payload.get("status")
    teams = payload.get("teams")
    if not isinstance(game_id, (str, int)) or isinstance(game_id, bool) or not str(game_id).strip():
        raise ValueError("stable provider game_id is required")
    if not isinstance(teams, (list, tuple)) or len(teams) != 2:
        raise ValueError("exactly two team box-score records are required")
    game_date = _parse_timestamp(payload.get("game_date"), "game_date")
    observed = _parse_timestamp(observed_at, "observed_at")
    rows = []
    for item in teams:
        if not isinstance(item, Mapping):
            raise ValueError("team box-score row must be a mapping")
        row = NBATeamGame(
            provider=provider.strip(),
            provider_game_id=str(game_id),
            provider_team_id=str(item.get("team_id") or ""),
            opponent_provider_team_id=str(item.get("opponent_team_id") or ""),
            game_date=game_date,
            observed_at=observed,
            status=str(status or ""),
            points=item.get("points"),
            field_goals_attempted=item.get("field_goals_attempted"),
            free_throws_attempted=item.get("free_throws_attempted"),
            offensive_rebounds=item.get("offensive_rebounds"),
            turnovers=item.get("turnovers"),
        )
        rows.append(validate_team_game(row))
    if (rows[0].provider_team_id != rows[1].opponent_provider_team_id
            or rows[1].provider_team_id != rows[0].opponent_provider_team_id):
        raise ValueError("provider team/opponent identities are not reciprocal")
    if rows[0].provider_team_id == rows[1].provider_team_id:
        raise ValueError("provider game contains duplicate team identities")
    return rows[0], rows[1]


@dataclass(frozen=True)
class NBAHistoryWindow:
    team_ids: tuple[str, ...]
    start_date: dt.date
    end_date: dt.date
    window_key: str


def plan_team_history_windows(
    team_ids: tuple[str, ...] | list[str],
    start_date: dt.date,
    end_date: dt.date,
    *,
    window_days: int = 14,
    max_windows: int = 2,
) -> list[NBAHistoryWindow]:
    """Plan a bounded, newest-first fetch for explicitly requested teams only.

    The caller persists each completed window in HistoricalSyncState. To continue
    backwards, call again with end_date = oldest_completed_start - one day.
    """
    if not isinstance(team_ids, (tuple, list)) or not team_ids:
        raise ValueError("at least one explicitly requested team_id is required")
    normalized = tuple(sorted({str(value).strip() for value in team_ids if str(value).strip()}))
    if not normalized or len(normalized) != len(team_ids):
        raise ValueError("team_ids must be non-empty stable identifiers")
    if not isinstance(start_date, dt.date) or isinstance(start_date, dt.datetime):
        raise ValueError("start_date must be a date")
    if not isinstance(end_date, dt.date) or isinstance(end_date, dt.datetime):
        raise ValueError("end_date must be a date")
    if end_date < start_date:
        raise ValueError("end_date cannot precede start_date")
    if isinstance(window_days, bool) or not isinstance(window_days, int) or not 1 <= window_days <= 31:
        raise ValueError("window_days must be between 1 and 31")
    if isinstance(max_windows, bool) or not isinstance(max_windows, int) or not 1 <= max_windows <= 10:
        raise ValueError("max_windows must be between 1 and 10")

    windows = []
    cursor = end_date
    for _ in range(max_windows):
        if cursor < start_date:
            break
        lower = max(start_date, cursor - dt.timedelta(days=window_days - 1))
        key = f"{lower.isoformat()}_{cursor.isoformat()}"
        windows.append(NBAHistoryWindow(normalized, lower, cursor, key))
        cursor = lower - dt.timedelta(days=1)
    return windows
