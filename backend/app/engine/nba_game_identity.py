"""Fail-closed NBA provider-game to canonical Match identity resolution.

Pure contract only: no persistence, fuzzy matching, provider I/O, or writes.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from .identity_crosswalk import IdentityRecord, resolve_identity


@dataclass(frozen=True)
class NBAGameIdentityResolution:
    status: str
    canonical_match_id: int | None = None
    # Canonical team IDs aligned with (provider_home_team_id, provider_away_team_id).
    canonical_team_ids: tuple[int, int] | None = None
    reason: str | None = None


def resolve_nba_game_identity(
    records: Iterable[IdentityRecord],
    *,
    provider: str,
    provider_game_id: str,
    provider_home_team_id: str,
    provider_away_team_id: str,
    as_of: datetime,
    canonical_match: Mapping[str, object] | None,
) -> NBAGameIdentityResolution:
    """Resolve one NBA game and verify its exact canonical participants.

    Provider game and team IDs are independently namespaced and time-scoped.
    Team orientation is not semantic for identity: reversed home/away is
    accepted only when the unordered canonical participant pair is identical.
    """
    for field, value in (
        ("provider", provider),
        ("provider_game_id", provider_game_id),
        ("provider_home_team_id", provider_home_team_id),
        ("provider_away_team_id", provider_away_team_id),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be a non-empty string")
    if provider_home_team_id == provider_away_team_id:
        raise ValueError("provider game participants must differ")
    if not isinstance(as_of, datetime) or as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")

    # The resolver performs three independent lookups. Materialize once so
    # one-shot iterables (for example generators) remain available to each.
    records = tuple(records)

    game = resolve_identity(
        records, sport="NBA", entity_type="game", provider=provider,
        external_id=provider_game_id, as_of=as_of,
    )
    if game.status != "verified":
        status = "unresolved" if game.status == "unknown" else game.status
        return NBAGameIdentityResolution(status, reason="game_identity_not_verified")

    if not isinstance(canonical_match, Mapping):
        return NBAGameIdentityResolution("unresolved", reason="canonical_match_missing")
    match_id = canonical_match.get("id")
    sport = canonical_match.get("sport")
    home_id = canonical_match.get("home_team_id")
    away_id = canonical_match.get("away_team_id")
    if (
        isinstance(match_id, bool) or not isinstance(match_id, int) or match_id <= 0
        or not isinstance(sport, str) or sport.strip().upper() != "NBA"
        or isinstance(home_id, bool) or not isinstance(home_id, int) or home_id <= 0
        or isinstance(away_id, bool) or not isinstance(away_id, int) or away_id <= 0
        or home_id == away_id
    ):
        return NBAGameIdentityResolution("conflict", reason="invalid_or_wrong_sport_canonical_match")
    if match_id != game.internal_id:
        return NBAGameIdentityResolution("conflict", reason="game_mapping_target_mismatch")

    resolved_teams = []
    for external_id in (provider_home_team_id, provider_away_team_id):
        team = resolve_identity(
            records, sport="NBA", entity_type="team", provider=provider,
            external_id=external_id, as_of=as_of,
        )
        if team.status != "verified":
            status = "unresolved" if team.status == "unknown" else team.status
            return NBAGameIdentityResolution(status, reason="team_identity_not_verified")
        resolved_teams.append(team.internal_id)

    if set(resolved_teams) != {home_id, away_id}:
        return NBAGameIdentityResolution("conflict", reason="canonical_participants_mismatch")
    return NBAGameIdentityResolution(
        "verified", canonical_match_id=match_id,
        canonical_team_ids=(resolved_teams[0], resolved_teams[1]),
    )
