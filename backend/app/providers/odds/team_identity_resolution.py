"""Pure, fail-closed resolution of namespaced provider team IDs.

Provider IDs are never compared across providers and names are never used as
identity. Callers supply independently verified mapping evidence; this module
performs no database access, provider I/O, or writes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class ProviderTeamIdentity:
    provider: str
    sport: str
    provider_team_id: str


@dataclass(frozen=True)
class VerifiedProviderTeamMapping:
    provider: str
    sport: str
    provider_team_id: str
    canonical_team_id: int
    canonical_sport: str
    verification_method: str
    evidence_ref: str


@dataclass(frozen=True)
class TeamIdentityResolution:
    status: str  # resolved | rejected | ambiguous
    canonical_team_id: int | None
    method: str | None
    reason: str


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _positive_id(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def resolve_provider_team(
    identity: ProviderTeamIdentity,
    mappings: Iterable[VerifiedProviderTeamMapping],
) -> TeamIdentityResolution:
    """Resolve only an exact (provider, sport, provider_team_id) mapping.

    The complete mapping inventory is validated before lookup. Duplicate
    namespace keys are ambiguous even when they point to the same canonical
    team: duplicate records indicate an unresolved persistence/integrity issue.
    Provider names, aliases, cities and display labels are deliberately ignored.
    """
    if not isinstance(identity, ProviderTeamIdentity):
        return TeamIdentityResolution("rejected", None, None, "invalid_provider_team_identity")
    if not all(_text(value) for value in (
        identity.provider, identity.sport, identity.provider_team_id,
    )):
        return TeamIdentityResolution("rejected", None, None, "missing_namespaced_provider_team_identity")

    try:
        rows = tuple(mappings)
    except TypeError:
        return TeamIdentityResolution("rejected", None, None, "mappings_not_iterable")

    if any(not isinstance(row, VerifiedProviderTeamMapping) for row in rows):
        return TeamIdentityResolution("rejected", None, None, "invalid_mapping_record")

    seen: set[tuple[str, str, str]] = set()
    for row in rows:
        if not all(_text(value) for value in (
            row.provider, row.sport, row.provider_team_id,
            row.canonical_sport, row.verification_method, row.evidence_ref,
        )) or not _positive_id(row.canonical_team_id):
            return TeamIdentityResolution("rejected", None, None, "invalid_verified_mapping")
        key = (row.provider, row.sport, row.provider_team_id)
        if key in seen:
            return TeamIdentityResolution("ambiguous", None, None, "duplicate_provider_team_namespace_key")
        seen.add(key)

    matches = [
        row for row in rows
        if (row.provider, row.sport, row.provider_team_id)
        == (identity.provider, identity.sport, identity.provider_team_id)
    ]
    if not matches:
        return TeamIdentityResolution("rejected", None, None, "provider_team_mapping_not_verified")

    row = matches[0]
    if row.canonical_sport != identity.sport:
        return TeamIdentityResolution("rejected", None, None, "canonical_sport_conflict")
    return TeamIdentityResolution(
        "resolved", row.canonical_team_id, row.verification_method,
        "exact_namespaced_provider_team_mapping",
    )
