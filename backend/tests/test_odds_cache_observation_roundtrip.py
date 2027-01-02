"""Cache parity tests for typed bookmaker-level odds observations."""
import datetime as dt
from types import SimpleNamespace

import tests._shims  # noqa: F401,E402

from app.providers.base import BaseProvider, NormalizedMatch, OddsObservation
from app.providers.registry import ProviderRegistry
from app.providers.odds.observation_views import build_executable_markets

UTC = dt.timezone.utc
NOW = dt.datetime.now(UTC)


def allow_source_gate(**kwargs):
    provider = kwargs["provider"]
    return SimpleNamespace(
        eligible=True, source_id=f"test-source:{provider.name}",
        catalog_version="test-catalog-v1", contract_revision="test-contract-r1",
        reasons=(),
    )


class MemoryStore:
    def __init__(self):
        self.data = {}
        self.health = {}

    def get_json(self, key):
        return self.data.get(key)

    def set_json(self, key, value, ttl=0):
        self.data[key] = value

    def mark_source(self, name, ok, detail=""):
        self.health[name] = ok


class StaticOddsProvider(BaseProvider):
    name = "static-odds"
    category = "odds"

    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    def fetch(self, **params):
        self.calls += 1
        return self.payload

    def normalize(self, raw, **params):
        return raw

    def health_check(self):
        return True


def fixture_match():
    rows = [
        OddsObservation(
            provider="test-provider", provider_event_id="event-1",
            bookmaker_key="book-a", bookmaker_title="Book A",
            market_key="h2h", period="provider_default",
            outcome_key=outcome, outcome_name=outcome.title(), line=None,
            odds_decimal=price, observed_at=NOW, received_at=NOW,
            raw_payload_hash="a" * 64, normalizer_version="test-v1",
        )
        for outcome, price in (("home", 2.1), ("draw", 3.2), ("away", 3.6))
    ]
    return NormalizedMatch(
        ext_id="event-1", league="epl", home="Home", away="Away",
        kickoff=NOW + dt.timedelta(hours=2),
        markets={"h2h": {
            "price_home": 2.1, "price_draw": 3.2, "price_away": 3.6,
            "n_books": 1, "fetched_at": NOW,
        }},
        source="static-odds", fetched_at=NOW, observations=rows,
    )


def executable_signature(match):
    return [
        (market.provider, market.provider_event_id, market.bookmaker_key,
         market.market_key, market.period, market.raw_payload_hash,
         market.normalizer_version, market.outcomes)
        for market in build_executable_markets(
            match.observations, home_name=match.home, away_name=match.away,
        )
    ]


def test_cache_hit_preserves_typed_observations_and_executable_grouping():
    store = MemoryStore()
    provider = StaticOddsProvider([fixture_match()])
    registry = ProviderRegistry(store=store, sleep=lambda _: None, source_gate=allow_source_gate)

    registry.register(provider)
    fresh = registry.call("odds", league="epl", hours=48)
    cached = registry.call("odds", league="epl", hours=48)

    assert provider.calls == 1
    assert fresh.cached is False
    assert cached.cached is True
    assert isinstance(cached.data[0], NormalizedMatch)
    assert len(cached.data[0].observations) == 3
    assert all(isinstance(row, OddsObservation) for row in cached.data[0].observations)
    assert executable_signature(cached.data[0]) == executable_signature(fresh.data[0])
    assert cached.data[0].markets == fresh.data[0].markets
    assert cached.data[0].observations == fresh.data[0].observations


def test_legacy_cached_dto_without_observations_decodes_to_empty_list():
    store = MemoryStore()
    provider = StaticOddsProvider([fixture_match()])
    registry = ProviderRegistry(store=store, sleep=lambda _: None, source_gate=allow_source_gate)
    registry.register(provider)
    registry.call("odds", league="epl", hours=48)

    key = "prov:odds:hours=48,league=epl"
    store.data[key]["data"][0].pop("observations")
    cached = registry.call("odds", league="epl", hours=48)

    assert cached.cached is True
    assert isinstance(cached.data[0], NormalizedMatch)
    assert cached.data[0].observations == []
