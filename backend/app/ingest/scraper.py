"""Scraper de titulares con Playwright.

Respetar robots.txt y los Términos de Servicio de cada sitio. Para uso comercial, obtener licencias de APIs
oficiales. No scrapear ESPN ni sitios que prohíban expresamente el acceso automatizado.

Decisiones de diseño:
  * Solo se visitan las URLs que TÚ pones en SCRAPE_TARGETS (medios locales cuyos términos lo permitan).
  * Se consulta robots.txt antes de cada dominio y se respeta (si prohíbe, se omite).
  * Máximo 1 petición cada 2 s por dominio, con un User-Agent que se identifica.
  * SCRAPE_PROXY_URL sirve para enrutar por un país concreto (p. ej. contenido con restricción regional);
    no hay rotación de IPs ni suplantación de huellas TLS para saltarse bloqueos: si un sitio te bloquea, se omite.
  * Si algo falla, devuelve lista vacía y el ajuste de noticias queda en 0.
"""
from __future__ import annotations

import json
import time
import urllib.robotparser
from urllib.parse import urlparse

from ..config import settings
from ..logs import logj
from .base import ProviderUnavailable, require_source_eligibility

_last_hit: dict = {}
_robots: dict = {}


class _ScrapeSource:
    name = "scrape_targets"


_SCRAPE_SOURCE = _ScrapeSource()


def _allowed(url: str) -> bool:
    host = urlparse(url)
    base = f"{host.scheme}://{host.netloc}"
    rp = _robots.get(base)
    if rp is None:
        rp = urllib.robotparser.RobotFileParser()
        rp.set_url(base + "/robots.txt")
        try:
            rp.read()
        except Exception:  # noqa: BLE001
            return False                       # sin robots.txt legible: por prudencia no se visita
        _robots[base] = rp
    return rp.can_fetch(settings.scrape_user_agent, url)


def _throttle(url: str) -> None:
    dom = urlparse(url).netloc
    wait = 2.0 - (time.monotonic() - _last_hit.get(dom, 0))
    if wait > 0:
        time.sleep(wait)
    _last_hit[dom] = time.monotonic()


def scrape_headlines(team_name: str, *, source_gate=None) -> list:
    if not settings.scrape_enabled:
        return []
    try:
        targets = json.loads(settings.scrape_targets or "{}").get(team_name, [])
    except json.JSONDecodeError:
        logj("error", "scrape_targets_invalid")
        return []
    if not isinstance(targets, list) or not targets:
        return []

    # Authorize every exact target before robots.txt, browser startup, or page I/O.
    authorized_targets = []
    for url in targets:
        if not isinstance(url, str):
            logj("warn", "scrape_skipped_invalid_target")
            continue
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            logj("warn", "scrape_skipped_invalid_target", url=url[:200])
            continue
        try:
            require_source_eligibility(
                source_gate, provider=_SCRAPE_SOURCE, category="news",
                endpoint=url, params={"team": team_name, "host": parsed.netloc},
            )
        except ProviderUnavailable as exc:
            logj("info", "scrape_skipped_ineligible_source", host=parsed.netloc,
                 reason=str(exc)[:160])
            continue
        if _allowed(url):
            authorized_targets.append(url)
        else:
            logj("info", "scrape_skipped_robots", url=url)

    if not authorized_targets:
        return []
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        logj("warn", "playwright_not_installed")
        return []
    out: list = []
    with sync_playwright() as p:
        launch = {"headless": True}
        if settings.scrape_proxy_url:
            launch["proxy"] = {"server": settings.scrape_proxy_url}
        browser = p.chromium.launch(**launch)
        ctx = browser.new_context(user_agent=settings.scrape_user_agent)
        for url in authorized_targets:
            _throttle(url)
            page = ctx.new_page()
            try:
                page.goto(url, timeout=20000, wait_until="domcontentloaded")
                for el in page.query_selector_all("h1, h2, h3, article a"):
                    t = (el.inner_text() or "").strip()
                    if 20 < len(t) < 200:
                        out.append({"title": t, "url": url, "source": urlparse(url).netloc})
            except Exception as e:  # noqa: BLE001
                logj("warn", "scrape_failed", url=url, error=str(e))
            finally:
                page.close()
        browser.close()
    return out[:30]
