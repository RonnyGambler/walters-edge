"""All The Odds API adapters must share one daily and monthly credit budget."""
import asyncio
import datetime as dt
import pytest
from types import SimpleNamespace
import tests._shims  # noqa: F401

from app.config import settings
from app.ingest.base import SourceError
from app.ingest.odds_api import spend_odds_credits
from app.providers.http_clients import TheOddsApiClient


def allow_test_source(**kwargs):
    return SimpleNamespace(
        eligible=True, source_id="test-odds-source", catalog_version="test-v1",
        contract_revision="test-r1", reasons=(),
    )


def test_odds_api_adapters_share_monthly_and_daily_counters(monkeypatch):
    monkeypatch.setattr(settings, "odds_daily_credit_budget", 16)
    monkeypatch.setattr(settings, "odds_monthly_credit_budget", 450)
    store = {}
    def reserve_batch(budgets):
        if any(store.get(key, 0) + amount > limit for key, limit, ttl, amount in budgets):
            return None
        counts = []
        for key, limit, ttl, amount in budgets:
            store[key] = store.get(key, 0) + amount
            counts.append(store[key])
        return counts
    monkeypatch.setattr("app.ingest.odds_api.cache.reserve_budget_batch", reserve_batch)

    spend_odds_credits(6)  # pipeline legacy: 3 markets x 2 regions
    client = TheOddsApiClient()
    assert client.spend(path="/sports/basketball_nba/odds", params={"markets": "spreads", "regions": "us"})
    spend_odds_credits(2)  # scores?daysFrom=3

    month_key = next(k for k in store if k.startswith("budget:the_odds_api:"))
    day_key = next(k for k in store if k.startswith("odds_daily:the_odds_api:"))
    assert store[month_key] == 9
    assert store[day_key] == 9


def test_free_sports_catalog_does_not_spend_credits():
    client = TheOddsApiClient()
    assert client.spend(path="/sports", params={}) is True


def test_odds_api_daily_budget_blocks_overspend(monkeypatch):
    monkeypatch.setattr(settings, "odds_daily_credit_budget", 5)
    monkeypatch.setattr(settings, "odds_monthly_credit_budget", 450)
    store = {}
    monkeypatch.setattr("app.ingest.odds_api.cache.get_json", lambda key: store.get(key))
    monkeypatch.setattr("app.ingest.odds_api.cache.set_json", lambda key, value, ttl: store.__setitem__(key, value))
    with pytest.raises(SourceError, match="presupuesto diario agotado"):
        spend_odds_credits(6)
    assert store == {}


def test_active_odds_client_preserves_oldest_bookmaker_update(monkeypatch):
    client = TheOddsApiClient(key="test-key")
    payload = [{
        "id": "event-client-timestamp",
        "home_team": "Home",
        "away_team": "Away",
        "commence_time": "2026-12-29T01:00:00Z",
        "bookmakers": [
            {"markets": [{
                "key": "spreads",
                "last_update": "2026-12-28T12:10:00Z",
                "outcomes": [
                    {"name": "Home", "point": -3.5, "price": 1.91},
                    {"name": "Away", "point": 3.5, "price": 1.91},
                ],
            }]},
            {"markets": [{
                "key": "spreads",
                "last_update": "2026-12-28T12:05:00Z",
                "outcomes": [
                    {"name": "Home", "point": -3.5, "price": 1.90},
                    {"name": "Away", "point": 3.5, "price": 1.92},
                ],
            }]},
        ],
    }]

    async def fake_get(path, params, kind, url=None):
        return payload

    monkeypatch.setattr(client, "get", fake_get)
    result = asyncio.run(client.spreads("basketball_nba", "us"))
    assert result["data"][0]["fetched_at"] == dt.datetime(2026, 12, 28, 12, 5, tzinfo=dt.timezone.utc)


def test_provider_cache_key_never_contains_api_secret():
    cache_store = {}

    class Response:
        status_code = 200
        def json(self):
            return [{"key": "sport"}]

    class FakeHttp:
        async def get(self, *args, **kwargs):
            return Response()

    client = TheOddsApiClient(
        cache=(lambda key: cache_store.get(key), lambda key, value, ttl=0: cache_store.__setitem__(key, value)),
        client=FakeHttp(),
        key="api-secret-value",
        source_gate=allow_test_source,
    )
    result = asyncio.run(client.get("/sports", {"apiKey": "api-secret-value"}, "sports"))
    assert result == [{"key": "sport"}]
    assert cache_store
    assert all("api-secret-value" not in key for key in cache_store)



def test_legacy_odds_client_rejects_untrusted_or_unpaired_spreads(monkeypatch):
    client = TheOddsApiClient(key="test-key")
    payload = [{
        "id": "event-legacy", "home_team": "Home", "away_team": "Away",
        "commence_time": "2026-12-30T20:00:00Z",
        "bookmakers": [
            {"markets": [{"key": "spreads", "outcomes": [
                {"name": "Home", "point": -3.5, "price": 1.91},
                {"name": "Away", "point": 3.5, "price": 1.91},
            ]}]},
        ],
    }]

    async def fake_get(path, params, kind, url=None):
        return payload

    monkeypatch.setattr(client, "get", fake_get)
    result = asyncio.run(client.spreads("basketball_nba", "us"))
    assert result["data"] == []
    assert result["data_completeness"] is False
