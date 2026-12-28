"""All The Odds API adapters must share one daily and monthly credit budget."""
import pytest
import tests._shims  # noqa: F401

from app.config import settings
from app.ingest.base import SourceError
from app.ingest.odds_api import spend_odds_credits
from app.providers.http_clients import TheOddsApiClient


def test_odds_api_adapters_share_monthly_and_daily_counters(monkeypatch):
    monkeypatch.setattr(settings, "odds_daily_credit_budget", 16)
    monkeypatch.setattr(settings, "odds_monthly_credit_budget", 450)
    store = {}
    monkeypatch.setattr("app.ingest.odds_api.cache.get_json", lambda key: store.get(key))
    monkeypatch.setattr("app.ingest.odds_api.cache.set_json", lambda key, value, ttl: store.__setitem__(key, value))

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
