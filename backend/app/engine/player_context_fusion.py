"""Lossless, non-additive aggregation of canonical player fixture evidence.

This module groups evidence by canonical player without converting it into
predictive features, summing duplicate provider values, or inferring availability.
"""
from __future__ import annotations

from collections.abc import Mapping

_ALLOWED_TYPES = frozenset({"injury", "lineup", "player_stats"})
_ALLOWED_STATUSES = frozenset({"available", "provisional", "conflict", "unknown"})


def aggregate_player_fixture_evidence(projection: Mapping) -> dict:
    """Group canonical observations once per player and retain source evidence.

    The input must be the output of project_canonical_player_observations.
    Multiple provider records are retained as evidence; minutes are never
    summed, and injury/lineup facts are never converted into a player rating.
    """
    if not isinstance(projection, Mapping):
        raise ValueError("projection must be an object")
    if projection.get("contract") != "canonical_player_fixture_context.v1":
        raise ValueError("unsupported player fixture projection contract")
    status = projection.get("status")
    if status not in _ALLOWED_STATUSES:
        raise ValueError("unsupported projection status")
    match_id = projection.get("match_id")
    if not isinstance(match_id, int) or isinstance(match_id, bool) or match_id <= 0:
        raise ValueError("projection match_id must be a positive integer")
    observations = projection.get("observations")
    if not isinstance(observations, list):
        raise ValueError("projection observations must be a list")

    players = {}
    conflicts = []
    duplicate_reviews = []
    for observation in observations:
        if not isinstance(observation, Mapping):
            raise ValueError("projected observation must be an object")
        player_id = observation.get("canonical_player_id")
        if not isinstance(player_id, int) or isinstance(player_id, bool) or player_id <= 0:
            raise ValueError("canonical_player_id must be a positive integer")
        observation_type = observation.get("observation_type")
        if observation_type not in _ALLOWED_TYPES:
            raise ValueError("unsupported observation_type")
        observation_status = observation.get("status")
        if observation_status == "conflict":
            conflicts.append(dict(observation))
            continue
        if observation_status == "duplicate_cross_provider":
            duplicate_reviews.append(dict(observation))
            continue
        if observation_status is not None:
            raise ValueError("unsupported observation-level status")
        team_id = observation.get("canonical_team_id")
        if not isinstance(team_id, int) or isinstance(team_id, bool) or team_id <= 0:
            raise ValueError("canonical_team_id must be a positive integer")
        side = observation.get("team_side")
        if side not in {"home", "away"}:
            raise ValueError("team_side must be home or away")
        player = players.setdefault(player_id, {
            "canonical_player_id": player_id,
            "canonical_team_id": team_id,
            "team_side": side,
            "evidence": {"injury": [], "lineup": [], "player_stats": []},
        })
        if player["canonical_team_id"] != team_id or player["team_side"] != side:
            conflicts.append({
                "canonical_player_id": player_id,
                "reason": "player_has_multiple_fixture_team_assignments",
                "evidence": [dict(observation)],
            })
            continue
        player["evidence"][observation_type].append(dict(observation))

    ordered_players = [players[key] for key in sorted(players)]
    for player in ordered_players:
        for evidence in player["evidence"].values():
            evidence.sort(key=lambda row: (row.get("provider", ""), row.get("observed_at", "")))

    if conflicts:
        result_status = "conflict"
    elif status == "unknown" and not ordered_players and not duplicate_reviews:
        result_status = "unknown"
    elif status == "provisional" or duplicate_reviews:
        result_status = "provisional"
    else:
        result_status = "available"

    return {
        "contract": "player_fixture_evidence.v1",
        "sport": projection.get("sport"),
        "match_id": match_id,
        "kickoff_at": projection.get("kickoff_at"),
        "feature_cutoff": projection.get("feature_cutoff"),
        "status": result_status,
        "players": ordered_players,
        "conflicts": conflicts,
        "duplicate_reviews": duplicate_reviews,
        "policy": {
            "one_player_record_per_canonical_id": True,
            "minutes_are_never_summed": True,
            "provider_evidence_is_preserved": True,
            "missing_means_healthy": False,
            "predictive_features_created": False,
        },
    }



def attach_player_minutes_history(player_context: Mapping, minutes_history: Mapping) -> dict:
    """Attach historical workload evidence to players already in the target roster.

    The join is by exact canonical_player_id and match_id. History for players
    not present in the current player context is not used to invent roster
    membership. Values are copied as evidence; no minutes are added together.
    """
    if not isinstance(player_context, Mapping) or player_context.get("contract") != "player_fixture_evidence.v1":
        raise ValueError("unsupported player context contract")
    if not isinstance(minutes_history, Mapping) or minutes_history.get("contract") != "player_minutes_history.v1":
        raise ValueError("unsupported player minutes history contract")
    if player_context.get("match_id") != minutes_history.get("match_id"):
        raise ValueError("player context and minutes history match IDs must agree")
    players = player_context.get("players")
    history_players = minutes_history.get("players")
    if not isinstance(players, list) or not isinstance(history_players, list):
        raise ValueError("player context and minutes history players must be lists")

    history_by_player = {}
    for row in history_players:
        if not isinstance(row, Mapping):
            raise ValueError("minutes history player must be an object")
        player_id = row.get("canonical_player_id")
        if not isinstance(player_id, int) or isinstance(player_id, bool) or player_id <= 0:
            raise ValueError("minutes history canonical_player_id must be a positive integer")
        if player_id in history_by_player:
            raise ValueError("minutes history must contain one row per canonical player")
        history_by_player[player_id] = row

    attached = []
    for player in players:
        if not isinstance(player, Mapping):
            raise ValueError("player context entry must be an object")
        player_id = player.get("canonical_player_id")
        if not isinstance(player_id, int) or isinstance(player_id, bool) or player_id <= 0:
            raise ValueError("player context canonical_player_id must be a positive integer")
        copied = dict(player)
        history = history_by_player.get(player_id)
        copied["historical_minutes"] = dict(history) if history is not None else None
        attached.append(copied)

    attached_history = [
        player["historical_minutes"]
        for player in attached
        if player["historical_minutes"] is not None
    ]
    statuses = {row.get("status") for row in attached_history}
    if "conflict" in statuses:
        history_status = "conflict"
    elif "provisional" in statuses:
        history_status = "provisional"
    elif not attached_history:
        history_status = "unknown"
    else:
        history_status = "available"

    return {
        **dict(player_context),
        "players": attached,
        "minutes_history_status": history_status,
        "minutes_history_attached_count": sum(player["historical_minutes"] is not None for player in attached),
        "minutes_history_policy": "exact_canonical_player_id_join_only",
    }
