from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.engine.provider_source_catalog import (
    ProviderSourceCatalog,
    ProviderSourceRecord,
    ProviderSourceRequest,
)
from app.engine.provider_source_eligibility import ProviderSourceContract
from app.engine.provider_source_policy import (
    DEFAULT_PROVIDER_SOURCE_CATALOG,
    build_provider_source_gate,
    resolve_exact_provider_scope,
)
from app.providers import build_registry


NOW = datetime(2027, 1, 2, 12, tzinfo=timezone.utc)


def approved_catalog():
    contract = ProviderSourceContract(
        source_id="feed-a-nba",
        provider="Feed A",
        sport="NBA",
        competition="NBA regular season",
        terms_url="https://example.test/terms",
        license_name="Commercial data license",
        license_version="2027-01",
        license_checked_at=NOW,
        commercial_allowed=True,
        betting_allowed=True,
        public_display_allowed=True,
        redistribution_allowed=False,
        derived_data_allowed=True,
        model_training_allowed=True,
        historical_storage_allowed=True,
        upstream_rights_cleared=True,
        external_id_namespace="feed-a:nba",
        event_time_semantics="UTC game start",
        availability_time_semantics="provider published_at",
        correction_policy="Corrections are new observations",
        response_schema_version="v1",
        normalizer_version="v1",
    )
    record = ProviderSourceRecord(
        contract=contract,
        category="stats",
        endpoint="/games/boxscores",
        revision="r1",
        status="approved",
        active_from=NOW.replace(hour=0),
        approved_at=NOW,
    )
    return ProviderSourceCatalog(version="catalog-test-v1", records=(record,))


def test_default_catalog_is_empty_and_never_auto_approves():
    assert DEFAULT_PROVIDER_SOURCE_CATALOG.records == ()
    gate = build_provider_source_gate()
    decision = gate(
        provider=SimpleNamespace(name="Feed A"),
        category="stats",
        endpoint="/games/boxscores",
        params={"sport": "NBA", "competition": "NBA regular season"},
        intended_use="derived_data",
    )
    assert not decision.eligible
    assert decision.status == "unresolved"
    assert "source_not_found" in decision.reasons


def test_default_runtime_registry_has_central_gate_injected():
    registry = build_registry()
    assert callable(registry.source_gate)
    assert registry.source_gate is not None


def test_exact_scope_resolver_uses_only_explicit_fields():
    request = resolve_exact_provider_scope(
        provider=SimpleNamespace(name="Feed A"),
        category="stats",
        endpoint="/games/boxscores",
        params={"sport": "NBA", "competition": "NBA regular season", "league": "nba"},
        intended_use="derived_data",
    )
    assert request == ProviderSourceRequest(
        provider="Feed A",
        sport="NBA",
        competition="NBA regular season",
        category="stats",
        endpoint="/games/boxscores",
        intended_use="derived_data",
    )


@pytest.mark.parametrize(
    ("params", "endpoint"),
    [
        ({"league": "nba"}, "/games/boxscores"),
        ({"sport": "NBA"}, "/games/boxscores"),
        ({"sport": "NBA", "competition": "NBA regular season"}, None),
    ],
)
def test_scope_resolver_never_infers_missing_scope(params, endpoint):
    with pytest.raises(ValueError):
        resolve_exact_provider_scope(
            provider=SimpleNamespace(name="Feed A"),
            category="stats",
            endpoint=endpoint,
            params=params,
            intended_use="derived_data",
        )


def test_provider_source_gate_resolves_exact_approved_scope():
    gate = build_provider_source_gate(approved_catalog())
    decision = gate(
        provider=SimpleNamespace(name="Feed A"),
        category="stats",
        endpoint="/games/boxscores",
        params={"sport": "NBA", "competition": "NBA regular season"},
        intended_use="derived_data",
    )
    assert decision.eligible
    assert decision.source_id == "feed-a-nba"
    assert decision.catalog_version == "catalog-test-v1"
    assert decision.contract_revision == "r1"


def test_provider_source_gate_rejects_provider_mismatch():
    gate = build_provider_source_gate(approved_catalog())
    with pytest.raises(ValueError, match="provider"):
        gate(
            provider=SimpleNamespace(name="Other Feed"),
            category="stats",
            endpoint="/games/boxscores",
            params={"sport": "NBA", "competition": "NBA regular season"},
            intended_use="derived_data",
        )


def test_provider_source_gate_rejects_endpoint_mismatch():
    gate = build_provider_source_gate(approved_catalog())
    with pytest.raises(ValueError, match="endpoint"):
        gate(
            provider=SimpleNamespace(name="Feed A"),
            category="stats",
            endpoint="/games/players",
            params={"sport": "NBA", "competition": "NBA regular season"},
            intended_use="derived_data",
        )


def test_catalog_snapshot_type_is_required():
    with pytest.raises(TypeError, match="ProviderSourceCatalog"):
        build_provider_source_gate(object())
