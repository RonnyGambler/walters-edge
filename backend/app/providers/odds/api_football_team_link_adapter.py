"""API-Football Soccer adapter for the provider-team quarantine policy.

This adapter translates the legacy integer Team.api_id representation into
the explicitly namespaced string identity consumed by F3a.7. It is pure:
there is no database/provider I/O, assignment, persistence, or telemetry.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.providers.odds.team_link_policy import (
    TeamLinkPolicyDecision,
    classify_provider_team_link,
)

API_FOOTBALL_PROVIDER = "api_football"
SOCCER_CANONICAL_SPORT = "SOC"


@dataclass(frozen=True)
class ApiFootballSoccerTeamLinkDecision:
    provider: str
    sport: str
    incoming_api_id: int | None
    existing_api_id: int | None
    policy: TeamLinkPolicyDecision


def _positive_id(value: object, *, optional: bool = False) -> bool:
    if optional and value is None:
        return True
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def adapt_api_football_soccer_team_link(
    *,
    provider: str,
    canonical_sport: str,
    incoming_api_id: int,
    canonical_team_id: int | None,
    existing_api_id: int | None = None,
    provenance_status: str = "unknown",
    evidence_verified: bool = False,
) -> ApiFootballSoccerTeamLinkDecision:
    """Adapt a legacy Soccer API-Football ID into the F3a.7 policy.

    Only the exact (api_football, SOC) namespace is accepted. Integer IDs are
    validated before conversion so bools, zero, negatives and non-integers
    cannot become external identity strings. A verified decision remains
    non-mutating; callers need a separately reviewed persistence operation.
    """
    invalid_namespace = (
        provider != API_FOOTBALL_PROVIDER
        or canonical_sport != SOCCER_CANONICAL_SPORT
    )
    invalid_ids = (
        not _positive_id(incoming_api_id)
        or not _positive_id(canonical_team_id, optional=True)
        or not _positive_id(existing_api_id, optional=True)
    )
    if invalid_namespace or invalid_ids:
        reason = "unsupported_provider_or_sport_namespace" if invalid_namespace else "invalid_legacy_api_football_id"
        return ApiFootballSoccerTeamLinkDecision(
            provider=provider if isinstance(provider, str) else "",
            sport=canonical_sport if isinstance(canonical_sport, str) else "",
            incoming_api_id=incoming_api_id if _positive_id(incoming_api_id) else None,
            existing_api_id=existing_api_id if _positive_id(existing_api_id) else None,
            policy=TeamLinkPolicyDecision(
                status="rejected",
                usable_for_resolution=False,
                auto_assign=False,
                canonical_team_id=None,
                reason=reason,
            ),
        )

    policy = classify_provider_team_link(
        provider=API_FOOTBALL_PROVIDER,
        sport=SOCCER_CANONICAL_SPORT,
        provider_team_id=str(incoming_api_id),
        canonical_team_id=canonical_team_id,
        existing_provider_team_id=(
            str(existing_api_id) if existing_api_id is not None else None
        ),
        provenance_status=provenance_status,
        evidence_verified=evidence_verified,
    )
    return ApiFootballSoccerTeamLinkDecision(
        provider=API_FOOTBALL_PROVIDER,
        sport=SOCCER_CANONICAL_SPORT,
        incoming_api_id=incoming_api_id,
        existing_api_id=existing_api_id,
        policy=policy,
    )
