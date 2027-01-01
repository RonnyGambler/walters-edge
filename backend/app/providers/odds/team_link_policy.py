"""Fail-closed policy for provider-team identity quarantine.

This is a pure policy decision helper. It does not read or write Team.api_id,
persist crosswalks, call providers, or make assignments. Even evidence-verified
results require an explicit, separately reviewed persistence operation.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TeamLinkPolicyDecision:
    status: str  # candidate_only | legacy_unknown | conflict | evidence_verified | rejected
    usable_for_resolution: bool
    auto_assign: bool
    canonical_team_id: int | None
    reason: str


def _positive_id(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def classify_provider_team_link(
    *,
    provider: str,
    sport: str,
    provider_team_id: str,
    canonical_team_id: int | None,
    existing_provider_team_id: str | None = None,
    provenance_status: str = "unknown",
    evidence_verified: bool = False,
) -> TeamLinkPolicyDecision:
    """Classify a proposed link without ever assigning or overwriting an ID.

    Precedence is deliberate:
    1. malformed identity/evidence flags are rejected;
    2. a different existing ID is a conflict, regardless of incoming evidence;
    3. an existing legacy ID without verified provenance is legacy_unknown;
    4. no existing ID is candidate_only unless independent evidence is verified;
    5. only an explicitly evidence-verified, non-conflicting link is resolvable.

    evidence_verified is an assertion supplied by a caller that has already
    run the independent multi-game evidence gate. This helper does not validate
    evidence contents and must not be used to manufacture that assertion.
    """
    if (
        not _text(provider)
        or not _text(sport)
        or not _text(provider_team_id)
        or (canonical_team_id is not None and not _positive_id(canonical_team_id))
        or (existing_provider_team_id is not None and not _text(existing_provider_team_id))
        or provenance_status not in ("verified", "unproven", "unknown")
        or not isinstance(evidence_verified, bool)
        or (canonical_team_id is None and evidence_verified)
    ):
        return TeamLinkPolicyDecision("rejected", False, False, None, "invalid_identity_or_policy_input")

    if existing_provider_team_id is not None and existing_provider_team_id != provider_team_id:
        return TeamLinkPolicyDecision("conflict", False, False, None, "existing_provider_id_differs_from_incoming_id")

    if existing_provider_team_id is not None:
        if provenance_status == "verified" and evidence_verified:
            return TeamLinkPolicyDecision(
                "evidence_verified", True, False, canonical_team_id,
                "existing_link_has_independent_verified_evidence",
            )
        return TeamLinkPolicyDecision(
            "legacy_unknown", False, False, None,
            "existing_legacy_link_remains_quarantined_without_verified_evidence",
        )

    if evidence_verified:
        return TeamLinkPolicyDecision(
            "evidence_verified", True, False, canonical_team_id,
            "new_link_has_independent_verified_evidence_but_requires_explicit_persistence",
        )

    return TeamLinkPolicyDecision(
        "candidate_only", False, False, None,
        "new_provider_id_is_candidate_only_until_independent_evidence_is_verified",
    )
