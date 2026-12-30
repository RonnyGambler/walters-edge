"""Offline normalization for API-Football player and lineup payloads.

This module deliberately performs no HTTP calls and writes no database rows.
It preserves source statistics and refuses ambiguous player/team identities.
"""
from __future__ import annotations

import copy
import math
from collections.abc import Mapping


def _positive_id(value, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"{label} must be a positive integer")
    return value


def _expected_teams(expected_team_ids) -> set[int] | None:
    if expected_team_ids is None:
        return None
    values = list(expected_team_ids)
    if len(values) != 2:
        raise ValueError("expected_team_ids must contain exactly two team IDs")
    result = {_positive_id(value, "team ID") for value in values}
    if len(result) != 2:
        raise ValueError("expected_team_ids must contain two distinct team IDs")
    return result


def _optional_text(value, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string or null")
    value = value.strip()
    return value or None


def _optional_minutes(value) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("player minutes must be a non-negative integer or null")
    if isinstance(value, int):
        result = value
    elif isinstance(value, str) and value.isascii() and value.isdecimal():
        result = int(value)
    else:
        raise ValueError("player minutes must be a non-negative integer or null")
    if result < 0:
        raise ValueError("player minutes must be a non-negative integer or null")
    return result


def _optional_rating(value) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("player rating must be a finite number in [0, 10] or null")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("player rating must be a finite number in [0, 10] or null") from exc
    if not math.isfinite(result) or not 0 <= result <= 10:
        raise ValueError("player rating must be a finite number in [0, 10] or null")
    return result


def _payload_list(payload, label: str) -> list:
    if not isinstance(payload, list):
        raise ValueError(f"{label} response must be a list")
    return payload


def _team_id(row, label: str) -> int:
    if not isinstance(row, Mapping) or not isinstance(row.get("team"), Mapping):
        raise ValueError(f"{label} row is missing team identity")
    return _positive_id(row["team"].get("id"), f"{label} team ID")


def normalize_fixture_players(
    fixture_id: int,
    response: list,
    expected_team_ids=None,
) -> dict:
    """Normalize /fixtures/players response without inventing missing values.

    coverage_status is both_teams_present only when both expected fixture teams
    are present and every returned player has at least one statistics block.
    Without expected team IDs, coverage remains unverified.
    """
    fixture_id = _positive_id(fixture_id, "fixture ID")
    expected = _expected_teams(expected_team_ids)
    teams = _payload_list(response, "fixture players")
    seen_teams: set[int] = set()
    seen_players: set[int] = set()
    records = []
    complete = True

    for team_row in teams:
        team_id = _team_id(team_row, "fixture players")
        if team_id in seen_teams:
            raise ValueError(f"duplicate team ID in fixture players: {team_id}")
        if expected is not None and team_id not in expected:
            raise ValueError(f"unexpected team ID in fixture players: {team_id}")
        seen_teams.add(team_id)
        players = team_row.get("players")
        if not isinstance(players, list):
            raise ValueError("fixture players team row must contain a players list")
        if not players:
            complete = False

        for player_row in players:
            if not isinstance(player_row, Mapping) or not isinstance(player_row.get("player"), Mapping):
                raise ValueError("fixture player row is missing player identity")
            player = player_row["player"]
            player_id = _positive_id(player.get("id"), "player ID")
            if player_id in seen_players:
                raise ValueError(f"duplicate player ID in fixture players: {player_id}")
            seen_players.add(player_id)
            statistics = player_row.get("statistics")
            if not isinstance(statistics, list) or any(not isinstance(item, Mapping) for item in statistics):
                raise ValueError("fixture player statistics must be a list of objects")
            if not statistics:
                complete = False
            elif len(statistics) != 1:
                raise ValueError("fixture player must contain exactly one statistics block")

            games = statistics[0].get("games") if statistics else None
            if games is not None and not isinstance(games, Mapping):
                raise ValueError("fixture player games statistics must be an object or null")
            if games is None:
                complete = False
            games = games or {}
            substitute = games.get("substitute")
            if substitute is not None and not isinstance(substitute, bool):
                raise ValueError("player substitute flag must be boolean or null")
            records.append({
                "fixture_id": fixture_id,
                "team_id": team_id,
                "player_id": player_id,
                "player_name": _optional_text(player.get("name"), "player name"),
                "minutes": _optional_minutes(games.get("minutes")),
                "position": _optional_text(games.get("position"), "player position"),
                "rating": _optional_rating(games.get("rating")),
                "substitute": substitute,
                "statistics": [copy.deepcopy(dict(item)) for item in statistics],
            })

    missing = sorted(expected - seen_teams) if expected is not None else []
    status = "unverified" if expected is None else ("both_teams_present" if not missing and complete else "partial")
    return {
        "fixture_id": fixture_id,
        "team_ids": sorted(seen_teams),
        "missing_team_ids": missing,
        "coverage_status": status,
        "players": records,
    }


def normalize_fixture_lineups(
    fixture_id: int,
    response: list,
    expected_team_ids=None,
) -> dict:
    """Normalize /fixtures/lineups and distinguish complete XI from partial data."""
    fixture_id = _positive_id(fixture_id, "fixture ID")
    expected = _expected_teams(expected_team_ids)
    teams = _payload_list(response, "fixture lineups")
    seen_teams: set[int] = set()
    seen_player_ids: set[int] = set()
    normalized_teams = []
    complete = True

    for team_row in teams:
        team_id = _team_id(team_row, "fixture lineups")
        if team_id in seen_teams:
            raise ValueError(f"duplicate team ID in fixture lineups: {team_id}")
        if expected is not None and team_id not in expected:
            raise ValueError(f"unexpected team ID in fixture lineups: {team_id}")
        seen_teams.add(team_id)

        starters = team_row.get("startXI")
        substitutes = team_row.get("substitutes")
        if not isinstance(starters, list) or not isinstance(substitutes, list):
            raise ValueError("lineup must contain startXI and substitutes lists")
        if len(starters) != 11:
            complete = False

        members = []
        for role, entries in (("starter", starters), ("substitute", substitutes)):
            for entry in entries:
                if not isinstance(entry, Mapping) or not isinstance(entry.get("player"), Mapping):
                    raise ValueError("lineup member is missing player identity")
                player = entry["player"]
                player_id = _positive_id(player.get("id"), "lineup player ID")
                if player_id in seen_player_ids:
                    raise ValueError(f"duplicate player ID in lineup: {player_id}")
                seen_player_ids.add(player_id)
                number = player.get("number")
                if number is not None and (
                    not isinstance(number, int) or isinstance(number, bool) or number < 0
                ):
                    raise ValueError("lineup shirt number must be a non-negative integer or null")
                members.append({
                    "player_id": player_id,
                    "player_name": _optional_text(player.get("name"), "lineup player name"),
                    "number": number,
                    "position": _optional_text(player.get("pos"), "lineup player position"),
                    "grid": _optional_text(player.get("grid"), "lineup player grid"),
                    "role": role,
                })

        coach = team_row.get("coach")
        if coach is not None and not isinstance(coach, Mapping):
            raise ValueError("lineup coach must be an object or null")
        coach_id = coach.get("id") if coach else None
        if coach_id is not None:
            coach_id = _positive_id(coach_id, "coach ID")
        normalized_teams.append({
            "team_id": team_id,
            "formation": _optional_text(team_row.get("formation"), "lineup formation"),
            "coach_id": coach_id,
            "coach_name": _optional_text(coach.get("name"), "coach name") if coach else None,
            "members": members,
        })

    missing = sorted(expected - seen_teams) if expected is not None else []
    status = "unverified" if expected is None else ("confirmed" if not missing and complete else "partial")
    return {
        "fixture_id": fixture_id,
        "team_ids": sorted(seen_teams),
        "missing_team_ids": missing,
        "coverage_status": status,
        "teams": normalized_teams,
    }
