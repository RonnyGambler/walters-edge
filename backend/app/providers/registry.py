"""ProviderRegistry: primario -> secundario -> caché en Redis, con límite de frecuencia y logs JSON.

    registry.call("odds", league="epl", hours=48)      -> CallResult(data, provider, cached, stale)

Orden por categoría = orden de registro. Un proveedor sin clave se salta sin contar como fallo.
"""
from __future__ import annotations

import datetime as dt
import math
import threading
import time
from dataclasses import dataclass
from typing import Any, Optional

from .. import cache as default_cache
from ..config import settings
from ..ingest.base import ProviderResponseError, ProviderUnavailable, SourceError
from ..logs import logj
from .base import BaseProvider, NormalizedMatch, OddsObservation


def _enc(x):
    if isinstance(x, dt.datetime):
        return {"__dt__": x.isoformat()}
    if isinstance(x, dict):
        return {k: _enc(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_enc(v) for v in x]
    return x


def _dec(x):
    if isinstance(x, dict):
        if set(x) == {"__dt__"}:
            return dt.datetime.fromisoformat(x["__dt__"])
        decoded = {k: _dec(v) for k, v in x.items()}
        observation_fields = {"provider", "provider_event_id", "bookmaker_key", "bookmaker_title", "market_key", "period", "outcome_key", "outcome_name", "line", "odds_decimal", "observed_at", "received_at", "raw_payload_hash", "normalizer_version"}
        if set(decoded) == observation_fields:
            return OddsObservation(**decoded)
        dto_fields = {"ext_id", "league", "home", "away", "kickoff", "markets", "source", "fetched_at"}
        if set(decoded) in (dto_fields, dto_fields | {"observations"}):
            decoded.setdefault("observations", [])
            return NormalizedMatch(**decoded)
        return decoded
    if isinstance(x, list):
        return [_dec(v) for v in x]
    return x


def _aware_datetime(value: Any) -> bool:
    return isinstance(value, dt.datetime) and value.tzinfo is not None and value.utcoffset() is not None


def _finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _valid_price(value: Any) -> bool:
    return _finite_number(value) and float(value) > 1.0


def _market_status(name: str, market: Any, league: str, max_age_seconds: Optional[int] = None) -> str:
    if not isinstance(market, dict):
        return "invalid"
    if name not in {"spread", "totals", "h2h"}:
        return "unsupported"
    required = {"price_home", "price_away", "n_books", "fetched_at"}
    if name in {"spread", "totals"}:
        required.add("line")
    if not required.issubset(market):
        return "incomplete"
    if not _valid_price(market["price_home"]) or not _valid_price(market["price_away"]):
        return "invalid"
    if not isinstance(market["n_books"], int) or isinstance(market["n_books"], bool) or market["n_books"] < 1:
        return "invalid"
    if name in {"spread", "totals"} and not _finite_number(market["line"]):
        return "invalid"
    if not _aware_datetime(market["fetched_at"]):
        return "invalid"
    now = dt.datetime.now(dt.timezone.utc)
    if market["fetched_at"] > now + dt.timedelta(minutes=1):
        return "invalid"
    if max_age_seconds is not None and (now - market["fetched_at"]).total_seconds() > max_age_seconds:
        return "stale"
    draw = market.get("price_draw")
    if draw is not None and not _valid_price(draw):
        return "invalid"
    if name == "h2h" and league in {"epl", "la_liga", "serie_a", "bundesliga", "ligue_1", "champions_league"} and draw is None:
        return "incomplete"
    return "ok"


def _response_status(category: str, data: Any, params: Optional[dict] = None, max_age_seconds: Optional[int] = None) -> str:
    """Validate normalized provider output without changing the public CallResult API."""
    if data is None or data == []:
        return "empty"
    if category != "odds":
        return "ok"
    if not isinstance(data, (list, tuple)):
        return "invalid"
    if not data:
        return "empty"
    if not all(isinstance(item, NormalizedMatch) for item in data):
        return "invalid"
    league = str((params or {}).get("league", "")).lower()
    now = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=1)
    for item in data:
        if not all(isinstance(value, str) and value.strip() for value in (item.ext_id, item.league, item.home, item.away)):
            return "invalid"
        if not _aware_datetime(item.kickoff):
            return "invalid"
        if not _aware_datetime(item.fetched_at) or item.fetched_at > now:
            return "invalid"
        if not isinstance(item.markets, dict) or not item.markets:
            return "incomplete"
        if not isinstance(item.observations, list):
            return "invalid"
        for observation in item.observations:
            if not isinstance(observation, OddsObservation):
                return "invalid"
            required_text = (observation.provider, observation.provider_event_id, observation.market_key,
                             observation.period, observation.outcome_key, observation.outcome_name,
                             observation.raw_payload_hash, observation.normalizer_version)
            if not all(isinstance(value, str) and value.strip() for value in required_text):
                return "invalid"
            if observation.bookmaker_key is not None and (not isinstance(observation.bookmaker_key, str) or not observation.bookmaker_key.strip()):
                return "invalid"
            if observation.bookmaker_title is not None and not isinstance(observation.bookmaker_title, str):
                return "invalid"
            if not _valid_price(observation.odds_decimal):
                return "invalid"
            if not _aware_datetime(observation.observed_at) or not _aware_datetime(observation.received_at):
                return "invalid"
            if observation.observed_at > now or observation.received_at > now:
                return "invalid"
            if observation.line is not None and not _finite_number(observation.line):
                return "invalid"
        for name, market in item.markets.items():
            status = _market_status(str(name), market, league or item.league.lower(), max_age_seconds)
            if status != "ok":
                return status
    return "ok"


def _plain(r):
    """Objetos con to_dict (NormalizedMatch) se guardan como dict."""
    if isinstance(r, list):
        return [_plain(i) for i in r]
    return r.to_dict() if hasattr(r, "to_dict") else r


@dataclass
class CallResult:
    data: Any
    provider: str
    cached: bool = False
    stale_seconds: Optional[int] = None
    source_id: Optional[str] = None
    catalog_version: Optional[str] = None
    contract_revision: Optional[str] = None


@dataclass(frozen=True)
class _SourceAuthorization:
    eligible: bool
    source_id: Optional[str] = None
    catalog_version: Optional[str] = None
    contract_revision: Optional[str] = None
    reasons: tuple = ()


class ProviderRegistry:
    TTL = {"odds": "ttl_odds", "injuries": "ttl_injuries", "weather": "ttl_weather", "news": "ttl_news", "stats": "ttl_stats"}

    def __init__(self, store=default_cache, sleep=time.sleep, source_gate=None, health_gate=None):
        self.store, self._sleep = store, sleep
        # No configured gate means deny all source data. Test doubles and approved
        # deployments must inject an explicit resolver; absence never grants access.
        self.source_gate = source_gate
        # Health endpoints are separate external calls and require their own opt-in.
        self.health_gate = health_gate
        self._providers: dict = {}
        self._last: dict = {}
        self._lock = threading.Lock()

    def register(self, provider: BaseProvider) -> "ProviderRegistry":
        # Propagate the exact same policy seam to nested legacy clients. Each
        # adapter still resolves its own endpoint before cache/budget/HTTP.
        provider.source_gate = self.source_gate
        self._providers.setdefault(provider.category, []).append(provider)
        return self

    def providers(self, category: str, sport: Optional[str] = None) -> list:
        return [p for p in self._providers.get(category, []) if not sport or not p.sports or sport in p.sports]

    # ---- límite de frecuencia por proveedor
    def _throttle(self, p: BaseProvider) -> None:
        gap = 1.0 / max(p.rps, 0.01)
        with self._lock:
            wait = gap - (time.monotonic() - self._last.get(p.name, 0.0))
            self._last[p.name] = time.monotonic() + max(wait, 0)
        if wait > 0:
            self._sleep(wait)

    def _key(self, category: str, params: dict) -> str:
        return f"prov:{category}:" + ",".join(f"{k}={params[k]}" for k in sorted(params))

    def _authorize(self, provider: BaseProvider, category: str, params: dict,
                   intended_use: str = "derived_data") -> _SourceAuthorization:
        if not callable(self.source_gate):
            return _SourceAuthorization(False, reasons=("source_gate_not_configured",))
        try:
            endpoint_resolver = getattr(provider, "endpoint_for", None)
            endpoint = endpoint_resolver(category=category, params=dict(params)) if callable(endpoint_resolver) else None
            gate_args = {
                "provider": provider, "category": category,
                "params": dict(params), "intended_use": intended_use,
            }
            if endpoint is not None:
                gate_args["endpoint"] = endpoint
            decision = self.source_gate(**gate_args)
        except Exception as exc:  # noqa: BLE001 - policy errors fail closed
            logj("error", "provider_source_gate_error", provider=provider.name,
                 category=category, error=str(exc)[:200])
            return _SourceAuthorization(False, reasons=("source_gate_error",))
        if getattr(decision, "eligible", False) is not True:
            return _SourceAuthorization(
                False, reasons=tuple(getattr(decision, "reasons", ()) or ("source_not_eligible",))
            )
        source_id = getattr(decision, "source_id", None)
        catalog_version = getattr(decision, "catalog_version", None)
        contract_revision = getattr(decision, "contract_revision", None)
        if not all(isinstance(value, str) and value.strip()
                   for value in (source_id, catalog_version, contract_revision)):
            return _SourceAuthorization(False, reasons=("source_audit_metadata_missing",))
        return _SourceAuthorization(True, source_id, catalog_version, contract_revision, ())

    @staticmethod
    def _cache_matches_authorization(hit: dict, authorization: _SourceAuthorization) -> bool:
        return (
            hit.get("source_id") == authorization.source_id
            and hit.get("catalog_version") == authorization.catalog_version
            and hit.get("contract_revision") == authorization.contract_revision
        )

    def call(self, category: str, **params) -> CallResult:
        sport = params.get("sport")
        key = self._key(category, params)
        ttl = int(getattr(settings, self.TTL.get(category, "ttl_stats"), 3600))

        # Resolve policy for every registered provider before looking at cache.
        # This also ensures revoked/changed source contracts cannot leak cached data.
        providers = self.providers(category, sport)
        authorizations = {
            id(p): self._authorize(p, category, params, "derived_data")
            for p in providers
        }

        hit = self.store.get_json(key) if any(item.eligible for item in authorizations.values()) else None
        if hit:
            age = max(0, int(time.time() - hit.get("at", 0)))
            cached_provider = hit.get("provider")
            cached_source = next((p for p in providers if p.name == cached_provider), None)
            cached_auth = authorizations.get(id(cached_source)) if cached_source is not None else None
            if cached_auth is None or not cached_auth.eligible:
                logj("warn", "provider_cache_rejected_ineligible_source", category=category,
                     provider=cached_provider or "unknown",
                     reasons=(cached_auth.reasons if cached_auth else ("provider_not_registered",)))
            elif not self._cache_matches_authorization(hit, cached_auth):
                logj("warn", "provider_cache_rejected_source_revision", category=category,
                     provider=cached_provider, status="source_provenance_mismatch")
            elif age <= ttl:
                cached_data = _dec(hit["data"])
                cache_status = _response_status(category, cached_data, params, ttl)
                if cache_status == "ok":
                    logj("info", "provider_cache_hit", category=category, provider=cached_provider,
                         age_s=age, status="cache")
                    return CallResult(cached_data, cached_provider, cached=True, stale_seconds=age,
                                      source_id=cached_auth.source_id,
                                      catalog_version=cached_auth.catalog_version,
                                      contract_revision=cached_auth.contract_revision)
                logj("warn", "provider_cache_rejected_unusable", category=category,
                     provider=cached_provider, status=cache_status)

        errors = []
        for p in providers:
            authorization = authorizations[id(p)]
            if not authorization.eligible:
                logj("warn", "provider_source_ineligible", provider=p.name, category=category,
                     reasons=authorization.reasons)
                continue
            if not p.configured():
                continue
            t0 = time.monotonic()
            try:
                self._throttle(p)
                data = p.get(**params)
                response_status = _response_status(category, data, params, ttl)
                if response_status != "ok":
                    raise ProviderResponseError(f"{p.name}: respuesta {response_status} para {category}")
            except SourceError as e:
                if not getattr(e, "recoverable", True):
                    raise
                ms = round((time.monotonic() - t0) * 1000)
                logj("error", "provider_failed", provider=p.name, category=category, latency_ms=ms,
                     status="error", error=str(e)[:200])
                self.store.mark_source(p.name, False, str(e)[:200])
                errors.append(f"{p.name}: {e}")
                continue

            # Infrastructure failures propagate; they are not grounds to call another source.
            ms = round((time.monotonic() - t0) * 1000)
            logj("info", "provider_ok", provider=p.name, category=category, latency_ms=ms, status="ok",
                 source_id=authorization.source_id, catalog_version=authorization.catalog_version,
                 contract_revision=authorization.contract_revision)
            self.store.mark_source(p.name, True, f"{ms} ms")
            self.store.set_json(key, {
                "provider": p.name, "at": time.time(), "data": _enc(_plain(data)),
                "source_id": authorization.source_id,
                "catalog_version": authorization.catalog_version,
                "contract_revision": authorization.contract_revision,
            }, max(ttl * 12, 24 * 3600))
            return CallResult(data, p.name, source_id=authorization.source_id,
                              catalog_version=authorization.catalog_version,
                              contract_revision=authorization.contract_revision)

        raise ProviderUnavailable(
            f"{category}: sin fuente elegible ni caché vigente ({'; '.join(errors) or 'ninguna fuente autorizada/configurada'})"
        )

    def health(self) -> dict:
        out = {}
        for cat, ps in self._providers.items():
            for p in ps:
                if not p.configured():
                    out[p.name] = {"category": cat, "configured": False, "ok": None}
                    continue
                # A health probe is still a provider request. It is disabled unless
                # an independent policy explicitly authorizes that exact probe.
                if not callable(self.health_gate):
                    out[p.name] = {"category": cat, "configured": True, "ok": None,
                                   "eligible": False, "reason": "health_gate_not_configured"}
                    continue
                try:
                    allowed = bool(self.health_gate(provider=p, category=cat))
                except Exception as exc:  # noqa: BLE001
                    allowed = False
                    logj("error", "provider_health_gate_error", provider=p.name, error=str(exc)[:200])
                if not allowed:
                    out[p.name] = {"category": cat, "configured": True, "ok": None,
                                   "eligible": False, "reason": "health_probe_not_authorized"}
                    continue
                try:
                    ok = bool(p.health_check())
                except Exception as e:  # noqa: BLE001
                    ok = False
                    logj("error", "health_failed", provider=p.name, error=str(e)[:200])
                out[p.name] = {"category": cat, "configured": True, "ok": ok, "eligible": True}
        return out
