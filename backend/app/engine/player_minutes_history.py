"""As-of projection of historical player minutes for a target fixture.

Only finalized prior fixtures observed before the feature cutoff are eligible.
The output is descriptive evidence, not a predictive coefficient or player rating.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping


def _aware(value, label: str) -> dt.datetime:
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{label} must be an ISO datetime") from exc
    if not isinstance(value, dt.datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")
    return value.astimezone(dt.timezone.utc)


def _positive(value, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"{label} must be a positive integer")
    return value


def project_player_minutes_history(
    target_fixture: Mapping,
    historical_rows: list,
    *,
    feature_cutoff: dt.datetime,
    max_appearances: int = 5,
) -> dict:
    """Project recent minutes using strictly prior, finalized, pre-cutoff rows.

    Each row must contain canonical_player_id, canonical_fixture_id, played_at,
    observed_at, match_status, minutes_played, and identity_status. Rows for
    the target fixture, future fixtures, non-final matches, or observations
    at/after the cutoff are excluded. Cross-provider duplicates are retained
    as evidence and never summed.
    """
    if not isinstance(target_fixture, Mapping):
        raise ValueError("target_fixture must be an object")
    match_id = _positive(target_fixture.get("match_id"), "target match_id")
    kickoff = _aware(target_fixture.get("kickoff_at"), "target kickoff_at")
    home_id = _positive(target_fixture.get("home_team_id"), "target home_team_id")
    away_id = _positive(target_fixture.get("away_team_id"), "target away_team_id")
    if home_id == away_id:
        raise ValueError("target fixture teams must be distinct")
    cutoff = _aware(feature_cutoff, "feature_cutoff")
    if cutoff >= kickoff:
        raise ValueError("feature_cutoff must be strictly before target kickoff")
    if not isinstance(max_appearances, int) or isinstance(max_appearances, bool) or not 1 <= max_appearances <= 20:
        raise ValueError("max_appearances must be an integer in [1, 20]")
    if not isinstance(historical_rows, list):
        raise ValueError("historical_rows must be a list")

    grouped = {}
    rejected = []
    for row in historical_rows:
        if not isinstance(row, Mapping):
            raise ValueError("historical player row must be an object")
        player_id = _positive(row.get("canonical_player_id"), "canonical_player_id")
        fixture_id = _positive(row.get("canonical_fixture_id"), "canonical_fixture_id")
        played_at = _aware(row.get("played_at"), "played_at")
        observed_at = _aware(row.get("observed_at"), "observed_at")
        if row.get("identity_status") != "verified":
            rejected.append("identity_unverified")
            continue
        if fixture_id == match_id:
            rejected.append("target_fixture_excluded")
            continue
        if played_at >= kickoff:
            rejected.append("fixture_not_before_target_kickoff")
            continue
        if observed_at >= cutoff:
            rejected.append("observed_at_or_after_cutoff")
            continue
        if row.get("match_status") != "final":
            rejected.append("historical_match_not_final")
            continue
        if observed_at < played_at:
            raise ValueError("finalized player statistics cannot be observed before the historical fixture")
        minutes = row.get("minutes_played")
        if minutes is not None and (
            not isinstance(minutes, int) or isinstance(minutes, bool) or minutes < 0
        ):
            raise ValueError("minutes_played must be a non-negative integer or null")
        provider = row.get("provider")
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError("historical row provider is required")
        record = {
            "canonical_player_id": player_id,
            "canonical_fixture_id": fixture_id,
            "played_at": played_at.isoformat(),
            "observed_at": observed_at.isoformat(),
            "minutes_played": minutes,
            "provider": provider.strip(),
            "source_record_id": row.get("source_record_id"),
        }
        grouped.setdefault((player_id, fixture_id), []).append(record)

    player_history = {}
    for (player_id, fixture_id), records in grouped.items():
        records.sort(key=lambda item: (item["observed_at"], item["provider"]))
        player = player_history.setdefault(player_id, [])
        minutes_values = {
            record["minutes_played"]
            for record in records
            if record["minutes_played"] is not None
        }
        played_at_values = {record["played_at"] for record in records}
        providers = {record["provider"] for record in records}
        if len(minutes_values) > 1 or len(played_at_values) > 1:
            player.append({
                "canonical_fixture_id": fixture_id,
                "status": "conflict",
                "evidence": records,
            })
        elif len(providers) > 1:
            player.append({
                "canonical_fixture_id": fixture_id,
                "status": "duplicate_cross_provider",
                "evidence": records,
            })
        else:
            player.append(records[-1])

    result_players = []
    for player_id in sorted(player_history):
        rows = sorted(
            player_history[player_id],
            key=lambda item: (
                item.get("played_at", item.get("evidence", [{}])[0].get("played_at", "")),
                item["canonical_fixture_id"],
            ),
            reverse=True,
        )[:max_appearances]
        conflicts = any(row.get("status") == "conflict" for row in rows)
        duplicates = any(row.get("status") == "duplicate_cross_provider" for row in rows)
        minute_values = [
            row.get("minutes_played")
            for row in rows
            if row.get("status") is None
        ]
        complete_minutes = len(minute_values) == len(rows) and all(value is not None for value in minute_values)
        result_players.append({
            "canonical_player_id": player_id,
            "appearances": rows,
            "appearances_count": len(rows),
            "minutes_known_count": sum(value is not None for value in minute_values),
            "minutes_total": sum(minute_values) if complete_minutes else None,
            "minutes_mean": (sum(minute_values) / len(minute_values)) if complete_minutes and minute_values else None,
            "minutes_coverage": "complete" if complete_minutes else "partial",
            "status": "conflict" if conflicts else ("provisional" if duplicates or len(rows) < max_appearances or not complete_minutes else "available"),
        })

    return {
        "contract": "player_minutes_history.v1",
        "match_id": match_id,
        "kickoff_at": kickoff.isoformat(),
        "feature_cutoff": cutoff.isoformat(),
        "max_appearances": max_appearances,
        "status": "unknown" if not result_players else (
            "conflict" if any(row["status"] == "conflict" for row in result_players)
            else ("provisional" if any(row["status"] == "provisional" for row in result_players) or rejected else "available")
        ),
        "players": result_players,
        "rejection_reasons": sorted(set(rejected)),
        "policy": {
            "only_finalized_prior_fixtures": True,
            "target_fixture_excluded": True,
            "observed_after_cutoff_excluded": True,
            "minutes_are_not_summed_across_providers": True,
            "predictive_coefficients_created": False,
        },
    }
