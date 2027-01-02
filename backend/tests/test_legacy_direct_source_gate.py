from types import SimpleNamespace

import pytest

from app import cache
from app.config import settings
from app.ingest.api_football import ApiFootball
from app.ingest.api_sports import ApiSports
from app.ingest.base import ProviderUnavailable


def allowed_gate(calls):
    def gate(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            eligible=True, source_id="source-test",
            catalog_version="catalog-test", contract_revision="revision-test",
            reasons=(),
        )
    return gate


def test_legacy_api_football_denies_before_cache_budget_and_http(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    cache_reads, budget_calls, http_calls = [], [], []
    monkeypatch.setattr(cache, "get_json", lambda key: cache_reads.append(key))
    monkeypatch.setattr(cache, "reserve_daily_budget", lambda *args: budget_calls.append(args))
    api = ApiFootball()
    api.http.get = lambda *args, **kwargs: http_calls.append((args, kwargs))

    with pytest.raises(ProviderUnavailable, match="gate is not configured"):
        api._get("fixtures", {"league": 39, "season": 2026})

    assert cache_reads == []
    assert budget_calls == []
    assert http_calls == []


def test_legacy_api_football_authorizes_exact_endpoint_before_cache(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    cache_reads, budget_calls, http_calls, gate_calls = [], [], [], []
    monkeypatch.setattr(cache, "get_json", lambda key: cache_reads.append(key) or None)
    monkeypatch.setattr(cache, "reserve_daily_budget", lambda *args: budget_calls.append(args) or 1)
    monkeypatch.setattr(cache, "set_json", lambda *args: None)
    api = ApiFootball(source_gate=allowed_gate(gate_calls))
    api.http.get = lambda *args, **kwargs: http_calls.append((args, kwargs)) or {"response": []}

    assert api._get("fixtures", {"league": 39, "season": 2026}) == []
    assert gate_calls[0]["category"] == "stats"
    assert gate_calls[0]["endpoint"] == "/fixtures"
    assert cache_reads and budget_calls and http_calls


def test_legacy_api_football_page_authorizes_before_cache_or_budget(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    cache_reads, budget_calls = [], []
    monkeypatch.setattr(cache, "get_json", lambda key: cache_reads.append(key))
    monkeypatch.setattr(cache, "reserve_daily_budget", lambda *args: budget_calls.append(args))
    api = ApiFootball()

    with pytest.raises(ProviderUnavailable):
        api._get_page("fixtures", {"league": 39, "season": 2026, "page": 1})

    assert cache_reads == []
    assert budget_calls == []


def test_api_sports_denies_before_http_construction_or_request(monkeypatch):
    monkeypatch.setattr(settings, "api_sports_key", "test-key")
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    api = ApiSports()

    with pytest.raises(ProviderUnavailable, match="gate is not configured"):
        api.finished_games("NBA")


def test_api_sports_gate_receives_sport_and_endpoint(monkeypatch):
    monkeypatch.setattr(settings, "api_sports_key", "test-key")
    calls = []
    api = ApiSports(source_gate=allowed_gate(calls))

    class FakeHttp:
        def __init__(self, *args, **kwargs):
            pass
        def get(self, *args, **kwargs):
            return {"response": []}

    import app.ingest.api_sports as module
    original = module.HttpClient
    module.HttpClient = FakeHttp
    try:
        assert api.finished_games("NBA") == []
    finally:
        module.HttpClient = original

    assert calls[0]["category"] == "results"
    assert calls[0]["endpoint"] == "/games"
    assert calls[0]["params"]["sport"] == "NBA"



def test_registry_passes_exact_endpoint_to_source_gate():
    from app.providers.registry import ProviderRegistry
    from app.providers.stats.api_football import ApiFootballStats

    calls = []
    gate = allowed_gate(calls)
    registry = ProviderRegistry(source_gate=gate)
    provider = ApiFootballStats()
    registry.register(provider)

    decision = registry._authorize(
        provider, "stats", {"op": "fixture_stats", "league": "epl"}
    )

    assert decision.eligible
    assert calls[0]["endpoint"] == "/fixtures/statistics"
    assert provider.source_gate is gate



def test_truthy_non_boolean_eligibility_is_rejected(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    cache_reads = []
    monkeypatch.setattr(cache, "get_json", lambda key: cache_reads.append(key))
    gate = lambda **kwargs: SimpleNamespace(
        eligible=1, source_id="source-test",
        catalog_version="catalog-test", contract_revision="revision-test",
        reasons=(),
    )
    api = ApiFootball(source_gate=gate)

    with pytest.raises(ProviderUnavailable, match="not eligible"):
        api._get("fixtures", {"league": 39, "season": 2026})

    assert cache_reads == []
