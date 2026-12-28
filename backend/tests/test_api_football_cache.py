"""API-Football request cache protects the free daily request budget."""
import pytest
import tests._shims  # noqa: F401

from app.config import settings
from app.ingest.api_football import ApiFootball
from app.ingest.base import SourceError
from app.providers.http_clients import ApiFootballClient


def test_api_football_reuses_cached_response(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    store = {}
    ttl_seen = []
    monkeypatch.setattr("app.ingest.api_football.cache.get_json", lambda key: store.get(key))

    def save(key, value, ttl):
        store[key] = value
        ttl_seen.append(ttl)

    monkeypatch.setattr("app.ingest.api_football.cache.set_json", save)
    api = ApiFootball()
    calls = []
    monkeypatch.setattr(api.http, "get", lambda path, params: calls.append((path, params)) or {"response": [{"id": 1}]})

    params = {"team": 10, "last": 10}
    assert api._get("fixtures", params) == [{"id": 1}]
    assert api._get("fixtures", params) == [{"id": 1}]
    assert len(calls) == 1
    assert ttl_seen == [2 * 86400, 24 * 3600]


def test_api_football_cache_ttls_match_data_volatility():
    assert ApiFootball._cache_ttl("fixtures/statistics", {}) == 30 * 86400
    assert ApiFootball._cache_ttl("injuries", {}) == 6 * 3600
    assert ApiFootball._cache_ttl("fixtures", {"team": 10, "last": 10}) == 24 * 3600
    assert ApiFootball._cache_ttl("fixtures", {"from": "2026-12-28", "to": "2027-01-01"}) == 6 * 3600


def test_api_football_daily_budget_blocks_new_uncached_requests(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    monkeypatch.setattr(settings, "api_football_daily_request_budget", 1)
    store = {}

    def save(key, value, ttl):
        store[key] = value

    monkeypatch.setattr("app.ingest.api_football.cache.get_json", lambda key: store.get(key))
    monkeypatch.setattr("app.ingest.api_football.cache.set_json", save)
    api = ApiFootball()
    calls = []
    monkeypatch.setattr(api.http, "get", lambda path, params: calls.append(params) or {"response": [{"id": 1}]})

    assert api._get("fixtures", {"league": 39}) == [{"id": 1}]
    with pytest.raises(SourceError, match="presupuesto diario agotado"):
        api._get("fixtures", {"league": 140})
    assert len(calls) == 1


def test_both_api_football_adapters_share_one_daily_counter(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    monkeypatch.setattr(settings, "api_football_daily_request_budget", 2)
    store = {}

    def save(key, value, ttl=0):
        store[key] = value

    monkeypatch.setattr("app.ingest.api_football.cache.get_json", lambda key: store.get(key))
    monkeypatch.setattr("app.ingest.api_football.cache.set_json", save)
    monkeypatch.setattr("app.providers.http_clients._cache", lambda: (lambda key: store.get(key), save))

    legacy_client = ApiFootballClient()
    assert legacy_client.spend() is True  # consumes one shared request

    api = ApiFootball()
    calls = []
    monkeypatch.setattr(api.http, "get", lambda path, params: calls.append(params) or {"response": [{"id": 1}]})
    assert api._get("fixtures", {"league": 39}) == [{"id": 1}]

    with pytest.raises(SourceError, match="presupuesto diario agotado"):
        api._get("fixtures", {"league": 140})
    assert len(calls) == 1
