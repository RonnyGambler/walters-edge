"""Fail-closed eligibility contract for external sports-data sources.

Pure validation only: no provider I/O, persistence, credentials, or legal opinions.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal


TriState = bool | None
IntendedUse = Literal[
    "public_display", "redistribution", "derived_data",
    "model_training", "historical_storage", "point_in_time_evaluation",
]


@dataclass(frozen=True)
class ProviderSourceContract:
    source_id: str
    provider: str
    sport: str
    competition: str
    terms_url: str
    license_name: str
    license_version: str
    license_checked_at: datetime | None
    commercial_allowed: TriState
    betting_allowed: TriState
    public_display_allowed: TriState
    redistribution_allowed: TriState
    derived_data_allowed: TriState
    model_training_allowed: TriState
    historical_storage_allowed: TriState
    upstream_rights_cleared: TriState
    external_id_namespace: str
    event_time_semantics: str
    availability_time_semantics: str | None
    correction_policy: str
    response_schema_version: str
    normalizer_version: str
    attribution_text: str | None = None


@dataclass(frozen=True)
class ProviderEligibility:
    eligible: bool
    reasons: tuple[str, ...]


_REQUIRED_TEXT = (
    "source_id", "provider", "sport", "competition", "terms_url",
    "license_name", "license_version", "external_id_namespace",
    "event_time_semantics", "correction_policy",
    "response_schema_version", "normalizer_version",
)
_RIGHTS = (
    "commercial_allowed", "betting_allowed", "public_display_allowed",
    "redistribution_allowed", "derived_data_allowed",
    "model_training_allowed", "historical_storage_allowed",
    "upstream_rights_cleared",
)
_USE_TO_RIGHT = {
    "public_display": "public_display_allowed",
    "redistribution": "redistribution_allowed",
    "derived_data": "derived_data_allowed",
    "model_training": "model_training_allowed",
    "historical_storage": "historical_storage_allowed",
}


def evaluate_provider_source(
    source: ProviderSourceContract,
    *,
    intended_uses: tuple[str, ...] = (),
) -> ProviderEligibility:
    """Return eligibility for WolfEdge's betting product; unknown rights fail closed.

    Every source needs explicit commercial, betting, and upstream-rights clearance.
    Optional intended uses require their own explicit permission. Point-in-time
    evaluation additionally requires documented source availability-time semantics.
    """
    if not isinstance(source, ProviderSourceContract):
        raise TypeError("source must be a ProviderSourceContract")

    reasons: list[str] = []
    for field in _REQUIRED_TEXT:
        value = getattr(source, field)
        if not isinstance(value, str) or not value.strip():
            reasons.append(f"missing_{field}")

    checked = source.license_checked_at
    if not isinstance(checked, datetime) or checked.tzinfo is None or checked.utcoffset() is None:
        reasons.append("license_checked_at_must_be_timezone_aware")

    for field in _RIGHTS:
        value = getattr(source, field)
        if value is not None and type(value) is not bool:
            reasons.append(f"invalid_{field}")
        elif value is not True and field in (
            "commercial_allowed", "betting_allowed", "upstream_rights_cleared"
        ):
            reasons.append(f"{field}_not_cleared")

    for use in intended_uses:
        if use == "point_in_time_evaluation":
            if not isinstance(source.availability_time_semantics, str) or not source.availability_time_semantics.strip():
                reasons.append("missing_availability_time_semantics")
            continue
        right = _USE_TO_RIGHT.get(use)
        if right is None:
            reasons.append(f"unsupported_intended_use:{use}")
        elif getattr(source, right) is not True:
            reasons.append(f"{right}_not_cleared")

    # A source with no declared rights cannot pass merely by omitting intended uses.
    if source.attribution_text is not None and (
        not isinstance(source.attribution_text, str) or not source.attribution_text.strip()
    ):
        reasons.append("invalid_attribution_text")

    return ProviderEligibility(not reasons, tuple(dict.fromkeys(reasons)))
