from dataclasses import replace
from datetime import datetime, timezone

import pytest

from app.engine.provider_source_eligibility import (
    ProviderSourceContract,
    evaluate_provider_source,
)


CHECKED = datetime(2027, 1, 2, tzinfo=timezone.utc)


def source(**overrides):
    values = dict(
        source_id="feed-a-nba",
        provider="Feed A",
        sport="NBA",
        competition="NBA regular season",
        terms_url="https://example.test/terms",
        license_name="Commercial data license",
        license_version="2027-01",
        license_checked_at=CHECKED,
        commercial_allowed=True,
        betting_allowed=True,
        public_display_allowed=True,
        redistribution_allowed=False,
        derived_data_allowed=True,
        model_training_allowed=True,
        historical_storage_allowed=True,
        upstream_rights_cleared=True,
        external_id_namespace="feed-a:nba",
        event_time_semantics="UTC game start timestamp",
        availability_time_semantics="provider published_at timestamp",
        correction_policy="Corrections are new versioned observations",
        response_schema_version="v1",
        normalizer_version="v1",
        attribution_text="Feed A",
    )
    values.update(overrides)
    return ProviderSourceContract(**values)


def test_accepts_explicitly_cleared_commercial_betting_source():
    result = evaluate_provider_source(source())
    assert result.eligible
    assert result.reasons == ()


@pytest.mark.parametrize(
    ("field", "reason"),
    [
        ("commercial_allowed", "commercial_allowed_not_cleared"),
        ("betting_allowed", "betting_allowed_not_cleared"),
        ("upstream_rights_cleared", "upstream_rights_cleared_not_cleared"),
    ],
)
@pytest.mark.parametrize("value", [False, None])
def test_fails_closed_for_missing_or_denied_core_rights(field, reason, value):
    result = evaluate_provider_source(source(**{field: value}))
    assert not result.eligible
    assert reason in result.reasons


@pytest.mark.parametrize(
    ("use", "field"),
    [
        ("public_display", "public_display_allowed"),
        ("redistribution", "redistribution_allowed"),
        ("derived_data", "derived_data_allowed"),
        ("model_training", "model_training_allowed"),
        ("historical_storage", "historical_storage_allowed"),
    ],
)
def test_each_intended_use_requires_its_own_permission(use, field):
    result = evaluate_provider_source(
        source(**{field: None}), intended_uses=(use,)
    )
    assert not result.eligible
    assert f"{field}_not_cleared" in result.reasons


def test_point_in_time_evaluation_requires_availability_semantics():
    result = evaluate_provider_source(
        source(availability_time_semantics=None),
        intended_uses=("point_in_time_evaluation",),
    )
    assert not result.eligible
    assert "missing_availability_time_semantics" in result.reasons


def test_unknown_intended_use_is_rejected():
    result = evaluate_provider_source(source(), intended_uses=("settlement",))
    assert not result.eligible
    assert "unsupported_intended_use:settlement" in result.reasons


@pytest.mark.parametrize(
    "field",
    ["source_id", "provider", "sport", "competition", "terms_url",
     "license_name", "license_version", "external_id_namespace",
     "event_time_semantics", "correction_policy",
     "response_schema_version", "normalizer_version"],
)
def test_required_contract_metadata_cannot_be_blank(field):
    result = evaluate_provider_source(source(**{field: "  "}))
    assert not result.eligible
    assert f"missing_{field}" in result.reasons


def test_license_review_timestamp_must_be_timezone_aware():
    result = evaluate_provider_source(
        source(license_checked_at=datetime(2027, 1, 2))
    )
    assert not result.eligible
    assert "license_checked_at_must_be_timezone_aware" in result.reasons


def test_invalid_rights_value_is_rejected():
    for invalid in ("yes", 1, 0):
        result = evaluate_provider_source(source(commercial_allowed=invalid))
        assert not result.eligible
        assert "invalid_commercial_allowed" in result.reasons


def test_attribution_must_not_be_blank_when_supplied():
    result = evaluate_provider_source(source(attribution_text=" "))
    assert not result.eligible
    assert "invalid_attribution_text" in result.reasons


def test_rejects_wrong_contract_type():
    with pytest.raises(TypeError, match="ProviderSourceContract"):
        evaluate_provider_source(object())
