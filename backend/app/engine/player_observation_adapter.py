"""Convert normalized provider player/lineup payloads into canonicalizer inputs.

Pure/offline adapter. The caller supplies capture time, provider scope and the
provider fixture ID; no clock, HTTP, database or identity inference is used.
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


def _provider_id(value, label: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(f"{label} must be a string or integer")
    result = str(value).strip()
    if not result or len(result) > 80:
        raise ValueError(f"{label} must be non-empty and at most 80 characters")
    return result


def _scope(provider: str, sport: str, provider_fixture_id) -> tuple[str, str, str]:
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider is required")
    if not isinstance(sport, str) or not sport.strip():
        raise ValueError("sport is required")
    if isinstance(provider_fixture_id, bool) or not isinstance(provider_fixture_id, (str, int)):
        raise ValueError("provider_fixture_id must be a string or integer")
    fixture_id = str(provider_fixture_id).strip()
    if not fixture_id:
        raise ValueError("provider_fixture_id is required")
    return provider.strip(), sport.strip().upper(), fixture_id


def build_player_observations_from_normalized_fixture(
    normalized: Mapping,
    *,
    data_type: str,
    provider: str,
    sport: str,
    provider_fixture_id,
    observed_at: dt.datetime,
    provider_published_at: dt.datetime | None = None,
) -> list:
    """Build typed player observation rows from player_data.py normalizers.

    data_type is "players" or "lineups". Normalizer coverage "partial" remains
    partial; only "both_teams_present" player stats and "confirmed" lineups
    are mapped to complete query coverage. No player/team canonical IDs are
    created here; the downstream bitemporal canonicalizer must resolve them.
    """
    if not isinstance(normalized, Mapping):
        raise ValueError("normalized fixture must be an object")
    provider, sport, fixture_id = _scope(provider, sport, provider_fixture_id)
    observed = _aware(observed_at, "observed_at")
    published = _aware(provider_published_at, "provider_published_at") if provider_published_at is not None else None
    normalized_fixture_id = _positive(normalized.get("fixture_id"), "normalized fixture_id")
    if str(normalized_fixture_id) != fixture_id:
        raise ValueError("normalized fixture ID does not match provider_fixture_id")

    if data_type == "players":
        rows = normalized.get("players")
        if not isinstance(rows, list):
            raise ValueError("normalized players must be a list")
        coverage = normalized.get("coverage_status")
        if coverage not in {"both_teams_present", "partial"}:
            raise ValueError("normalized player coverage must be both_teams_present or partial")
        coverage_status = "complete" if coverage == "both_teams_present" else "partial"
        result = []
        for row in rows:
            if not isinstance(row, Mapping):
                raise ValueError("normalized player row must be an object")
            result.append({
                "provider": provider,
                "sport": sport,
                "provider_fixture_id": fixture_id,
                "provider_player_id": _positive(row.get("player_id"), "provider player ID"),
                "provider_team_id": _positive(row.get("team_id"), "provider team ID"),
                "observed_at": observed.isoformat(),
                "provider_published_at": published.isoformat() if published else None,
                "observation_type": "player_stats",
                "coverage_status": coverage_status,
                "minutes_played": row.get("minutes"),
                "source_record_id": None,
            })
        return result

    if data_type == "lineups":
        teams = normalized.get("teams")
        if not isinstance(teams, list):
            raise ValueError("normalized lineup teams must be a list")
        coverage = normalized.get("coverage_status")
        if coverage not in {"confirmed", "partial"}:
            raise ValueError("normalized lineup coverage must be confirmed or partial")
        coverage_status = "complete" if coverage == "confirmed" else "partial"
        result = []
        for team in teams:
            if not isinstance(team, Mapping) or not isinstance(team.get("members"), list):
                raise ValueError("normalized lineup team must contain members")
            team_id = _positive(team.get("team_id"), "provider team ID")
            for member in team["members"]:
                if not isinstance(member, Mapping):
                    raise ValueError("normalized lineup member must be an object")
                role = member.get("role")
                if role not in {"starter", "substitute"}:
                    raise ValueError("normalized lineup role must be starter or substitute")
                result.append({
                    "provider": provider,
                    "sport": sport,
                    "provider_fixture_id": fixture_id,
                    "provider_player_id": _positive(member.get("player_id"), "provider player ID"),
                    "provider_team_id": team_id,
                    "observed_at": observed.isoformat(),
                    "provider_published_at": published.isoformat() if published else None,
                    "observation_type": "lineup",
                    "coverage_status": coverage_status,
                    "is_starter": role == "starter",
                    "minutes_played": None,
                    "source_record_id": None,
                })
        return result

    raise ValueError("data_type must be players or lineups")



def build_injury_observations_from_envelope(envelope: Mapping) -> list:
    """Convert an immutable injury envelope into canonicalizer input rows.

    Reports without fixture-level identity cannot be projected to a match and
    are rejected rather than attached to a fixture by guesswork. Non-data
    coverage envelopes yield an empty list and never imply player availability.
    """
    if not isinstance(envelope, Mapping):
        raise ValueError("injury envelope must be an object")
    provider = envelope.get("provider")
    sport = envelope.get("sport")
    fetch_id = envelope.get("fetch_id")
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("injury envelope provider is required")
    if not isinstance(sport, str) or not sport.strip():
        raise ValueError("injury envelope sport is required")
    if not isinstance(fetch_id, str) or not fetch_id.strip():
        raise ValueError("injury envelope fetch_id is required")
    observed = _aware(envelope.get("observed_at"), "observed_at")
    coverage = envelope.get("coverage_status")
    if coverage not in {"complete", "partial", "empty_unknown", "not_covered", "provider_error"}:
        raise ValueError("unsupported injury envelope coverage")
    source_rows = envelope.get("observations")
    if not isinstance(source_rows, list):
        raise ValueError("injury envelope observations must be a list")
    if coverage not in {"complete", "partial"}:
        if source_rows:
            raise ValueError("non-data injury coverage cannot contain observations")
        return []

    result = []
    for row in source_rows:
        if not isinstance(row, Mapping):
            raise ValueError("injury envelope observation must be an object")
        fixture_id = row.get("provider_fixture_id")
        if fixture_id is None:
            raise ValueError("injury observation without fixture ID cannot be projected to a fixture")
        fixture_id = _provider_id(fixture_id, "provider_fixture_id")
        player_id = _provider_id(row.get("provider_player_id"), "provider_player_id")
        team_id = _provider_id(row.get("provider_team_id"), "provider_team_id")
        status = row.get("status_normalized")
        if status not in {"out", "questionable", "doubtful", "probable", "unknown"}:
            raise ValueError("injury observation has unsupported normalized status")
        result.append({
            "provider": provider.strip(),
            "sport": sport.strip().upper(),
            "provider_fixture_id": fixture_id,
            "provider_player_id": player_id,
            "provider_team_id": team_id,
            "observed_at": observed.isoformat(),
            "provider_published_at": None,
            "observation_type": "injury",
            "coverage_status": coverage,
            "status_normalized": status,
            "source_record_id": (
                f"{fetch_id}:{player_id}:{team_id}:{fixture_id}"
            ),
        })
    return result
