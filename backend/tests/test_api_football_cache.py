"""API-Football request cache protects the free daily request budget."""
import tests._shims  # noqa: F401

from app.config import settings
from app.ingest.api_football import ApiFootball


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
    assert ttl_seen == [24 * 3600]


def test_api_football_cache_ttls_match_data_volatility():
    assert ApiFootball._cache_ttl("fixtures/statistics", {}) == 30 * 86400
    assert ApiFootball._cache_ttl("injuries", {}) == 6 * 3600
    assert ApiFootball._cache_ttl("fixtures", {"team": 10, "last": 10}) == 24 * 3600
    assert ApiFootball._cache_ttl("fixtures", {"from": "2026-12-28", "to": "2027-01-01"}) == 6 * 3600
