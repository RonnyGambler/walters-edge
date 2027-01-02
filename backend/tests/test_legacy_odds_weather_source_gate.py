from types import SimpleNamespace

import pytest

from app import cache
from app.config import settings
from app.ingest.base import ProviderUnavailable
from app.ingest.odds_api import OddsApi
from app.ingest.open_meteo import OpenMeteo
from app.providers.odds.the_odds_api import TheOddsApi
from app.providers.weather.open_meteo import OpenMeteoProvider


def gate_record(calls, eligible=True):
    def gate(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            eligible=eligible,
            source_id="source-test",
            catalog_version="catalog-test",
            contract_revision="revision-test",
            reasons=() if eligible else ("rights_unknown",),
        )
    return gate


def test_legacy_odds_api_denies_before_credit_reservation_or_http(monkeypatch):
    monkeypatch.setattr(settings, "odds_api_key", "test-key")
    credits, http = [], []
    monkeypatch.setattr("app.ingest.odds_api.spend_odds_credits", lambda cost: credits.append(cost))
    api = OddsApi()
    api.http.get = lambda *args, **kwargs: http.append((args, kwargs))

    with pytest.raises(ProviderUnavailable, match="gate is not configured"):
        api.upcoming("nba")

    assert credits == []
    assert http == []


def test_legacy_odds_api_authorizes_exact_scope_without_exposing_key(monkeypatch):
    monkeypatch.setattr(settings, "odds_api_key", "private-test-key")
    calls, credits, http = [], [], []
    monkeypatch.setattr("app.ingest.odds_api.spend_odds_credits", lambda cost: credits.append(cost))
    api = OddsApi(source_gate=gate_record(calls))
    api.http.get = lambda *args, **kwargs: http.append((args, kwargs)) or []

    assert api.upcoming("nba", hours=24) == []
    assert calls[0]["category"] == "odds"
    assert calls[0]["endpoint"] == "/sports/basketball_nba/odds"
    assert "private-test-key" not in repr(calls[0]["params"])
    assert credits and http


def test_legacy_odds_scores_gate_precedes_credit_reservation(monkeypatch):
    monkeypatch.setattr(settings, "odds_api_key", "test-key")
    credits = []
    monkeypatch.setattr("app.ingest.odds_api.spend_odds_credits", lambda cost: credits.append(cost))
    api = OddsApi()

    with pytest.raises(ProviderUnavailable):
        api.scores("nba")

    assert credits == []


def test_open_meteo_denies_before_geocode_or_forecast_http():
    api = OpenMeteo()
    geo_calls, forecast_calls = [], []
    api.geo.get = lambda *args, **kwargs: geo_calls.append((args, kwargs))
    api.fc.get = lambda *args, **kwargs: forecast_calls.append((args, kwargs))

    with pytest.raises(ProviderUnavailable, match="gate is not configured"):
        api.geocode("London")

    assert geo_calls == []
    assert forecast_calls == []


def test_open_meteo_gate_receives_endpoint_and_nonsecret_params():
    calls, http = [], []
    api = OpenMeteo(source_gate=gate_record(calls))
    api.geo.get = lambda *args, **kwargs: http.append((args, kwargs)) or {"results": []}

    assert api.geocode("London") is None
    assert calls[0]["category"] == "weather"
    assert calls[0]["endpoint"] == "/search"
    assert calls[0]["params"]["name"] == "London"
    assert http


def test_odds_provider_gates_active_sports_cache_before_read(monkeypatch):
    calls, cache_reads, http = [], [], []
    monkeypatch.setattr(settings, "odds_api_key", "test-key")
    monkeypatch.setattr(cache, "get_json", lambda key: cache_reads.append(key))
    provider = TheOddsApi()
    provider.source_gate = gate_record(calls, eligible=False)
    provider.api.http.get = lambda *args, **kwargs: http.append((args, kwargs))

    with pytest.raises(ProviderUnavailable):
        provider.fetch("nba")

    assert calls[0]["endpoint"] == "/sports/basketball_nba/odds"
    assert cache_reads == []
    assert http == []


def test_odds_and_weather_providers_expose_exact_registry_endpoints():
    assert TheOddsApi().endpoint_for(category="odds", params={"league": "nba"}) == "/sports/basketball_nba/odds"
    assert OpenMeteoProvider().endpoint_for(category="weather", params={}) == "/forecast"
