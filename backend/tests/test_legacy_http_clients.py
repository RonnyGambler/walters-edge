"""Typed failure contract for legacy API-Football HTTP client (no network or credits)."""
import asyncio
import datetime as dt
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import tests._shims  # noqa: F401

from app.engine.competition_resolver import resolve
from app.engine.pipeline import Data
from app.ingest.base import (
    ProviderConfigurationError,
    ProviderResponseError,
    ProviderTransportError,
    ProviderUnavailable,
)
from app.providers.http_clients import ApiFootballClient, OpenMeteoClient, TheOddsApiClient


def allow_test_source(**kwargs):
    return SimpleNamespace(
        eligible=True,
        source_id=f"test-source:{kwargs['provider'].name}",
        catalog_version="test-catalog-v1",
        contract_revision="test-contract-r1",
        reasons=(),
    )


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.headers = {}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeAsyncClient:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = 0

    async def get(self, *args, **kwargs):
        self.calls += 1
        if self.error:
            raise self.error
        return self.response


class ApiFootballTypedClientTests(unittest.TestCase):
    def make_client(self, response=None, *, error=None, key="test-key", cache=None, budget=True):
        store = cache if cache is not None else {}
        def get_cache(k):
            return store.get(k)
        def set_cache(k, value, ttl=0):
            store[k] = value
        http = FakeAsyncClient(response=response, error=error)
        client = ApiFootballClient(cache=(get_cache, set_cache), client=http, key=key, source_gate=allow_test_source)
        client.spend = lambda **kwargs: budget
        return client, http, store

    def test_valid_empty_fixture_list_is_not_a_provider_failure(self):
        client, http, _ = self.make_client(FakeResponse(payload={"response": []}))
        result = asyncio.run(client.fixtures("2027-01-01"))
        self.assertEqual(result["data"], [])
        self.assertEqual(http.calls, 1)

    def test_missing_key_is_configuration_error_without_request(self):
        client, http, _ = self.make_client(key="")
        with self.assertRaises(ProviderConfigurationError):
            asyncio.run(client.fixtures("2027-01-01"))
        self.assertEqual(http.calls, 0)

    def test_exhausted_budget_is_unavailable_not_empty(self):
        client, http, _ = self.make_client(budget=False)
        with self.assertRaises(ProviderUnavailable):
            asyncio.run(client.fixtures("2027-01-01"))
        self.assertEqual(http.calls, 0)

    def test_transport_error_is_typed(self):
        import httpx
        request = httpx.Request("GET", "https://example.invalid/fixtures")
        client, http, _ = self.make_client(error=httpx.ConnectError("offline", request=request))
        with self.assertRaises(ProviderTransportError):
            asyncio.run(client.fixtures("2027-01-01"))
        self.assertEqual(http.calls, 1)

    def test_http_429_is_transport_error(self):
        client, _, _ = self.make_client(FakeResponse(status_code=429, text="rate limited"))
        with self.assertRaises(ProviderTransportError):
            asyncio.run(client.fixtures("2027-01-01"))

    def test_http_401_is_configuration_error(self):
        client, _, _ = self.make_client(FakeResponse(status_code=401, text="unauthorized"))
        with self.assertRaises(ProviderConfigurationError):
            asyncio.run(client.fixtures("2027-01-01"))

    def test_invalid_json_is_response_error(self):
        client, _, _ = self.make_client(FakeResponse(payload=ValueError("bad json")))
        with self.assertRaises(ProviderResponseError):
            asyncio.run(client.fixtures("2027-01-01"))

    def test_api_error_payload_is_response_error(self):
        client, _, _ = self.make_client(FakeResponse(payload={"errors": {"token": "invalid"}}))
        with self.assertRaises(ProviderResponseError):
            asyncio.run(client.fixtures("2027-01-01"))

    def test_missing_response_list_is_response_error(self):
        client, _, _ = self.make_client(FakeResponse(payload={"response": None}))
        with self.assertRaises(ProviderResponseError):
            asyncio.run(client.fixtures("2027-01-01"))

    def test_cache_write_failure_propagates(self):
        def broken_set(*args, **kwargs):
            raise RuntimeError("cache write failed")
        http = FakeAsyncClient(response=FakeResponse(payload={"response": []}))
        client = ApiFootballClient(cache=(lambda key: None, broken_set), client=http, key="test-key", source_gate=allow_test_source)
        client.spend = lambda **kwargs: True
        with self.assertRaisesRegex(RuntimeError, "cache write failed"):
            asyncio.run(client.fixtures("2027-01-01"))

    def test_competition_resolver_does_not_cache_provider_failure_as_negative(self):
        writes = []
        def fail_fetch(path, params):
            raise ProviderUnavailable("API-Football unavailable")
        with self.assertRaises(ProviderUnavailable):
            resolve("fa_cup", fail_fetch, cache_set=lambda *args: writes.append(args))
        self.assertEqual(writes, [])

    def test_soccer_sync_propagates_api_football_unavailability(self):
        class BrokenApiFootball:
            async def fixtures(self, day):
                raise ProviderUnavailable("fixture source unavailable")
        class NoopClient:
            pass
        class FakeDb:
            pass

        with patch("app.engine.competition_resolver.resolve_all", return_value={}):
            data = Data(FakeDb(), clients={
                "af": BrokenApiFootball(), "od": NoopClient(), "om": NoopClient(),
            })
            with self.assertRaisesRegex(ProviderUnavailable, "fixture source unavailable"):
                data._soc_sync("2027-01-01")

    def make_odds_client(self, response=None, *, error=None, key="test-key", budget=True, cache=None):
        store = cache if cache is not None else {}
        http = FakeAsyncClient(response=response, error=error)
        client = TheOddsApiClient(
            cache=(lambda k: store.get(k), lambda k, v, ttl=0: store.__setitem__(k, v)),
            client=http,
            key=key,
            source_gate=allow_test_source,
        )
        client.spend = lambda **kwargs: budget
        return client, http, store

    def test_odds_sports_empty_catalog_is_valid(self):
        client, http, _ = self.make_odds_client(FakeResponse(payload=[]))
        result = asyncio.run(client.sports())
        self.assertEqual(result["data"], [])
        self.assertEqual(http.calls, 1)

    def test_odds_sports_missing_key_is_configuration_error(self):
        client, http, _ = self.make_odds_client(key="")
        with self.assertRaises(ProviderConfigurationError):
            asyncio.run(client.sports())
        self.assertEqual(http.calls, 0)

    def test_odds_sports_transport_failure_is_typed(self):
        import httpx
        request = httpx.Request("GET", "https://example.invalid/sports")
        client, http, _ = self.make_odds_client(error=httpx.ConnectError("offline", request=request))
        with self.assertRaises(ProviderTransportError):
            asyncio.run(client.sports())
        self.assertEqual(http.calls, 1)

    def test_odds_sports_rejected_credentials_are_configuration_error(self):
        client, _, _ = self.make_odds_client(FakeResponse(status_code=403, text="forbidden"))
        with self.assertRaises(ProviderConfigurationError):
            asyncio.run(client.sports())

    def test_odds_sports_invalid_json_is_response_error(self):
        client, _, _ = self.make_odds_client(FakeResponse(payload=ValueError("bad json")))
        with self.assertRaises(ProviderResponseError):
            asyncio.run(client.sports())

    def test_odds_sports_invalid_catalog_shape_is_response_error(self):
        client, _, _ = self.make_odds_client(FakeResponse(payload={"sports": []}))
        with self.assertRaises(ProviderResponseError):
            asyncio.run(client.sports())

    def test_odds_sports_budget_exhaustion_is_unavailable(self):
        client, http, _ = self.make_odds_client(budget=False)
        with self.assertRaises(ProviderUnavailable):
            asyncio.run(client.sports())
        self.assertEqual(http.calls, 0)

    def test_competition_event_discovery_propagates_odds_catalog_failure(self):
        class BrokenOdds:
            async def sports(self):
                raise ProviderUnavailable("odds catalog unavailable")
        class NoopClient:
            pass
        data = Data(object(), clients={"af": NoopClient(), "od": BrokenOdds(), "om": NoopClient()})
        with self.assertRaisesRegex(ProviderUnavailable, "odds catalog unavailable"):
            data._events({"lg": "fa_cup", "sport": "SOC", "comp": "fa_cup"})



class OpenMeteoTypedClientTests(unittest.TestCase):
    def make_client(self, response=None, *, error=None, cache=None):
        store = cache if cache is not None else {}
        http = FakeAsyncClient(response=response, error=error)
        client = OpenMeteoClient(
            cache=(lambda k: store.get(k), lambda k, v, ttl=0: store.__setitem__(k, v)),
            client=http,
            source_gate=allow_test_source,
        )
        return client, http, store

    def test_geocode_empty_results_are_valid_missing_context(self):
        client, http, _ = self.make_client(FakeResponse(payload={"results": []}))
        self.assertIsNone(asyncio.run(client.geocode("No Such Place")))
        self.assertEqual(http.calls, 1)

    def test_geocode_missing_results_field_is_valid_empty(self):
        client, http, _ = self.make_client(FakeResponse(payload={}))
        self.assertIsNone(asyncio.run(client.geocode("No Such Place")))
        self.assertEqual(http.calls, 1)

    def test_geocode_invalid_shape_is_typed_response_error(self):
        client, _, _ = self.make_client(FakeResponse(payload={"results": {}}))
        with self.assertRaises(ProviderResponseError):
            asyncio.run(client.geocode("London"))

    def test_geocode_transport_failure_is_typed(self):
        import httpx
        request = httpx.Request("GET", "https://example.invalid/search")
        client, http, _ = self.make_client(error=httpx.ConnectError("offline", request=request))
        with self.assertRaises(ProviderTransportError):
            asyncio.run(client.geocode("London"))
        self.assertEqual(http.calls, 1)

    def test_forecast_missing_temperature_is_not_zero(self):
        payload = {"hourly": {
            "temperature_2m": [None] * 24,
            "wind_speed_10m": [4.0] * 24,
            "precipitation": [0.0] * 24,
        }}
        client, _, _ = self.make_client(FakeResponse(payload=payload))
        when = dt.datetime(2027, 1, 1, 12, tzinfo=dt.timezone.utc)
        self.assertIsNone(asyncio.run(client.at(51.5, -0.1, when)))

    def test_weather_pipeline_degrades_typed_source_failure_to_missing(self):
        class BrokenWeather:
            async def geocode(self, city):
                raise ProviderTransportError("weather offline")
        class NoopClient:
            pass
        data = Data(object(), clients={"af": NoopClient(), "od": NoopClient(), "om": BrokenWeather()})
        self.assertIsNone(data.weather({"city": "London", "kickoff": dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc)}))

    def test_weather_pipeline_does_not_hide_unexpected_bugs(self):
        class BrokenWeather:
            async def geocode(self, city):
                raise RuntimeError("adapter bug")
        class NoopClient:
            pass
        data = Data(object(), clients={"af": NoopClient(), "od": NoopClient(), "om": BrokenWeather()})
        with self.assertRaisesRegex(RuntimeError, "adapter bug"):
            data.weather({"city": "London", "kickoff": dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc)})


if __name__ == "__main__":
    unittest.main()
