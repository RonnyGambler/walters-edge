"""Pure shadow observer for API-Football Soccer team-link call sites.

The observer classifies a proposed link and builds a bounded event envelope.
It has no database/provider I/O, logging, metrics, persistence, or mutation.
Callers may inspect the result, but must not treat it as authorization to assign
Team.api_id or to consume an unverified provider identity.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.providers.odds.api_football_team_link_adapter import (
    API_FOOTBALL_PROVIDER,
    SOCCER_CANONICAL_SPORT,
    ApiFootballSoccerTeamLinkDecision,
    adapt_api_football_soccer_team_link,
)
from app.providers.odds.team_link_decision_events import (
    ProviderTeamLinkDecisionEvent,
    build_provider_team_link_decision_event,
)


__all__ = [
    "ApiFootballSoccerTeamLinkObservation",
    "observe_api_football_soccer_team_link",
]


@dataclass(frozen=True)
class ApiFootballSoccerTeamLinkObservation:
    """Read-only result of observing one proposed team-link operation."""

    decision: ApiFootballSoccerTeamLinkDecision
    event: ProviderTeamLinkDecisionEvent | None


def observe_api_football_soccer_team_link(
    *,
    canonical_team_id: int | None,
    incoming_api_id: int,
    existing_api_id: int | None,
    source_boundary: str,
    observed_at: datetime,
) -> ApiFootballSoccerTeamLinkObservation:
    """Classify one call-site input without changing the caller's state.

    Evidence is deliberately not accepted here: this shadow observer cannot
    certify mappings. A missing canonical ID is represented as None (never a
    synthetic Team ID), which is required when historical backfill is about to
    create a Team row. Such observations remain candidate_only/legacy_unknown
    or conflict and cannot authorize assignment.
    """
    decision = adapt_api_football_soccer_team_link(
        provider=API_FOOTBALL_PROVIDER,
        canonical_sport=SOCCER_CANONICAL_SPORT,
        incoming_api_id=incoming_api_id,
        canonical_team_id=canonical_team_id,
        existing_api_id=existing_api_id,
        provenance_status="unknown",
        evidence_verified=False,
    )
    event = build_provider_team_link_decision_event(
        decision=decision,
        source_boundary=source_boundary,
        observed_at=observed_at,
    )
    return ApiFootballSoccerTeamLinkObservation(decision=decision, event=event)
