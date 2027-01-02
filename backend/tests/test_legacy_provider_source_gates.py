from types import SimpleNamespace

import pytest

from app.ingest.base import ProviderUnavailable
from app.ingest.injuries import ApiFootballInjuries
from app.ingest.news import NewsApi
from app.ingest.open_meteo import OpenMeteo


def allow(provider, category, endpoint):
    return lambda **kwargs: SimpleNamespace(
        eligible=True,
        source_id=f"{provider}:{category}:{endpoint}",
        catalog_version="test-catalog-v1",
        contract_revision="test-contract-r1",
        reasons=(),
    )


def test_news_api_denies_before_http_without_gate(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "newsapi_key", "test-key")
    api = NewsApi()
    calls = []
    api.http.get = lambda *args, **kwargs: calls.append((args, kwargs))

    with pytest.raises(ProviderUnavailable, match="gate is not configured"):
        api.headlines("Test Team")

    assert calls == []


def test_news_api_authorizes_exact_endpoint_before_http(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "newsapi_key", "test-key")
    api = NewsApi(source_gate=allow("newsapi", "news", "/everything"))
    calls = []
    api.http.get = lambda path, params: calls.append((path, params)) or {"articles": []}

    assert api.headlines("Test Team") == []
    assert calls and calls[0][0] == "everything"


def test_open_meteo_denies_geocode_before_http_without_gate():
    api = OpenMeteo()
    calls = []
    api.geo.get = lambda *args, **kwargs: calls.append((args, kwargs))

    with pytest.raises(ProviderUnavailable, match="gate is not configured"):
        api.geocode("London")

    assert calls == []


def test_open_meteo_denies_forecast_before_http_without_gate():
    import datetime as dt

    api = OpenMeteo()
    calls = []
    api.fc.get = lambda *args, **kwargs: calls.append((args, kwargs))

    with pytest.raises(ProviderUnavailable, match="gate is not configured"):
        api.forecast(51.5, -0.1, dt.datetime(2027, 1, 2, tzinfo=dt.timezone.utc))

    assert calls == []


def test_open_meteo_authorizes_exact_forecast_endpoint_before_http():
    import datetime as dt

    api = OpenMeteo(source_gate=allow("open_meteo", "weather", "/forecast"))
    calls = []
    api.fc.get = lambda path, params: calls.append((path, params)) or {
        "hourly": {
            "time": ["2027-01-02T00:00"],
            "temperature_2m": [40],
            "wind_speed_10m": [5],
            "precipitation": [0],
        }
    }

    result = api.forecast(51.5, -0.1, dt.datetime(2027, 1, 2, tzinfo=dt.timezone.utc))

    assert result == {"temp_f": 40, "wind_mph": 5, "precip_mm": 0}
    assert calls and calls[0][0] == "forecast"


def test_injury_reports_fail_closed_without_source_gate(monkeypatch):
    from app.config import settings
    from app.ingest.api_football import ApiFootball

    monkeypatch.setattr(settings, "api_football_key", "test-key")

    def unexpected_request(*args, **kwargs):
        raise AssertionError("provider request must not run without source authorization")

    monkeypatch.setattr(ApiFootball, "injuries_on", unexpected_request)
    reports = ApiFootballInjuries().fetch_reports(leagues=["epl"], days=1)

    assert len(reports) == 1
    assert reports[0]["coverage_status"] == "provider_error"
    assert reports[0]["error_code"] == "SOURCE_ERROR"
