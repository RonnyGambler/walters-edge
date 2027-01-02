"""Tests del Top 5 y del fallback de proveedores (sin red, sin Redis, sin BD)."""
import datetime as dt
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import tests._shims  # noqa: F401,E402  (no-op si los paquetes reales están instalados)

from app.engine.top5 import Candidate, Top5Selector, confidence, units_for      # noqa: E402
from app.ingest.base import (HttpClient, SourceError, ProviderTransportError, ProviderResponseError, ProviderUnavailable, ProviderConfigurationError)  # noqa: E402
import app.engine.pipeline as pipeline  # noqa: E402
from app.providers.base import BaseProvider, NormalizedMatch, OddsObservation  # noqa: E402
from app.providers.registry import ProviderRegistry, _dec
from app.config.settings import settings                              # noqa: E402

NOW = dt.datetime.now(dt.timezone.utc)


def cand(i, sport="nfl", league="nfl", market="spread", delta=4.0, edge=6.0, **kw):
    d = dict(match_id=i, sport=sport, league=league, home=f"H{i}", away=f"A{i}", kickoff=NOW + dt.timedelta(hours=5),
             market=market, market_label="x", odds=1.9, model_prob=.6, implied_prob=.5, edge_pct=edge, delta=delta,
             reasoning="r", n_books=8, missing=[], required=4, delta_history=[1, 2, 3], consistency=1.0, age_minutes=10)
    d.update(kw)
    return Candidate(**d)


class MemStore:
    def __init__(self):
        self.d, self.status = {}, {}

    def get_json(self, k):
        return self.d.get(k)

    def set_json(self, k, v, ttl=0):
        self.d[k] = v

    def mark_source(self, n, ok, detail=""):
        self.status[n] = ok


class Fake(BaseProvider):
    def __init__(self, name, fail=False, data=None):
        self.name, self.category, self.fail = name, "odds", fail
        self.data = data if data is not None else [NormalizedMatch(
            ext_id=name, league="x", home="Home", away="Away", kickoff=NOW,
            markets={"spread": {"line": -1.5, "price_home": 1.9, "price_away": 1.9, "n_books": 2, "fetched_at": NOW}},
            source=name, fetched_at=NOW,
        )]
        self.calls = 0

    def fetch(self, **_):
        self.calls += 1
        if self.fail:
            raise SourceError("HTTP 429")
        return self.data

    def normalize(self, raw, **_):
        return raw

    def health_check(self):
        return not self.fail


class RegistryTests(unittest.TestCase):
    @staticmethod
    def allow_source(provider, category, params, intended_use):
        return SimpleNamespace(
            eligible=True,
            source_id=f"test-source:{provider.name}",
            catalog_version="test-catalog-v1",
            contract_revision="test-contract-r1",
            reasons=(),
        )

    def reg(self, *ps, store=None, source_gate=None, health_gate=None):
        r = ProviderRegistry(
            store=store or MemStore(), sleep=lambda s: None,
            source_gate=source_gate or self.allow_source, health_gate=health_gate,
        )
        for p in ps:
            r.register(p)
        return r

    def test_primary_ok(self):
        self.assertEqual(self.reg(Fake("a"), Fake("b")).call("odds", league="x").provider, "a")

    def test_missing_source_gate_denies_before_provider_call(self):
        provider = Fake("blocked")
        registry = ProviderRegistry(store=MemStore(), sleep=lambda s: None)
        registry.register(provider)
        with self.assertRaises(ProviderUnavailable):
            registry.call("odds", league="x")
        self.assertEqual(provider.calls, 0)

    def test_ineligible_source_denies_before_provider_call(self):
        provider = Fake("blocked")
        deny = lambda **kwargs: SimpleNamespace(eligible=False, reasons=("license_not_cleared",))
        with self.assertRaises(ProviderUnavailable):
            self.reg(provider, source_gate=deny).call("odds", league="x")
        self.assertEqual(provider.calls, 0)

    def test_ineligible_source_cannot_read_and_return_cached_data(self):
        store = MemStore()
        provider = Fake("cached")
        self.reg(provider, store=store).call("odds", league="x")
        deny = lambda **kwargs: SimpleNamespace(eligible=False, reasons=("source_revoked",))
        with self.assertRaises(ProviderUnavailable):
            self.reg(Fake("cached", fail=True), store=store, source_gate=deny).call("odds", league="x")
        self.assertEqual(store.d["prov:odds:league=x"]["source_id"], "test-source:cached")

    def test_cache_contract_revision_change_forces_refetch(self):
        store = MemStore()
        first = self.reg(Fake("same"), store=store).call("odds", league="x")
        self.assertEqual(first.contract_revision, "test-contract-r1")

        def revised(provider, category, params, intended_use):
            return SimpleNamespace(
                eligible=True, source_id="test-source:same",
                catalog_version="test-catalog-v2", contract_revision="test-contract-r2",
                reasons=(),
            )

        second = self.reg(Fake("same"), store=store, source_gate=revised).call("odds", league="x")
        self.assertFalse(second.cached)
        self.assertEqual(second.contract_revision, "test-contract-r2")
        self.assertEqual(store.d["prov:odds:league=x"]["catalog_version"], "test-catalog-v2")

    def test_health_probe_is_not_called_without_explicit_health_gate(self):
        provider = Fake("health")
        result = self.reg(provider).health()
        self.assertIsNone(result["health"]["ok"])
        self.assertFalse(result["health"]["eligible"])

    def test_health_probe_requires_explicit_authorization(self):
        provider = Fake("health")
        result = self.reg(provider, health_gate=lambda **kwargs: False).health()
        self.assertIsNone(result["health"]["ok"])
        self.assertEqual(provider.calls, 0)

    def test_registry_cache_write_failure_propagates_without_calling_secondary(self):
        class BrokenCacheStore(MemStore):
            def set_json(self, k, v, ttl=0):
                raise RuntimeError("registry cache unavailable")

        primary, secondary = Fake("primary"), Fake("secondary")
        registry = self.reg(primary, secondary, store=BrokenCacheStore())
        with self.assertRaisesRegex(RuntimeError, "registry cache unavailable"):
            registry.call("odds", league="x")
        self.assertEqual(primary.calls, 1)
        self.assertEqual(secondary.calls, 0)

    def test_registry_health_write_failure_propagates_without_calling_secondary(self):
        class BrokenHealthStore(MemStore):
            def mark_source(self, name, ok, detail=""):
                if ok:
                    raise RuntimeError("provider health store unavailable")
                super().mark_source(name, ok, detail)

        primary, secondary = Fake("primary"), Fake("secondary")
        registry = self.reg(primary, secondary, store=BrokenHealthStore())
        with self.assertRaisesRegex(RuntimeError, "provider health store unavailable"):
            registry.call("odds", league="x")
        self.assertEqual(primary.calls, 1)
        self.assertEqual(secondary.calls, 0)

    def test_secondary_when_primary_fails(self):
        r = self.reg(Fake("a", fail=True), Fake("b")).call("odds", league="x")
        self.assertEqual((r.provider, r.cached), ("b", False))

    def test_fresh_cache_prevents_provider_request(self):
        st = MemStore()
        provider = Fake("a")
        r = self.reg(provider, store=st)
        r.call("odds", league="x", hours=48)
        self.assertEqual(provider.calls, 1)
        r.call("odds", league="x", hours=48)
        self.assertEqual(provider.calls, 1)

    def test_cache_when_all_fail_and_datetime_roundtrip(self):
        st = MemStore()
        self.reg(Fake("a"), store=st).call("odds", league="x")                 # llena la caché
        r = self.reg(Fake("a", fail=True), Fake("b", fail=True), store=st).call("odds", league="x")
        self.assertTrue(r.cached)
        self.assertIsInstance(r.data[0], NormalizedMatch)
        self.assertEqual(r.data[0].kickoff, NOW)

    def test_stale_cache_older_than_category_ttl_is_rejected(self):
        st = MemStore()
        key = "prov:odds:hours=48,league=x"
        st.d[key] = {"provider": "a", "at": 1000, "data": [{"v": "stale"}]}
        r = self.reg(Fake("a", fail=True), Fake("b", fail=True), store=st)
        with patch("app.providers.registry.time.time", return_value=1000 + settings.ttl_odds + 1):
            with self.assertRaises(SourceError):
                r.call("odds", league="x", hours=48)

    def test_cache_within_category_ttl_is_allowed(self):
        st = MemStore()
        key = "prov:odds:hours=48,league=x"
        st.d[key] = {
            "provider": "a", "at": 1000, "source_id": "test-source:a",
            "catalog_version": "test-catalog-v1", "contract_revision": "test-contract-r1",
            "data": [{
            "ext_id": "a", "league": "x", "home": "Home", "away": "Away",
            "kickoff": {"__dt__": NOW.isoformat()},
            "markets": {"spread": {"line": -1.5, "price_home": 1.9, "price_away": 1.9, "n_books": 2, "fetched_at": {"__dt__": NOW.isoformat()}}},
            "source": "a", "fetched_at": {"__dt__": NOW.isoformat()},
        }]}
        }
        r = self.reg(Fake("a", fail=True), Fake("b", fail=True), store=st)
        with patch("app.providers.registry.time.time", return_value=1000 + settings.ttl_odds - 1):
            result = r.call("odds", league="x", hours=48)
        self.assertTrue(result.cached)
        self.assertIsInstance(result.data[0], NormalizedMatch)
        self.assertEqual(result.data[0].source, "a")
        self.assertEqual(result.stale_seconds, settings.ttl_odds - 1)

    def test_empty_primary_falls_back_to_secondary(self):
        empty = Fake("empty", data=[])
        secondary = Fake("secondary")
        result = self.reg(empty, secondary).call("odds", league="x")
        self.assertEqual(result.provider, "secondary")
        self.assertEqual(empty.calls, 1)
        self.assertEqual(secondary.calls, 1)

    def test_incomplete_primary_falls_back_and_is_not_cached(self):
        incomplete = NormalizedMatch(
            ext_id="event", league="x", home="Home", away="Away", kickoff=NOW,
            markets={}, source="incomplete", fetched_at=NOW,
        )
        primary = Fake("primary", data=[incomplete])
        secondary = Fake("secondary")
        store = MemStore()
        result = self.reg(primary, secondary, store=store).call("odds", league="x")
        self.assertEqual(result.provider, "secondary")
        self.assertEqual(primary.calls, 1)
        self.assertEqual(secondary.calls, 1)
        self.assertEqual(store.status["primary"], False)
        self.assertEqual(store.d["prov:odds:league=x"]["provider"], "secondary")

    def test_fresh_incomplete_cache_is_rejected(self):
        store = MemStore()
        key = "prov:odds:league=x"
        store.d[key] = {
            "provider": "old", "at": 1000,
            "data": [{"ext_id": "event", "league": "x", "home": "H", "away": "A",
                      "kickoff": {"__dt__": NOW.isoformat()}, "markets": {},
                      "source": "old", "fetched_at": {"__dt__": NOW.isoformat()}}],
        }
        secondary = Fake("secondary")
        with patch("app.providers.registry.time.time", return_value=1001):
            result = self.reg(secondary, store=store).call("odds", league="x")
        self.assertEqual(result.provider, "secondary")
        self.assertFalse(result.cached)

    def test_invalid_decimal_prices_fall_back(self):
        for bad_price in (1.0, 0, -2, float("nan"), float("inf"), True, "2.1"):
            with self.subTest(price=bad_price):
                bad = NormalizedMatch(
                    ext_id="bad", league="nba", home="Home", away="Away", kickoff=NOW,
                    markets={"spread": {"line": -1.5, "price_home": bad_price, "price_away": 1.9,
                                        "n_books": 1, "fetched_at": NOW}},
                    source="bad", fetched_at=NOW,
                )
                primary, secondary = Fake("bad", data=[bad]), Fake("good")
                result = self.reg(primary, secondary).call("odds", league="nba")
                self.assertEqual(result.provider, "good")

    def test_future_market_timestamp_is_rejected(self):
        future = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)
        bad = NormalizedMatch(
            ext_id="future", league="nba", home="Home", away="Away", kickoff=NOW,
            markets={"spread": {"line": -1.5, "price_home": 1.9, "price_away": 1.9,
                                "n_books": 1, "fetched_at": future}},
            source="future", fetched_at=NOW,
        )
        result = self.reg(Fake("future", data=[bad]), Fake("good")).call("odds", league="nba")
        self.assertEqual(result.provider, "good")

    def test_stale_market_quote_falls_back(self):
        stale = NOW - dt.timedelta(seconds=settings.ttl_odds + 10)
        bad = NormalizedMatch(
            ext_id="stale", league="nba", home="Home", away="Away", kickoff=NOW,
            markets={"spread": {"line": -1.5, "price_home": 1.9, "price_away": 1.9,
                                "n_books": 1, "fetched_at": stale}},
            source="stale", fetched_at=NOW,
        )
        result = self.reg(Fake("stale", data=[bad]), Fake("good")).call("odds", league="nba")
        self.assertEqual(result.provider, "good")

    def test_soccer_h2h_requires_draw_price(self):
        incomplete = NormalizedMatch(
            ext_id="soccer", league="epl", home="Home", away="Away", kickoff=NOW,
            markets={"h2h": {"price_home": 1.9, "price_away": 2.0, "price_draw": None,
                             "n_books": 2, "fetched_at": NOW}},
            source="incomplete", fetched_at=NOW,
        )
        result = self.reg(Fake("incomplete", data=[incomplete]), Fake("good")).call("odds", league="epl")
        self.assertEqual(result.provider, "good")

    def test_observations_roundtrip_through_cache(self):
        observation = OddsObservation(
            provider="the_odds_api", provider_event_id="event-1", bookmaker_key="book-a",
            bookmaker_title="Book A", market_key="h2h", period="full_game",
            outcome_key="home", outcome_name="Home", line=None, odds_decimal=1.91,
            observed_at=NOW, received_at=NOW, raw_payload_hash="a" * 64,
            normalizer_version="the-odds-api-v1",
        )
        match = NormalizedMatch(
            ext_id="event-1", league="epl", home="Home", away="Away", kickoff=NOW,
            markets={"h2h": {"price_home": 1.91, "price_away": 2.1, "price_draw": 3.2, "n_books": 1, "fetched_at": NOW}},
            source="the_odds_api", fetched_at=NOW, observations=[observation],
        )
        store = MemStore()
        self.reg(Fake("first", data=[match]), store=store).call("odds", league="epl")
        cached = self.reg(Fake("offline", fail=True), store=store).call("odds", league="epl")
        self.assertTrue(cached.cached)
        self.assertEqual(cached.data[0].observations, [observation])
        self.assertIsInstance(cached.data[0].observations[0], OddsObservation)

    def test_legacy_cached_dto_without_observations_decodes(self):
        legacy = {
            "ext_id": "legacy", "league": "nba", "home": "Home", "away": "Away",
            "kickoff": NOW.isoformat(),
            "markets": {"spread": {"line": -1.5, "price_home": 1.9, "price_away": 1.9, "n_books": 1, "fetched_at": NOW.isoformat()}},
            "source": "legacy", "fetched_at": NOW.isoformat(),
        }
        decoded = _dec(legacy)
        self.assertIsInstance(decoded, NormalizedMatch)
        self.assertEqual(decoded.observations, [])

    def test_future_observation_is_rejected(self):
        future = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)
        observation = OddsObservation(
            provider="the_odds_api", provider_event_id="event-1", bookmaker_key="book-a",
            bookmaker_title="Book A", market_key="h2h", period="provider_default",
            outcome_key="home", outcome_name="Home", line=None, odds_decimal=1.9,
            observed_at=future, received_at=NOW, raw_payload_hash="b" * 64,
            normalizer_version="the-odds-api-v1",
        )
        match = NormalizedMatch(
            ext_id="event-1", league="nba", home="Home", away="Away", kickoff=NOW,
            markets={"h2h": {"price_home": 1.9, "price_away": 2.0, "n_books": 1, "fetched_at": NOW}},
            source="bad", fetched_at=NOW, observations=[observation],
        )
        result = self.reg(Fake("bad", data=[match]), Fake("good")).call("odds", league="nba")
        self.assertEqual(result.provider, "good")

    def test_error_without_cache(self):
        with self.assertRaises(SourceError):
            self.reg(Fake("a", fail=True)).call("odds", league="x")

    def test_unconfigured_provider_is_skipped(self):
        class NoKey(Fake):
            env_key = "rotowire_key"
        self.assertEqual(self.reg(NoKey("a"), Fake("b")).call("odds", league="x").provider, "b")


    def test_typed_transport_error_falls_back(self):
        class TransportFailure(Fake):
            def fetch(self, **_):
                self.calls += 1
                raise ProviderTransportError("upstream timeout")

        primary, secondary = TransportFailure("primary"), Fake("secondary")
        result = self.reg(primary, secondary).call("odds", league="x")
        self.assertEqual(result.provider, "secondary")
        self.assertEqual((primary.calls, secondary.calls), (1, 1))

    def test_typed_response_error_falls_back(self):
        class InvalidResponse(Fake):
            def fetch(self, **_):
                self.calls += 1
                raise ProviderResponseError("invalid JSON payload")

        primary, secondary = InvalidResponse("primary"), Fake("secondary")
        self.assertEqual(self.reg(primary, secondary).call("odds", league="x").provider, "secondary")
        self.assertEqual(secondary.calls, 1)

    def test_unexpected_normalizer_bug_propagates_without_fallback(self):
        class BrokenNormalizer(Fake):
            def normalize(self, raw, **_):
                raise RuntimeError("normalizer regression")

        primary, secondary = BrokenNormalizer("primary"), Fake("secondary")
        with self.assertRaisesRegex(RuntimeError, "normalizer regression"):
            self.reg(primary, secondary).call("odds", league="x")
        self.assertEqual(secondary.calls, 0)

    def test_configuration_error_is_not_retried(self):
        class BadConfiguration(Fake):
            def fetch(self, **_):
                self.calls += 1
                raise ProviderConfigurationError("invalid provider route")

        primary, secondary = BadConfiguration("primary"), Fake("secondary")
        with self.assertRaises(ProviderConfigurationError):
            self.reg(primary, secondary).call("odds", league="x")
        self.assertEqual((primary.calls, secondary.calls), (1, 0))

    def test_no_provider_returns_typed_unavailable_error(self):
        with self.assertRaises(ProviderUnavailable):
            self.reg().call("odds", league="x")

    def test_source_error_catches_all_typed_subclasses(self):
        for error in (
            ProviderTransportError("transport"),
            ProviderResponseError("response"),
            ProviderUnavailable("unavailable"),
            ProviderConfigurationError("configuration"),
        ):
            with self.subTest(error=type(error).__name__):
                self.assertIsInstance(error, SourceError)


    def test_http_client_maps_server_errors_to_transport_error(self):
        class Response:
            status_code = 503
            headers = {}
            text = "upstream unavailable"

        with patch("app.ingest.base.httpx.get", return_value=Response()):
            client = HttpClient("https://example.invalid", retries=0)
            with self.assertRaises(ProviderTransportError):
                client.get("/test")

    def test_http_client_maps_invalid_json_to_response_error(self):
        class Response:
            status_code = 200
            headers = {}

            def json(self):
                raise ValueError("malformed JSON")

        with patch("app.ingest.base.httpx.get", return_value=Response()):
            client = HttpClient("https://example.invalid", retries=0)
            with self.assertRaises(ProviderResponseError):
                client.get("/test")

    def test_run_pipeline_propagates_provider_unavailable(self):
        class FixtureData:
            def fixtures(self, day, sport):
                return [{"id": 7, "sport": sport}]

        with patch("app.engine.pipeline.process", side_effect=ProviderUnavailable("odds unavailable")):
            with self.assertRaisesRegex(ProviderUnavailable, "odds unavailable"):
                pipeline.run_pipeline("2027-01-02", "SOC", data=FixtureData(), params={})


class Top5Tests(unittest.TestCase):
    def sel(self, cs, **k):
        return Top5Selector().select(cs, now=NOW, **k)

    def test_units(self):
        self.assertEqual([units_for(x) for x in (3.0, 5.4, 5.5, 7.0, 9.0, 11.0, 13.0, 15.0, 40.0)], [0, 0, 0.5, 1.0, 1.5, 2.0, 0, 0, 0])

    def test_filters(self):
        cs = [cand(1, delta=-1), cand(2, edge=2.0), cand(3, missing=["lesiones"]), cand(4, delta_history=[], n_books=0, consistency=0.0, age_minutes=900)]
        r = self.sel(cs)
        self.assertEqual(r.picks, [])
        self.assertIn("lesiones", " ".join(r.warnings))

    def test_diversification_rules(self):
        cs = [cand(1, "nfl", "nfl", "spread", 6), cand(2, "nfl", "nfl", "totals", 5), cand(3, "nba", "nba", "spread", 4),
              cand(4, "soccer", "epl", "totals", 4), cand(5, "soccer", "la_liga", "totals", 3.5),
              cand(6, "soccer", "serie_a", "h2h", 3), cand(7, "mlb", "mlb", "h2h", 3)]
        p = self.sel(cs).picks
        self.assertLessEqual(len(p), 5)
        for key in ("sport", "league", "market_key"):
            counts = {}
            for x in p:
                counts[x[key]] = counts.get(x[key], 0) + 1
            self.assertLessEqual(max(counts.values()), {"sport": 2, "league": 1, "market_key": 2}[key])

    def test_third_pick_same_sport_is_flagged(self):
        cs = [cand(i, "soccer", f"l{i}", ["spread", "h2h", "totals"][i % 3], 4.0 - i * 0.1) for i in range(1, 7)]
        r = self.sel(cs)
        self.assertTrue(any(x["warning"] for x in r.picks) or len(r.picks) < 5)
        self.assertLessEqual(sum(x["sport"] == "soccer" for x in r.picks), 3)

    def test_ranking_and_fields(self):
        r = self.sel([cand(1, delta=3.0, edge=8.0), cand(2, "nba", "nba", "h2h", 6.0, edge=9.5)])
        self.assertEqual([x["rank"] for x in r.picks], [1, 2])
        self.assertEqual(r.picks[0]["units"], 1.5)
        for f in ("match_id", "sport", "league", "home", "away", "kickoff", "market", "odds", "model_probability",
                  "implied_probability", "edge_pct", "delta", "units", "confidence", "reasoning", "sources", "evidence"):
            self.assertIn(f, r.picks[0])

    def test_window_36h(self):
        c = cand(1, kickoff=NOW + dt.timedelta(hours=40))
        self.assertEqual(self.sel([c]).picks, [])

    def test_low_delta_only_as_filler(self):
        r = self.sel([cand(1, delta=1.0)])
        self.assertEqual(r.picks[0]["warning"], "baja confianza (delta < 1.5)")
        self.assertEqual(r.picks[0]["units"], 0.5)

    def test_fewer_than_five_has_warning(self):
        self.assertTrue(self.sel([cand(1)]).warnings)

    def test_confidence_range(self):
        self.assertGreater(confidence(cand(1))["score"], 90)


if __name__ == "__main__":
    unittest.main()
