"""Versioned, exact-scope provider source catalog.

Pure in-memory policy resolution only. No provider I/O, persistence, credentials,
or automatic legal approval is performed here.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from app.engine.provider_source_eligibility import (
    ProviderSourceContract,
    evaluate_provider_source,
)


_SOURCE_STATUSES = frozenset({"candidate", "approved", "revoked"})


def _non_empty(value: object, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")


def _aware(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")


@dataclass(frozen=True)
class ProviderSourceRecord:
    """One source's scope and approval state within a catalog revision."""

    contract: ProviderSourceContract
    category: str
    endpoint: str
    revision: str
    status: str
    active_from: datetime
    active_until: datetime | None = None
    approved_at: datetime | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.contract, ProviderSourceContract):
            raise TypeError("contract must be a ProviderSourceContract")
        for field in ("category", "endpoint", "revision"):
            _non_empty(getattr(self, field), field)
        if self.status not in _SOURCE_STATUSES:
            raise ValueError("unsupported provider source status")
        _aware(self.active_from, "active_from")
        if self.active_until is not None:
            _aware(self.active_until, "active_until")
            if self.active_until <= self.active_from:
                raise ValueError("active_until must be later than active_from")
        if self.approved_at is not None:
            _aware(self.approved_at, "approved_at")
        if self.status == "approved" and self.approved_at is None:
            raise ValueError("approved source requires approved_at")


@dataclass(frozen=True)
class ProviderSourceRequest:
    provider: str
    sport: str
    competition: str
    category: str
    endpoint: str
    intended_use: str

    def __post_init__(self) -> None:
        for field in ("provider", "sport", "competition", "category", "endpoint", "intended_use"):
            _non_empty(getattr(self, field), field)


@dataclass(frozen=True)
class ProviderSourceResolution:
    eligible: bool
    status: str
    reasons: tuple[str, ...]
    source_id: str | None = None
    catalog_version: str | None = None
    contract_revision: str | None = None


@dataclass(frozen=True)
class ProviderSourceCatalog:
    """Immutable catalog snapshot; callers must replace it with a new version."""

    version: str
    records: tuple[ProviderSourceRecord, ...]

    def __post_init__(self) -> None:
        _non_empty(self.version, "version")
        if not isinstance(self.records, tuple):
            raise TypeError("records must be a tuple")
        seen: set[tuple[str, str, str]] = set()
        for record in self.records:
            if not isinstance(record, ProviderSourceRecord):
                raise TypeError("records must contain ProviderSourceRecord values")
            # A source may expose multiple explicitly scoped endpoints. Only
            # duplicate source+category+endpoint records are structurally invalid.
            record_key = (record.contract.source_id, record.category, record.endpoint)
            if record_key in seen:
                raise ValueError("duplicate source endpoint record in catalog")
            seen.add(record_key)

    def resolve(
        self,
        request: ProviderSourceRequest,
        *,
        now: datetime,
    ) -> ProviderSourceResolution:
        """Resolve exactly one approved source for an exact provider/sport/competition scope.

        Missing, ambiguous, candidate, revoked, not-yet-active, expired, or
        rights-ineligible sources fail closed. Matching is deliberately exact;
        no case folding, aliases, league inheritance, or cross-sport fallback.
        """
        if not isinstance(request, ProviderSourceRequest):
            raise TypeError("request must be a ProviderSourceRequest")
        _aware(now, "now")

        matches = tuple(
            record for record in self.records
            if (
                record.contract.provider == request.provider
                and record.contract.sport == request.sport
                and record.contract.competition == request.competition
                and record.category == request.category
                and record.endpoint == request.endpoint
            )
        )
        if not matches:
            return ProviderSourceResolution(False, "unresolved", ("source_not_found",),
                                            catalog_version=self.version)
        if len(matches) != 1:
            return ProviderSourceResolution(False, "ambiguous", ("multiple_exact_scope_sources",),
                                            catalog_version=self.version)

        record = matches[0]
        source_id = record.contract.source_id
        metadata = {
            "source_id": source_id,
            "catalog_version": self.version,
            "contract_revision": record.revision,
        }
        if record.status == "revoked":
            return ProviderSourceResolution(False, "revoked", ("source_revoked",), **metadata)
        if record.status != "approved":
            return ProviderSourceResolution(False, "not_approved", ("source_not_approved",), **metadata)
        if now < record.active_from:
            return ProviderSourceResolution(False, "not_yet_active", ("source_not_yet_active",), **metadata)
        if record.active_until is not None and now >= record.active_until:
            return ProviderSourceResolution(False, "expired", ("source_expired",), **metadata)

        required_uses = (request.intended_use,)
        if request.intended_use == "point_in_time_evaluation":
            # PIT reconstruction necessarily stores/uses historical observations.
            required_uses += ("historical_storage",)
        eligibility = evaluate_provider_source(
            record.contract, intended_uses=required_uses
        )
        if not eligibility.eligible:
            return ProviderSourceResolution(False, "ineligible", eligibility.reasons, **metadata)
        return ProviderSourceResolution(True, "eligible", (), **metadata)

    def registry_gate(self, scope_resolver):
        """Adapt this immutable catalog snapshot to ProviderRegistry's gate contract.

        scope_resolver receives provider, category, params, and intended_use; direct
        clients additionally supply endpoint. It must return one exact
        ProviderSourceRequest. No scope is inferred from provider names,
        competition aliases, or adjacent sports.
        """
        if not callable(scope_resolver):
            raise TypeError("scope_resolver must be callable")

        def authorize(*, provider, category, params, intended_use, endpoint=None):
            scope = {
                "provider": provider, "category": category, "params": dict(params),
                "intended_use": intended_use,
            }
            if endpoint is not None:
                scope["endpoint"] = endpoint
            request = scope_resolver(**scope)
            if not isinstance(request, ProviderSourceRequest):
                raise TypeError("scope_resolver must return ProviderSourceRequest")
            provider_name = getattr(provider, "name", None)
            if not isinstance(provider_name, str) or not provider_name.strip():
                raise ValueError("provider must expose an exact non-empty name")
            if request.provider != provider_name:
                raise ValueError("resolved source scope provider does not match request")
            if request.category != category or request.intended_use != intended_use:
                raise ValueError("resolved source scope does not match requested category/use")
            if endpoint is not None and request.endpoint != endpoint:
                raise ValueError("resolved source scope endpoint does not match request")
            return self.resolve(request, now=datetime.now(timezone.utc))

        return authorize
