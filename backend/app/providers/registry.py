"""ProviderRegistry: primario -> secundario -> caché en Redis, con límite de frecuencia y logs JSON.

    registry.call("odds", league="epl", hours=48)      -> CallResult(data, provider, cached, stale)

Orden por categoría = orden de registro. Un proveedor sin clave se salta sin contar como fallo.
"""
from __future__ import annotations

import datetime as dt
import threading
import time
from dataclasses import dataclass
from typing import Any, Optional

from .. import cache as default_cache
from ..config import settings
from ..ingest.base import SourceError
from ..logs import logj
from .base import BaseProvider, NormalizedMatch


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
        dto_fields = {"ext_id", "league", "home", "away", "kickoff", "markets", "source", "fetched_at"}
        if set(decoded) == dto_fields:
            return NormalizedMatch(**decoded)
        return decoded
    if isinstance(x, list):
        return [_dec(v) for v in x]
    return x


def _response_status(category: str, data: Any) -> str:
    """Classify normalized provider output without changing the public CallResult API."""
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
    if any(not isinstance(item.markets, dict) or not item.markets for item in data):
        return "incomplete"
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


class ProviderRegistry:
    TTL = {"odds": "ttl_odds", "injuries": "ttl_injuries", "weather": "ttl_weather", "news": "ttl_news", "stats": "ttl_stats"}

    def __init__(self, store=default_cache, sleep=time.sleep):
        self.store, self._sleep = store, sleep
        self._providers: dict = {}
        self._last: dict = {}
        self._lock = threading.Lock()

    def register(self, provider: BaseProvider) -> "ProviderRegistry":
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

    def call(self, category: str, **params) -> CallResult:
        sport = params.get("sport")
        key = self._key(category, params)
        ttl = int(getattr(settings, self.TTL.get(category, "ttl_stats"), 3600))
        # La caché vigente se consulta antes de llamar al proveedor. Así el TTL
        # también limita el gasto real de API, no solo el fallback tras un error.
        hit = self.store.get_json(key)
        if hit:
            age = max(0, int(time.time() - hit["at"]))
            if age <= ttl:
                cached_data = _dec(hit["data"])
                cache_status = _response_status(category, cached_data)
                if cache_status == "ok":
                    logj("info", "provider_cache_hit", category=category, provider=hit["provider"], age_s=age, status="cache")
                    return CallResult(cached_data, hit["provider"], cached=True, stale_seconds=age)
                logj("warn", "provider_cache_rejected_unusable", category=category, provider=hit.get("provider", "unknown"), status=cache_status)
        errors = []
        for p in self.providers(category, sport):
            if not p.configured():
                continue
            t0 = time.monotonic()
            try:
                self._throttle(p)
                data = p.get(**params)
                response_status = _response_status(category, data)
                if response_status != "ok":
                    raise SourceError(f"{p.name}: respuesta {response_status} para {category}")
                ms = round((time.monotonic() - t0) * 1000)
                logj("info", "provider_ok", provider=p.name, category=category, latency_ms=ms, status="ok")
                self.store.mark_source(p.name, True, f"{ms} ms")
                self.store.set_json(key, {"provider": p.name, "at": time.time(), "data": _enc(_plain(data))}, max(ttl * 12, 24 * 3600))
                return CallResult(data, p.name)
            except Exception as e:  # noqa: BLE001  (cualquier fallo de un proveedor degrada al siguiente)
                ms = round((time.monotonic() - t0) * 1000)
                logj("error", "provider_failed", provider=p.name, category=category, latency_ms=ms, status="error", error=str(e)[:200])
                self.store.mark_source(p.name, False, str(e)[:200])
                errors.append(f"{p.name}: {e}")
        hit = self.store.get_json(key)
        if hit:
            age = max(0, int(time.time() - hit["at"]))
            if age <= ttl:
                cached_data = _dec(hit["data"])
                cache_status = _response_status(category, cached_data)
                if cache_status == "ok":
                    logj("warn", "provider_cache_used", category=category, provider=hit["provider"], age_s=age, status="cache")
                    return CallResult(cached_data, hit["provider"], cached=True, stale_seconds=age)
                logj("error", "provider_cache_rejected_unusable", category=category, provider=hit.get("provider", "unknown"), status=cache_status)
            else:
                logj("error", "provider_cache_rejected_stale", category=category, provider=hit.get("provider", "unknown"),
                     age_s=age, max_age_s=ttl, status="stale_rejected")
        raise SourceError(f"{category}: sin proveedor disponible ni caché vigente ({'; '.join(errors) or 'ninguno configurado'})")

    def health(self) -> dict:
        out = {}
        for cat, ps in self._providers.items():
            for p in ps:
                if not p.configured():
                    out[p.name] = {"category": cat, "configured": False, "ok": None}
                    continue
                try:
                    ok = bool(p.health_check())
                except Exception as e:  # noqa: BLE001
                    ok = False
                    logj("error", "health_failed", provider=p.name, error=str(e)[:200])
                out[p.name] = {"category": cat, "configured": True, "ok": ok}
        return out
