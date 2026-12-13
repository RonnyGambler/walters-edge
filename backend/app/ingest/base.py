"""Cliente HTTP común: límite de frecuencia por dominio, reintentos con espera y errores uniformes."""
from __future__ import annotations

import time
from typing import Any, Optional

import httpx

from ..logs import logj


class SourceError(Exception):
    """Una fuente de datos no respondió o devolvió algo inválido."""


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
                if r.status_code == 429 or r.status_code >= 500:
                    raise SourceError(f"HTTP {r.status_code}")
                if r.status_code >= 400:
                    raise SourceError(f"HTTP {r.status_code}: {r.text[:120]}")
                return r.json()
            except SourceError as e:
                last_err = e
                if "HTTP 4" in str(e) and "HTTP 429" not in str(e):
                    break                                   # un 4xx no mejora reintentando
            except Exception as e:  # noqa: BLE001
                last_err = e
            time.sleep(1.5 * (attempt + 1))
        logj("warn", "http_failed", url=url, error=str(last_err))
        raise SourceError(str(last_err))
