"""Fail-closed audit of API-Football IDs already attached to canonical teams.

This is an audit-only policy helper. It never assigns Team.api_id and performs
no database access, provider I/O, or persistence.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ApiFootballTeamLinkAudit:
    status: str  # candidate_only | already_equal_unproven | conflict | rejected
    reason: str


def _positive_id(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def audit_api_football_team_link(
    *,
    canonical_sport: object,
    existing_api_id: object,
    incoming_api_id: object,
) -> ApiFootballTeamLinkAudit:
    """Classify an existing/proposed link without treating names as evidence.

    An empty Team.api_id is only a candidate assignment: the caller must still
    supply independently reviewed multi-game identity evidence. An equal
    existing value is not proof of provenance because the legacy writer may
    have populated it through name-based matching. A different value is a
    hard conflict and must never be overwritten automatically.
    """
    if canonical_sport != "SOC":
        return ApiFootballTeamLinkAudit("rejected", "canonical_team_is_not_soccer")
    if not _positive_id(incoming_api_id):
        return ApiFootballTeamLinkAudit("rejected", "invalid_incoming_api_football_team_id")
    if existing_api_id is None:
        return ApiFootballTeamLinkAudit(
            "candidate_only", "missing_link_requires_independent_game_level_evidence"
        )
    if not _positive_id(existing_api_id):
        return ApiFootballTeamLinkAudit("rejected", "invalid_existing_team_api_id")
    if existing_api_id == incoming_api_id:
        return ApiFootballTeamLinkAudit(
            "already_equal_unproven", "matching_value_does_not_prove_mapping_provenance"
        )
    return ApiFootballTeamLinkAudit(
        "conflict", "existing_api_team_id_differs_from_incoming_provider_identity"
    )
