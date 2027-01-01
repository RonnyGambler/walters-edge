"""Offline collision/provenance audit for provider-team link inventories.

The audit is read-only and deliberately does not infer identity from names or
compare numeric IDs across provider namespaces. It performs no I/O or writes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class ProviderTeamLinkRecord:
    provider: str
    sport: str
    provider_team_id: str
    canonical_team_id: int
    provenance_status: str  # verified | unproven | unknown
    evidence_ref: str | None = None


@dataclass(frozen=True)
class ProviderTeamLinkIssue:
    status: str
    provider: str
    sport: str
    provider_team_ids: tuple[str, ...]
    canonical_team_ids: tuple[int, ...]
    reason: str


@dataclass(frozen=True)
class ProviderTeamLinkInventoryAudit:
    status: str  # clean | review_required | rejected
    records: int
    verified_records: int
    unproven_records: int
    unknown_records: int
    issues: tuple[ProviderTeamLinkIssue, ...]
    reason: str


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _positive_id(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def audit_provider_team_link_inventory(
    records: Iterable[ProviderTeamLinkRecord],
) -> ProviderTeamLinkInventoryAudit:
    """Classify duplicate keys, conflicting targets and missing provenance.

    Namespace identity is exactly (provider, sport, provider_team_id).
    Repeated namespace keys are never silently deduplicated. A single canonical
    team linked to multiple IDs in one namespace is review-only (possible
    provider renumbering/alias history), not automatically a collision.
    Numeric IDs in different provider or sport namespaces are independent.
    """
    try:
        rows = tuple(records)
    except TypeError:
        return ProviderTeamLinkInventoryAudit(
            "rejected", 0, 0, 0, 0, (), "records_not_iterable"
        )
    if any(not isinstance(row, ProviderTeamLinkRecord) for row in rows):
        return ProviderTeamLinkInventoryAudit(
            "rejected", len(rows), 0, 0, 0, (), "invalid_record_type"
        )

    for row in rows:
        if (
            not _text(row.provider)
            or not _text(row.sport)
            or not _text(row.provider_team_id)
            or not _positive_id(row.canonical_team_id)
            or row.provenance_status not in ("verified", "unproven", "unknown")
            or (row.provenance_status == "verified" and not _text(row.evidence_ref))
            or (row.evidence_ref is not None and not _text(row.evidence_ref))
        ):
            return ProviderTeamLinkInventoryAudit(
                "rejected", len(rows), 0, 0, 0, (), "invalid_link_record"
            )

    verified = sum(row.provenance_status == "verified" for row in rows)
    unproven = sum(row.provenance_status == "unproven" for row in rows)
    unknown = sum(row.provenance_status == "unknown" for row in rows)
    issues: list[ProviderTeamLinkIssue] = []

    by_namespace: dict[tuple[str, str, str], list[ProviderTeamLinkRecord]] = {}
    by_canonical: dict[tuple[str, str, int], set[str]] = {}
    for row in rows:
        key = (row.provider, row.sport, row.provider_team_id)
        by_namespace.setdefault(key, []).append(row)
        by_canonical.setdefault((row.provider, row.sport, row.canonical_team_id), set()).add(
            row.provider_team_id
        )

    for (provider, sport, external_id), group in sorted(by_namespace.items()):
        targets = tuple(sorted({row.canonical_team_id for row in group}))
        if len(targets) > 1:
            issues.append(ProviderTeamLinkIssue(
                "conflicting_targets", provider, sport, (external_id,), targets,
                "one_provider_team_namespace_maps_to_multiple_canonical_teams",
            ))
        elif len(group) > 1:
            issues.append(ProviderTeamLinkIssue(
                "duplicate_namespace_key", provider, sport, (external_id,), targets,
                "provider_team_namespace_key_occurs_more_than_once",
            ))
        if any(row.provenance_status != "verified" for row in group):
            issues.append(ProviderTeamLinkIssue(
                "unproven_link", provider, sport, (external_id,), targets,
                "mapping_has_no_verified_independent_game_level_provenance",
            ))

    for (provider, sport, canonical_id), external_ids in sorted(by_canonical.items()):
        if len(external_ids) > 1:
            issues.append(ProviderTeamLinkIssue(
                "multiple_external_ids_for_canonical_team", provider, sport,
                tuple(sorted(external_ids)), (canonical_id,),
                "multiple_provider_ids_target_one_canonical_team_requires_alias_or_renumbering_review",
            ))

    status = "review_required" if issues else "clean"
    return ProviderTeamLinkInventoryAudit(
        status, len(rows), verified, unproven, unknown, tuple(issues),
        "inventory_contains_items_requiring_manual_review" if issues else "no_collisions_or_provenance_gaps_detected",
    )
