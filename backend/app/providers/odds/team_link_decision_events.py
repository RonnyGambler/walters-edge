"""Pure normalization and fingerprinting for provider-team decision telemetry.

This module creates an immutable, bounded event envelope only. It performs no
logging, database I/O, provider calls, crosswalk resolution, or assignments.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json

from app.providers.odds.api_football_team_link_adapter import (
    ApiFootballSoccerTeamLinkDecision,
)

_ALLOWED_STATUSES = {
    "candidate_only",
    "legacy_unknown",
    "conflict",
    "evidence_verified",
    "rejected",
}
_ALLOWED_BOUNDARIES = {
    "pipeline.attach_fixtures",
    "pipeline.ingest_results",
    "historical_backfill._team",
    "inventory.read_only",
    "test",
}


@dataclass(frozen=True)
class ProviderTeamLinkDecisionEvent:
    provider: str
    sport: str
    canonical_team_id: int | None
    incoming_provider_team_id: str | None
    existing_legacy_provider_team_id: str | None
    legacy_field: str
    decision_status: str
    reason_code: str
    source_boundary: str
    evidence_ref: str | None
    evidence_hash: str | None
    policy_version: str
    observed_at: datetime
    event_fingerprint: str


def _positive_id(value: object, *, optional: bool = False) -> bool:
    if optional and value is None:
        return True
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _bounded_text(value: object, *, max_length: int = 128) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and len(value) <= max_length
        and value == value.strip()
    )


def _aware_utc(value: object) -> datetime | None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        return None
    return value.astimezone(timezone.utc)


def build_provider_team_link_decision_event(
    *,
    decision: ApiFootballSoccerTeamLinkDecision,
    source_boundary: str,
    observed_at: datetime,
    evidence_ref: str | None = None,
    evidence_hash: str | None = None,
    policy_version: str = "f3a7-v1",
) -> ProviderTeamLinkDecisionEvent | None:
    """Build a safe event envelope; return None for malformed/unbounded input.

    The fingerprint excludes observed_at so retries of the same normalized
    decision are idempotent. Evidence hash and policy version are included so
    materially different evidence/policy decisions create distinct events.
    """
    if not isinstance(decision, ApiFootballSoccerTeamLinkDecision):
        return None
    policy = decision.policy
    if (
        decision.provider != "api_football"
        or decision.sport != "SOC"
        or policy.status not in _ALLOWED_STATUSES
        or not _bounded_text(policy.reason, max_length=160)
        or source_boundary not in _ALLOWED_BOUNDARIES
        or not _bounded_text(policy_version, max_length=32)
        or not _positive_id(policy.canonical_team_id, optional=True)
        or not _positive_id(decision.incoming_api_id, optional=True)
        or not _positive_id(decision.existing_api_id, optional=True)
        or (evidence_ref is not None and not _bounded_text(evidence_ref, max_length=160))
        or (
            evidence_hash is not None
            and (
                not isinstance(evidence_hash, str)
                or len(evidence_hash) != 64
                or any(ch not in "0123456789abcdef" for ch in evidence_hash)
            )
        )
    ):
        return None

    observed_utc = _aware_utc(observed_at)
    if observed_utc is None:
        return None

    incoming = (
        str(decision.incoming_api_id)
        if decision.incoming_api_id is not None else None
    )
    existing = (
        str(decision.existing_api_id)
        if decision.existing_api_id is not None else None
    )
    evidence_hash_value = evidence_hash
    identity = {
        "provider": decision.provider,
        "sport": decision.sport,
        "canonical_team_id": policy.canonical_team_id,
        "incoming_provider_team_id": incoming,
        "existing_legacy_provider_team_id": existing,
        "legacy_field": "Team.api_id",
        "decision_status": policy.status,
        "reason_code": policy.reason,
        "source_boundary": source_boundary,
        "evidence_hash": evidence_hash_value,
        "policy_version": policy_version,
    }
    encoded = json.dumps(
        identity, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    fingerprint = hashlib.sha256(encoded).hexdigest()

    return ProviderTeamLinkDecisionEvent(
        provider=decision.provider,
        sport=decision.sport,
        canonical_team_id=policy.canonical_team_id,
        incoming_provider_team_id=incoming,
        existing_legacy_provider_team_id=existing,
        legacy_field="Team.api_id",
        decision_status=policy.status,
        reason_code=policy.reason,
        source_boundary=source_boundary,
        evidence_ref=evidence_ref,
        evidence_hash=evidence_hash_value,
        policy_version=policy_version,
        observed_at=observed_utc,
        event_fingerprint=fingerprint,
    )
