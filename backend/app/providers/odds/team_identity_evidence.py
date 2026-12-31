"""Offline evidence auditor for provider-team to canonical-Team crosswalks.

This module evaluates supplied, independently reviewed game-level evidence.
It does not discover mappings from names and performs no I/O or persistence.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class TeamGameIdentityEvidence:
    provider: str
    sport: str
    provider_team_id: str
    provider_game_id: str
    canonical_team_id: int
    canonical_sport: str
    venue_role: str  # home | away
    evidence_ref: str


@dataclass(frozen=True)
class TeamEvidenceAudit:
    status: str  # verified | insufficient | rejected | ambiguous
    provider: str | None
    sport: str | None
    provider_team_id: str | None
    canonical_team_id: int | None
    distinct_games: int
    reason: str


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _positive_id(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def audit_team_identity_evidence(
    rows: Iterable[TeamGameIdentityEvidence],
    *,
    minimum_distinct_games: int = 2,
) -> TeamEvidenceAudit:
    """Verify one provider-team mapping across multiple distinct games.

    Every row must describe the same namespaced provider team and canonical
    target. A team may appear as home or away in different games; repeated
    appearances in the same provider game are rejected. Conflicting canonical
    targets or sport evidence are ambiguous and never resolved by majority vote.
    """
    if not isinstance(minimum_distinct_games, int) or isinstance(minimum_distinct_games, bool) or minimum_distinct_games < 2:
        return TeamEvidenceAudit("rejected", None, None, None, None, 0, "minimum_distinct_games_must_be_at_least_two")
    try:
        evidence = tuple(rows)
    except TypeError:
        return TeamEvidenceAudit("rejected", None, None, None, None, 0, "evidence_not_iterable")
    if not evidence:
        return TeamEvidenceAudit("insufficient", None, None, None, None, 0, "no_game_level_evidence")
    if any(not isinstance(row, TeamGameIdentityEvidence) for row in evidence):
        return TeamEvidenceAudit("rejected", None, None, None, None, 0, "invalid_evidence_record")

    first = evidence[0]
    namespace = (first.provider, first.sport, first.provider_team_id)
    if not all(_text(value) for value in namespace):
        return TeamEvidenceAudit("rejected", None, None, None, None, 0, "missing_provider_team_namespace")

    game_ids: set[str] = set()
    canonical_ids: set[int] = set()
    canonical_sports: set[str] = set()
    seen_game: set[tuple[str, str]] = set()
    for row in evidence:
        if (
            not all(_text(value) for value in (
                row.provider, row.sport, row.provider_team_id,
                row.provider_game_id, row.canonical_sport, row.evidence_ref,
            ))
            or not _positive_id(row.canonical_team_id)
            or row.venue_role not in ("home", "away")
        ):
            return TeamEvidenceAudit("rejected", *namespace, None, len(game_ids), "invalid_game_level_evidence")
        if (row.provider, row.sport, row.provider_team_id) != namespace:
            return TeamEvidenceAudit("rejected", *namespace, None, len(game_ids), "mixed_provider_team_namespaces")
        game_key = (row.provider, row.provider_game_id)
        if game_key in seen_game:
            return TeamEvidenceAudit("rejected", *namespace, None, len(game_ids), "duplicate_team_appearance_in_provider_game")
        seen_game.add(game_key)
        game_ids.add(row.provider_game_id)
        canonical_ids.add(row.canonical_team_id)
        canonical_sports.add(row.canonical_sport)

    if len(canonical_ids) > 1:
        return TeamEvidenceAudit("ambiguous", *namespace, None, len(game_ids), "conflicting_canonical_team_targets")
    if canonical_sports != {first.sport}:
        return TeamEvidenceAudit("ambiguous", *namespace, None, len(game_ids), "canonical_sport_conflict")
    target = next(iter(canonical_ids))
    if len(game_ids) < minimum_distinct_games:
        return TeamEvidenceAudit("insufficient", *namespace, target, len(game_ids), "not_enough_distinct_games")
    return TeamEvidenceAudit("verified", *namespace, target, len(game_ids), "consistent_mapping_across_distinct_games")
