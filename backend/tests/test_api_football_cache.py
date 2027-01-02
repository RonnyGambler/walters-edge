"""API-Football request cache protects the free daily request budget."""
import datetime as dt

import pytest
from types import SimpleNamespace
import tests._shims  # noqa: F401

from app.config import settings
from app.ingest.api_football import ApiFootball
from app.ingest.base import SourceError
from app.providers.http_clients import ApiFootballClient


def _allow_test_source(**kwargs):
    return SimpleNamespace(
        eligible=True, source_id="test-api-football-source",
        catalog_version="test-catalog-v1", contract_revision="test-contract-r1",
        reasons=(),
    )


@pytest.fixture(autouse=True)
def _explicit_source_gate_for_adapter_tests(monkeypatch):
    original = ApiFootball.__init__
    def construct(self, source_gate=None, source_name=None):
        return original(self, source_gate=source_gate or _allow_test_source, source_name=source_name)
    monkeypatch.setattr(ApiFootball, "__init__", construct)


@pytest.fixture(autouse=True)
def _default_atomic_budget_reservation(monkeypatch):
    monkeypatch.setattr("app.ingest.api_football.cache.reserve_daily_budget",
                        lambda key, limit, ttl: 1)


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
    # Only the response cache is written here; budget accounting is atomic/shared.
    assert ttl_seen == [24 * 3600]


def test_api_football_cache_ttls_match_data_volatility():
    assert ApiFootball._cache_ttl("fixtures/statistics", {}) == 30 * 86400
    assert ApiFootball._cache_ttl("injuries", {}) == 6 * 3600
    assert ApiFootball._cache_ttl("fixtures", {"team": 10, "last": 10}) == 24 * 3600
    assert ApiFootball._cache_ttl("fixtures", {"from": "2026-12-28", "to": "2027-01-01"}) == 6 * 3600


def test_api_football_daily_budget_blocks_new_uncached_requests(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    monkeypatch.setattr(settings, "api_football_daily_request_budget", 1)
    store = {}
    count = {"used": 0}

    def reserve(key, limit, ttl):
        if count["used"] >= limit:
            return None
        count["used"] += 1
        return count["used"]

    monkeypatch.setattr("app.ingest.api_football.cache.get_json", lambda key: store.get(key))
    monkeypatch.setattr("app.ingest.api_football.cache.set_json", lambda key, value, ttl: store.__setitem__(key, value))
    monkeypatch.setattr("app.ingest.api_football.cache.reserve_daily_budget", reserve)
    api = ApiFootball()
    calls = []
    monkeypatch.setattr(api.http, "get", lambda path, params: calls.append(params) or {"response": [{"id": 1}]})

    assert api._get("fixtures", {"league": 39}) == [{"id": 1}]
    with pytest.raises(SourceError, match="presupuesto diario agotado"):
        api._get("fixtures", {"league": 140})
    assert len(calls) == 1


def test_both_api_football_adapters_share_one_atomic_daily_counter(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    monkeypatch.setattr(settings, "api_football_daily_request_budget", 2)
    store = {}
    count = {"used": 0}

    def reserve(key, limit, ttl):
        if count["used"] >= limit:
            return None
        count["used"] += 1
        return count["used"]

    monkeypatch.setattr("app.ingest.api_football.cache.get_json", lambda key: store.get(key))
    monkeypatch.setattr("app.ingest.api_football.cache.set_json", lambda key, value, ttl: store.__setitem__(key, value))
    monkeypatch.setattr("app.ingest.api_football.cache.reserve_daily_budget", reserve)
    monkeypatch.setattr("app.cache.reserve_daily_budget", reserve)

    legacy_client = ApiFootballClient()
    assert legacy_client.spend() is True

    api = ApiFootball()
    calls = []
    monkeypatch.setattr(api.http, "get", lambda path, params: calls.append(params) or {"response": [{"id": 1}]})
    assert api._get("fixtures", {"league": 39}) == [{"id": 1}]

    with pytest.raises(SourceError, match="presupuesto diario agotado"):
        api._get("fixtures", {"league": 140})
    assert len(calls) == 1


def test_zero_api_football_budget_setting_still_reserves_one_request(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    monkeypatch.setattr(settings, "api_football_daily_request_budget", 0)
    monkeypatch.setattr("app.ingest.api_football.cache.get_json", lambda key: None)
    monkeypatch.setattr("app.ingest.api_football.cache.set_json", lambda *args: None)
    limits = []
    monkeypatch.setattr(
        "app.ingest.api_football.cache.reserve_daily_budget",
        lambda key, limit, ttl: limits.append(limit) or 1,
    )
    api = ApiFootball()
    monkeypatch.setattr(api.http, "get", lambda path, params: {"response": []})
    api._get("fixtures", {"league": 39})
    api._get_page("fixtures", {"league": 39, "page": 1})
    assert limits == [1, 1]


def test_api_football_budget_backend_failure_blocks_provider_call(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    monkeypatch.setattr(settings, "api_football_daily_request_budget", 1)
    monkeypatch.setattr("app.ingest.api_football.cache.get_json", lambda key: None)
    monkeypatch.setattr("app.ingest.api_football.cache.reserve_daily_budget",
                        lambda *args: (_ for _ in ()).throw(ConnectionError("counter unavailable")))
    api = ApiFootball()
    calls = []
    monkeypatch.setattr(api.http, "get", lambda *args: calls.append(args) or {"response": []})
    with pytest.raises(SourceError, match="petición bloqueada"):
        api._get("fixtures", {"league": 39})
    assert calls == []


def _api_fixture(fixture_id):
    return {
        "fixture": {
            "id": fixture_id, "date": "2026-08-01T15:00:00+00:00",
            "venue": {"city": "London"}, "status": {"short": "FT"},
        },
        "teams": {
            "home": {"name": "Home", "id": 1},
            "away": {"name": "Away", "id": 2},
        },
        "goals": {"home": 2, "away": 1},
    }


def test_fixtures_between_reads_every_page_and_accepts_explicit_season(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    store = {}
    monkeypatch.setattr("app.ingest.api_football.cache.get_json", lambda key: store.get(key))
    monkeypatch.setattr("app.ingest.api_football.cache.set_json",
                        lambda key, value, ttl: store.__setitem__(key, value))
    api = ApiFootball()
    calls = []

    def get(path, params):
        calls.append((path, params.copy()))
        page = params["page"]
        return {
            "paging": {"current": page, "total": 2},
            "response": [_api_fixture(100 + page)],
        }

    monkeypatch.setattr(api.http, "get", get)
    rows = api.fixtures_between(
        "epl", dt.date(2025, 8, 1), dt.date(2026, 5, 31), season=2025
    )
    assert [row["fixture_id"] for row in rows] == [101, 102]
    assert [call[1]["page"] for call in calls] == [1, 2]
    assert all(call[1]["season"] == 2025 for call in calls)
    assert all(call[1]["league"] == 39 for call in calls)


def test_fixtures_between_fails_closed_without_pagination_metadata(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    monkeypatch.setattr("app.ingest.api_football.cache.get_json", lambda key: None)
    monkeypatch.setattr("app.ingest.api_football.cache.set_json", lambda *args: None)
    api = ApiFootball()
    monkeypatch.setattr(api.http, "get", lambda *args: {"response": [_api_fixture(1)]})
    with pytest.raises(SourceError, match="paginación ausente"):
        api.fixtures_between("epl", dt.date(2025, 8, 1), dt.date(2026, 5, 31), season=2025)


def test_fixtures_between_rejects_duplicate_fixture_ids_across_pages(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    store = {}
    monkeypatch.setattr("app.ingest.api_football.cache.get_json", lambda key: store.get(key))
    monkeypatch.setattr("app.ingest.api_football.cache.set_json",
                        lambda key, value, ttl: store.__setitem__(key, value))
    api = ApiFootball()
    monkeypatch.setattr(api.http, "get", lambda path, params: {
        "paging": {"current": params["page"], "total": 2},
        "response": [_api_fixture(101)],
    })
    with pytest.raises(SourceError, match="página repetida|duplicados"):
        api.fixtures_between("epl", dt.date(2025, 8, 1), dt.date(2026, 5, 31), season=2025)


def test_fixture_page_iterator_can_resume_from_checkpoint(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    store = {}
    monkeypatch.setattr("app.ingest.api_football.cache.get_json", lambda key: store.get(key))
    monkeypatch.setattr("app.ingest.api_football.cache.set_json",
                        lambda key, value, ttl: store.__setitem__(key, value))
    api = ApiFootball()
    calls = []

    def get(path, params):
        calls.append(params["page"])
        return {
            "paging": {"current": params["page"], "total": 2},
            "response": [_api_fixture(100 + params["page"])],
        }

    monkeypatch.setattr(api.http, "get", get)
    pages = list(api.iter_fixture_pages(
        "epl", dt.date(2025, 8, 1), dt.date(2026, 5, 31),
        season=2025, start_page=2, expected_total_pages=2,
    ))
    assert calls == [2]
    assert pages == [(2, 2, [api._fixture(_api_fixture(102))])]


def test_fixture_page_iterator_requires_total_when_resuming(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "test-key")
    api = ApiFootball()
    with pytest.raises(ValueError, match="expected_total_pages"):
        list(api.iter_fixture_pages(
            "epl", dt.date(2025, 8, 1), dt.date(2026, 5, 31),
            season=2025, start_page=2,
        ))

def test_injuries_on_preserves_provider_player_and_team_ids(monkeypatch):
    api = ApiFootball()
    monkeypatch.setattr(api, "_get", lambda path, params: [{
        "team": {"id": 39, "name": "Example FC"},
        "player": {"id": 8123, "name": "Example Player", "type": "Missing Fixture", "reason": "Knee"},
    }])
    rows = api.injuries_on("epl", dt.date(2026, 12, 30))
    assert rows == [{
        "team_api_id": 39,
        "player_api_id": 8123,
        "fixture_api_id": None,
        "league_api_id": 39,
        "season": 2026,
        "query_date": "2026-12-30",
        "team": "Example FC",
        "player": "Example Player",
        "type": "Missing Fixture",
        "reason": "Knee",
    }]


@pytest.mark.parametrize("player_id", [None, 0, -1, True, "8123"])
def test_injuries_on_rejects_invalid_provider_player_id(monkeypatch, player_id):
    api = ApiFootball()
    monkeypatch.setattr(api, "_get", lambda path, params: [{
        "team": {"id": 39, "name": "Example FC"},
        "player": {"id": player_id, "name": "Example Player"},
    }])
    with pytest.raises(SourceError, match="invalid provider team/player ID"):
        api.injuries_on("epl", dt.date(2026, 12, 30))


def test_injuries_on_rejects_missing_provider_identity(monkeypatch):
    api = ApiFootball()
    monkeypatch.setattr(api, "_get", lambda path, params: [{
        "team": {"id": 39, "name": "Example FC"},
        "player": {"name": "Example Player"},
    }])
    with pytest.raises(SourceError, match="invalid provider team/player ID"):
        api.injuries_on("epl", dt.date(2026, 12, 30))

def test_injuries_on_rejects_invalid_provider_fixture_id(monkeypatch):
    api = ApiFootball()
    monkeypatch.setattr(api, "_get", lambda path, params: [{
        "fixture": {"id": True},
        "team": {"id": 39, "name": "Example FC"},
        "player": {"id": 8123, "name": "Example Player"},
    }])
    with pytest.raises(SourceError, match="invalid provider fixture ID"):
        api.injuries_on("epl", dt.date(2026, 12, 30))
