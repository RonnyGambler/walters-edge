from datetime import datetime, timedelta, timezone

import pytest

from app.engine.provider_source_catalog import (
    ProviderSourceCatalog,
    ProviderSourceRecord,
    ProviderSourceRequest,
)
from app.engine.provider_source_eligibility import ProviderSourceContract


NOW = datetime(2027, 1, 2, 12, tzinfo=timezone.utc)


def contract(**overrides):
    values = dict(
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
        event_time_semantics="UTC game start timestamp",
        availability_time_semantics="provider published_at timestamp",
        correction_policy="Corrections are new versioned observations",
        response_schema_version="v1",
        normalizer_version="v1",
    )
    values.update(overrides)
    return ProviderSourceContract(**values)


def record(**overrides):
    values = dict(
        contract=contract(),
        category="stats",
        endpoint="games/boxscores",
        revision="r1",
        status="approved",
        active_from=NOW - timedelta(days=1),
        approved_at=NOW - timedelta(hours=1),
    )
    values.update(overrides)
    return ProviderSourceRecord(**values)


def request(**overrides):
    values = dict(
        provider="Feed A",
        sport="NBA",
        competition="NBA regular season",
        category="stats",
        endpoint="games/boxscores",
        intended_use="historical_storage",
    )
    values.update(overrides)
    return ProviderSourceRequest(**values)


def catalog(*records, version="catalog-v1"):
    return ProviderSourceCatalog(version=version, records=tuple(records))


def test_resolves_one_approved_exact_scope_source():
    result = catalog(record()).resolve(request(), now=NOW)
    assert result.eligible
    assert result.status == "eligible"
    assert result.source_id == "feed-a-nba"
    assert result.catalog_version == "catalog-v1"
    assert result.contract_revision == "r1"
    assert result.reasons == ()


@pytest.mark.parametrize(
    ("changes", "status", "reason"),
    [
        ({"sport": "NFL"}, "unresolved", "source_not_found"),
        ({"competition": "NBA playoffs"}, "unresolved", "source_not_found"),
        ({"provider": "feed a"}, "unresolved", "source_not_found"),
        ({"category": "odds"}, "unresolved", "source_not_found"),
        ({"endpoint": "players/stats"}, "unresolved", "source_not_found"),
    ],
)
def test_scope_mismatch_fails_closed(changes, status, reason):
    result = catalog(record()).resolve(request(**changes), now=NOW)
    assert not result.eligible
    assert result.status == status
    assert reason in result.reasons


def test_missing_source_fails_closed():
    result = catalog().resolve(request(), now=NOW)
    assert not result.eligible
    assert result.status == "unresolved"


def test_candidate_source_is_not_implicitly_approved():
    result = catalog(record(status="candidate", approved_at=None)).resolve(request(), now=NOW)
    assert not result.eligible
    assert result.status == "not_approved"


def test_revoked_source_fails_closed():
    result = catalog(record(status="revoked")).resolve(request(), now=NOW)
    assert not result.eligible
    assert result.status == "revoked"


def test_source_before_active_window_fails_closed():
    result = catalog(record(active_from=NOW + timedelta(seconds=1))).resolve(request(), now=NOW)
    assert not result.eligible
    assert result.status == "not_yet_active"


def test_source_at_active_until_boundary_is_expired():
    result = catalog(record(active_until=NOW)).resolve(request(), now=NOW)
    assert not result.eligible
    assert result.status == "expired"


def test_multiple_exact_scope_records_are_ambiguous():
    second = record(contract=contract(source_id="feed-b-nba", provider="Feed A"), revision="r2")
    result = catalog(record(), second).resolve(request(), now=NOW)
    assert not result.eligible
    assert result.status == "ambiguous"


def test_requested_use_requires_its_own_right():
    result = catalog(record(contract=contract(model_training_allowed=False))).resolve(
        request(intended_use="model_training"), now=NOW
    )
    assert not result.eligible
    assert result.status == "ineligible"
    assert "model_training_allowed_not_cleared" in result.reasons


def test_point_in_time_use_requires_availability_timestamp_semantics():
    result = catalog(record(contract=contract(availability_time_semantics=None))).resolve(
        request(intended_use="point_in_time_evaluation"), now=NOW
    )
    assert not result.eligible
    assert "missing_availability_time_semantics" in result.reasons


def test_point_in_time_use_also_requires_historical_storage_permission():
    result = catalog(record(contract=contract(historical_storage_allowed=False))).resolve(
        request(intended_use="point_in_time_evaluation"), now=NOW
    )
    assert not result.eligible
    assert "historical_storage_allowed_not_cleared" in result.reasons


def test_same_source_can_expose_multiple_explicit_endpoints():
    second = record(endpoint="teams/rosters")
    snapshot = catalog(record(), second)
    assert len(snapshot.records) == 2


def test_catalog_rejects_duplicate_source_endpoint_records():
    with pytest.raises(ValueError, match="duplicate source endpoint"):
        catalog(record(), record())


def test_catalog_requires_tuple_snapshot():
    with pytest.raises(TypeError, match="records must be a tuple"):
        ProviderSourceCatalog(version="v1", records=[record()])


def test_record_requires_approval_timestamp_when_approved():
    with pytest.raises(ValueError, match="approved_at"):
        record(approved_at=None)


def test_naive_resolution_time_is_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        catalog(record()).resolve(request(), now=datetime(2027, 1, 2, 12))


def test_contract_revision_is_returned_for_audit():
    result = catalog(record(revision="license-review-2027-01-02")).resolve(request(), now=NOW)
    assert result.contract_revision == "license-review-2027-01-02"


def test_registry_gate_uses_exact_scope_resolver_and_catalog_revision():
    snapshot = catalog(record(), version="catalog-live-v3")

    def scope_resolver(*, provider, category, params, intended_use):
        assert provider.name == "Feed A"
        return request()

    gate = snapshot.registry_gate(scope_resolver)
    decision = gate(
        provider=type("Provider", (), {"name": "Feed A"})(),
        category="stats",
        params={},
        intended_use="historical_storage",
    )
    assert decision.eligible
    assert decision.source_id == "feed-a-nba"
    assert decision.catalog_version == "catalog-live-v3"


def test_registry_gate_rejects_scope_resolver_returning_wrong_type():
    gate = catalog(record()).registry_gate(lambda **kwargs: {"sport": "NBA"})
    with pytest.raises(TypeError, match="ProviderSourceRequest"):
        gate(
            provider=object(), category="stats", params={},
            intended_use="historical_storage",
        )


def test_registry_gate_rejects_category_or_use_substitution():
    gate = catalog(record()).registry_gate(
        lambda **kwargs: request(category="odds", intended_use="redistribution")
    )
    provider = type("Provider", (), {"name": "Feed A"})()
    with pytest.raises(ValueError, match="category/use"):
        gate(
            provider=provider, category="stats", params={},
            intended_use="historical_storage",
        )


def test_catalog_gate_forwards_endpoint_to_direct_client_scope_resolver():
    snapshot = catalog(
        record(category="fixtures", endpoint="/fixtures"),
        version="direct-client-v1",
    )

    def scope_resolver(**scope):
        assert scope["endpoint"] == "/fixtures"
        return request(category="fixtures", endpoint="/fixtures")

    gate = snapshot.registry_gate(scope_resolver)
    decision = gate(
        provider=type("Provider", (), {"name": "Feed A"})(),
        category="fixtures",
        endpoint="/fixtures",
        params={"date": "2027-01-02"},
        intended_use="historical_storage",
    )
    assert decision.eligible
    assert decision.catalog_version == "direct-client-v1"



def test_registry_gate_rejects_provider_substitution():
    gate = catalog(record()).registry_gate(lambda **kwargs: request(provider="Other Feed"))
    with pytest.raises(ValueError, match="provider"):
        gate(
            provider=type("Provider", (), {"name": "Feed A"})(),
            category="stats", params={}, intended_use="historical_storage",
        )


def test_registry_gate_rejects_endpoint_substitution():
    gate = catalog(record()).registry_gate(lambda **kwargs: request(endpoint="games/players"))
    with pytest.raises(ValueError, match="endpoint"):
        gate(
            provider=type("Provider", (), {"name": "Feed A"})(),
            category="stats", endpoint="games/boxscores", params={},
            intended_use="historical_storage",
        )


def test_registry_gate_requires_provider_identity():
    gate = catalog(record()).registry_gate(lambda **kwargs: request())
    with pytest.raises(ValueError, match="provider must expose"):
        gate(
            provider=object(), category="stats", endpoint="games/boxscores",
            params={}, intended_use="historical_storage",
        )
