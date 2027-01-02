"""Cliente HTTP común: límite de frecuencia por dominio, reintentos con espera y errores uniformes."""
from __future__ import annotations

import time
from typing import Any, Optional

import httpx

from ..logs import logj


class SourceError(Exception):
    """Base compatible para fallos conocidos de fuentes de datos."""

    recoverable = True


class ProviderTransportError(SourceError):
    """Fallo transitorio de red o upstream (timeout, conexión, 429 o 5xx)."""


class ProviderResponseError(SourceError):
    """Respuesta HTTP/JSON o payload externo inválido."""


class ProviderUnavailable(SourceError):
    """No existe proveedor/caché utilizable para completar la consulta."""

    recoverable = False


class ProviderConfigurationError(SourceError):
    """Configuración del proveedor inválida; no repetir ni hacer failover."""

    recoverable = False


class ProviderAdapterError(SourceError):
    """Fallo esperado explícito del adaptador; recuperable solo si se declara."""

    def __init__(self, message: str, *, recoverable: bool = False):
        super().__init__(message)
        self.recoverable = bool(recoverable)


class HttpClient:
    def __init__(self, base_url: str, headers: Optional[dict] = None, min_interval: float = 0.0,
                 timeout: float = 20.0, retries: int = 2):
        self.base_url = base_url.rstrip("/")
        self.headers = headers or {}
        self.min_interval = min_interval
        self.timeout = timeout
        self.retries = retries
        self._last = 0.0
        self.last_headers: dict = {}

    def get(self, path: str, params: Optional[dict] = None) -> Any:
        url = f"{self.base_url}/{path.lstrip('/')}"
        last_err: Optional[Exception] = None
        for attempt in range(self.retries + 1):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                r = httpx.get(url, params=params, headers=self.headers, timeout=self.timeout)
                self.last_headers = dict(r.headers)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_err = exc
                if attempt < self.retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                break

            if r.status_code == 429 or r.status_code >= 500:
                last_err = ProviderTransportError(f"HTTP {r.status_code}")
                if attempt < self.retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                break
            if r.status_code >= 400:
                raise ProviderResponseError(f"HTTP {r.status_code}: {r.text[:120]}")
            try:
                return r.json()
            except ValueError as exc:
                raise ProviderResponseError(f"invalid JSON response: {exc}") from exc

        logj("warn", "http_failed", url=url, error=str(last_err))
        raise ProviderTransportError(str(last_err)) from last_err



def require_source_eligibility(source_gate, *, provider, category: str, endpoint: str,
                              params: Optional[dict] = None, intended_use: str = "derived_data"):
    """Fail closed before any direct adapter cache, budget, or HTTP side effect."""
    if not callable(source_gate):
        raise ProviderUnavailable(f"{getattr(provider, 'name', 'provider')}: source eligibility gate is not configured")
    try:
        decision = source_gate(
            provider=provider, category=category, endpoint=endpoint,
            params=dict(params or {}), intended_use=intended_use,
        )
    except Exception as exc:  # noqa: BLE001 - policy errors fail closed
        raise ProviderUnavailable(
            f"{getattr(provider, 'name', 'provider')}: source eligibility check failed"
        ) from exc
    if getattr(decision, "eligible", False) is not True:
        reasons = getattr(decision, "reasons", ()) or ("source_not_eligible",)
        raise ProviderUnavailable(
            f"{getattr(provider, 'name', 'provider')}: source is not eligible ({'; '.join(reasons)})"
        )
    metadata = (
        getattr(decision, "source_id", None),
        getattr(decision, "catalog_version", None),
        getattr(decision, "contract_revision", None),
    )
    if not all(isinstance(value, str) and value.strip() for value in metadata):
        raise ProviderUnavailable(
            f"{getattr(provider, 'name', 'provider')}: source audit metadata is incomplete"
        )
    return decision
