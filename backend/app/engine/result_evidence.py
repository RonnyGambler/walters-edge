"""Pure, read-only as-of result evidence resolution for SOC and NBA.

This module consumes already-normalized, identity-linked observations. It does
not fetch providers, resolve fixture crosswalks, settle markets, or write data.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from typing import Iterable


UTC = dt.timezone.utc
_ALLOWED_SPORTS = {"SOC", "NBA"}
_FINAL_STATUS = "final"


@dataclass(frozen=True, slots=True)
class ResultObservation:
    """Immutable normalized result observation with complete provider namespace."""

    provider: str
    product: str
    sport: str
    entity_kind: str
    external_id: str
    canonical_fixture_id: str | None
    captured_at: dt.datetime
    status: str
    normalized_result: tuple[tuple[str, str | int | float], ...]
    payload_hash: str
    normalizer_version: str
    provider_published_at: dt.datetime | None = None
    event_effective_at: dt.datetime | None = None

    def __post_init__(self) -> None:
        for field_name in (
            "provider", "product", "sport", "entity_kind", "external_id",
            "status", "payload_hash", "normalizer_version",
        ):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must be a non-empty string")
            object.__setattr__(self, field_name, value.strip())

        sport = self.sport.upper()
        if sport not in _ALLOWED_SPORTS:
            raise ValueError("sport must be SOC or NBA")
        object.__setattr__(self, "sport", sport)

        if self.canonical_fixture_id is not None:
            if not isinstance(self.canonical_fixture_id, str) or not self.canonical_fixture_id.strip():
                raise ValueError("canonical_fixture_id must be a non-empty string or None")
            object.__setattr__(self, "canonical_fixture_id", self.canonical_fixture_id.strip())

        _require_aware(self.captured_at, "captured_at")
        if self.provider_published_at is not None:
            _require_aware(self.provider_published_at, "provider_published_at")
        if self.event_effective_at is not None:
            _require_aware(self.event_effective_at, "event_effective_at")

        if len(self.payload_hash) != 64 or any(
            char not in "0123456789abcdefABCDEF" for char in self.payload_hash
        ):
            raise ValueError("payload_hash must be a 64-character SHA-256 hex digest")
        object.__setattr__(self, "payload_hash", self.payload_hash.lower())

        if not isinstance(self.normalized_result, tuple) or not self.normalized_result:
            raise ValueError("normalized_result must be a non-empty immutable tuple")
        pairs: list[tuple[str, str | int | float]] = []
        seen: set[str] = set()
        for pair in self.normalized_result:
            if not isinstance(pair, tuple) or len(pair) != 2:
                raise ValueError("normalized_result entries must be key/value pairs")
            key, value = pair
            if not isinstance(key, str) or not key.strip() or key.strip() in seen:
                raise ValueError("normalized_result keys must be unique non-empty strings")
            key = key.strip()
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise ValueError("normalized_result values must be scalar strings or numbers")
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("normalized_result numeric values must be finite")
            seen.add(key)
            pairs.append((key, value))
        object.__setattr__(self, "normalized_result", tuple(sorted(pairs)))


@dataclass(frozen=True, slots=True)
class ResultResolution:
    """Deterministic read-only resolution and the exact evidence lineage used."""

    status: str
    observations: tuple[ResultObservation, ...]
    normalized_result: tuple[tuple[str, str | int | float], ...] | None
    reason: str


def _require_aware(value: dt.datetime, field_name: str) -> dt.datetime:
    if not isinstance(value, dt.datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be a timezone-aware datetime")
    return value.astimezone(UTC)


def _namespace(row: ResultObservation) -> tuple[str, str, str, str, str]:
    return (row.provider, row.product, row.sport, row.entity_kind, row.external_id)


def _observation_sort_key(row: ResultObservation) -> tuple:
    """Stable ordering for evidence lineage, including conflicting records."""
    return (
        _namespace(row),
        row.captured_at.isoformat(),
        row.normalizer_version,
        row.payload_hash,
        row.status,
        repr(row.normalized_result),
        row.provider_published_at.isoformat() if row.provider_published_at else "",
        row.event_effective_at.isoformat() if row.event_effective_at else "",
    )


def resolve_result_observations(
    observations: Iterable[ResultObservation],
    *,
    expected_sport: str,
    canonical_fixture_id: str | None,
    known_at: dt.datetime,
) -> ResultResolution:
    """Resolve exact-fixture observations strictly known before the cutoff.

    The latest version is selected independently for each complete provider
    namespace before finality is checked. No provider precedence is applied.
    """
    cutoff = _require_aware(known_at, "known_at")
    if not isinstance(expected_sport, str) or expected_sport.strip().upper() not in _ALLOWED_SPORTS:
        raise ValueError("expected_sport must be SOC or NBA")
    sport = expected_sport.strip().upper()
    if canonical_fixture_id is None or not isinstance(canonical_fixture_id, str) or not canonical_fixture_id.strip():
        return ResultResolution("unresolved", (), None, "canonical_fixture_identity_missing")
    fixture_id = canonical_fixture_id.strip()

    candidates: list[ResultObservation] = []
    for row in observations:
        if not isinstance(row, ResultObservation):
            raise ValueError("observations must contain ResultObservation values")
        if row.sport == sport and row.canonical_fixture_id == fixture_id and row.captured_at < cutoff:
            candidates.append(row)

    if not candidates:
        return ResultResolution("unresolved", (), None, "no_matching_observation_before_cutoff")

    # Same namespace, capture timestamp and normalizer version must not identify
    # different raw payloads or different normalized values.
    version_groups: dict[tuple, list[ResultObservation]] = {}
    for row in candidates:
        key = (*_namespace(row), row.captured_at, row.normalizer_version)
        version_groups.setdefault(key, []).append(row)

    conflicting_versions: list[ResultObservation] = []
    for rows in version_groups.values():
        signatures = {
            (
                row.payload_hash,
                row.status,
                row.normalized_result,
                row.provider_published_at,
                row.event_effective_at,
            )
            for row in rows
        }
        if len(signatures) > 1:
            conflicting_versions.extend(rows)
    if conflicting_versions:
        return ResultResolution(
            "conflict",
            tuple(sorted(conflicting_versions, key=_observation_sort_key)),
            None,
            "same_namespace_version_has_conflicting_payload",
        )

    # Collapse exact retries before selecting the newest captured version.
    deduped: dict[tuple, ResultObservation] = {}
    for row in candidates:
        key = (*_namespace(row), row.captured_at, row.normalizer_version, row.payload_hash)
        deduped.setdefault(key, row)

    latest_by_namespace: dict[tuple, ResultObservation] = {}
    for row in deduped.values():
        key = _namespace(row)
        current = latest_by_namespace.get(key)
        if current is None or row.captured_at > current.captured_at:
            latest_by_namespace[key] = row
        elif row.captured_at == current.captured_at and (
            row.payload_hash != current.payload_hash
            or row.normalizer_version != current.normalizer_version
            or row.normalized_result != current.normalized_result
        ):
            return ResultResolution(
                "conflict",
                tuple(sorted((current, row), key=_observation_sort_key)),
                None,
                "latest_namespace_version_is_ambiguous",
            )

    selected = tuple(sorted(latest_by_namespace.values(), key=_namespace))
    if any(row.status.casefold() != _FINAL_STATUS for row in selected):
        return ResultResolution("unresolved", selected, None, "latest_observation_not_final")

    results = {row.normalized_result for row in selected}
    if len(results) != 1:
        return ResultResolution("conflict", selected, None, "provider_results_disagree")

    return ResultResolution("resolved", selected, next(iter(results)), "provider_results_agree")
