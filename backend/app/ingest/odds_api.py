"""The Odds API v4 (https://the-odds-api.com/liveapi/guides/v4/). Cuotas en decimal.

Cuota gratuita: 500 créditos/mes (1 crédito = 1 región x 1 mercado por petición). El caché y la frecuencia
del scheduler están pensados para respetarla; ajusta ODDS_REGIONS y los mercados según tu plan.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from statistics import median
from typing import Optional

from ..config import settings
from .. import cache
from .base import HttpClient, SourceError, require_source_eligibility

ODDS_PRIORITY_LEAGUES = ("nba", "epl", "la_liga", "serie_a", "bundesliga", "champions_league")

SPORT_KEYS = {
    "nfl": "americanfootball_nfl",
    "nba": "basketball_nba",
    "mlb": "baseball_mlb",
    "epl": "soccer_epl",
    "la_liga": "soccer_spain_la_liga",
    "serie_a": "soccer_italy_serie_a",
    "bundesliga": "soccer_germany_bundesliga",
    "ligue_1": "soccer_france_ligue_one",
    "champions_league": "soccer_uefa_champs_league",
}


def spend_odds_credits(cost: int) -> None:
    """Shared daily/monthly budget for every Odds API adapter and endpoint."""
    cost = max(0, int(cost))
    if not cost:
        return
    now = dt.datetime.now(dt.timezone.utc)
    month_key = f"budget:the_odds_api:{now:%Y%m}"
    day_key = f"odds_daily:the_odds_api:{now:%Y%m%d}"
    monthly_limit = max(1, int(settings.odds_monthly_credit_budget))
    daily_limit = max(1, int(settings.odds_daily_credit_budget))
    try:
        reserved = cache.reserve_budget_batch([
            (month_key, monthly_limit, 40 * 86400, cost),
            (day_key, daily_limit, 2 * 86400, cost),
        ])
    except Exception as exc:
        raise SourceError("The Odds API: no se pudo reservar el presupuesto compartido de forma segura") from exc
    if reserved is None:
        month_used = int(cache.get_json(month_key) or 0)
        day_used = int(cache.get_json(day_key) or 0)
        if month_used + cost > monthly_limit:
            raise SourceError(f"The Odds API: presupuesto mensual agotado ({month_used}+{cost}/{monthly_limit})")
        raise SourceError(f"The Odds API: presupuesto diario agotado ({day_used}+{cost}/{daily_limit})")
    # Both shared counters are reserved atomically before the provider request.
    # Failed provider calls keep their reservation rather than risking free retries.


def _parse_dt(s: str) -> dt.datetime:
    if not isinstance(s, str) or not s.strip():
        raise ValueError("market timestamp is missing or invalid")
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


class OddsApi:
    name = "the_odds_api"

    def __init__(self, source_gate=None):
        self.source_gate = source_gate
        self.http = HttpClient("https://api.the-odds-api.com/v4", min_interval=0.5)

    def authorize_source(self, category: str, endpoint: str, params: dict) -> None:
        require_source_eligibility(
            self.source_gate, provider=self, category=category,
            endpoint=endpoint, params=params,
        )

    def _need_key(self):
        if not settings.odds_api_key:
            raise SourceError("ODDS_API_KEY no configurada")

    def upcoming(self, league: str, hours: int = 72) -> list:
        """Eventos próximos con mercados h2h / spreads / totals normalizados."""
        self._need_key()
        now = dt.datetime.now(dt.timezone.utc)
        params = {
            "apiKey": settings.odds_api_key, "regions": settings.odds_regions,
            "markets": "h2h,spreads,totals", "oddsFormat": "decimal", "dateFormat": "iso",
            "commenceTimeFrom": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "commenceTimeTo": (now + dt.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        endpoint = f"/sports/{SPORT_KEYS[league]}/odds"
        self.authorize_source("odds", endpoint, {
            "league": league, "regions": settings.odds_regions,
            "markets": "h2h,spreads,totals", "hours": hours,
        })
        spend_odds_credits(3 * len(settings.odds_regions.split(",")))
        data = self.http.get(endpoint, params)
        return [self._normalize(ev) for ev in data]

    def scores(self, league: str, days: int = 3) -> list:
        """Resultados recientes (máximo 3 días hacia atrás)."""
        self._need_key()
        endpoint = f"/sports/{SPORT_KEYS[league]}/scores"
        self.authorize_source("results", endpoint, {"league": league, "daysFrom": min(days, 3)})
        spend_odds_credits(2 if days else 1)
        data = self.http.get(endpoint, {"apiKey": settings.odds_api_key, "daysFrom": min(days, 3), "dateFormat": "iso"})
        out = []
        for ev in data:
            if not ev.get("completed") or not ev.get("scores"):
                continue
            sc = {s["name"]: int(float(s["score"])) for s in ev["scores"]}
            out.append({"ext_id": ev["id"], "home": ev["home_team"], "away": ev["away_team"],
                        "kickoff": _parse_dt(ev["commence_time"]),
                        "home_score": sc.get(ev["home_team"]), "away_score": sc.get(ev["away_team"])})
        return out

    @staticmethod
    def _normalize(ev: dict) -> dict:
        home, away = ev["home_team"], ev["away_team"]
        spread_rows, h2h_rows, total_rows = [], [], []
        observations = []
        received_at = dt.datetime.now(dt.timezone.utc)
        normalizer_version = "the-odds-api-v1"
        for bookmaker in ev.get("bookmakers", []):
            bookmaker_key = bookmaker.get("key") if isinstance(bookmaker.get("key"), str) else None
            bookmaker_title = bookmaker.get("title") if isinstance(bookmaker.get("title"), str) else None
            for market in bookmaker.get("markets", []):
                key = market.get("key")
                if key not in ("spreads", "h2h", "totals"):
                    continue
                try:
                    updated = _parse_dt(market.get("last_update"))
                    if updated.tzinfo is None or updated.utcoffset() is None:
                        continue
                    updated = updated.astimezone(dt.timezone.utc)
                except (TypeError, ValueError):
                    continue

                outcomes = market.get("outcomes")
                if not isinstance(outcomes, list):
                    continue
                raw_fragment = json.dumps({"bookmaker": bookmaker, "market": market}, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
                raw_hash = hashlib.sha256(raw_fragment.encode("utf-8")).hexdigest()
                market_name = {"spreads": "spread", "h2h": "h2h", "totals": "totals"}[key]
                for outcome in outcomes:
                    if not isinstance(outcome, dict) or not isinstance(outcome.get("name"), str) or not isinstance(outcome.get("price"), (int, float)) or isinstance(outcome.get("price"), bool) or not math.isfinite(float(outcome.get("price"))) or float(outcome.get("price")) <= 1.0:
                        continue
                    point = outcome.get("point")
                    line_value = float(point) if isinstance(point, (int, float)) and not isinstance(point, bool) and math.isfinite(float(point)) else None
                    outcome_name = outcome["name"]
                    normalized_outcome = outcome_name.strip().lower().replace(" ", "_")
                    observations.append({
                        "provider": "the_odds_api",
                        "provider_event_id": str(ev.get("id", "")),
                        "bookmaker_key": bookmaker_key,
                        "bookmaker_title": bookmaker_title,
                        "market_key": market_name,
                        "period": "provider_default",
                        "outcome_key": normalized_outcome,
                        "outcome_name": outcome_name,
                        "line": line_value,
                        "odds_decimal": float(outcome["price"]),
                        "observed_at": updated,
                        "received_at": received_at,
                        "raw_payload_hash": raw_hash,
                        "normalizer_version": normalizer_version,
                    })

                named = {
                    outcome.get("name"): outcome
                    for outcome in outcomes
                    if isinstance(outcome, dict) and isinstance(outcome.get("name"), str)
                }

                def valid_price(outcome):
                    value = outcome.get("price") if isinstance(outcome, dict) else None
                    return (
                        isinstance(value, (int, float)) and not isinstance(value, bool)
                        and math.isfinite(float(value)) and float(value) > 1.0
                    )

                def valid_point(outcome):
                    value = outcome.get("point") if isinstance(outcome, dict) else None
                    return (
                        isinstance(value, (int, float)) and not isinstance(value, bool)
                        and math.isfinite(float(value))
                    )

                if key == "spreads":
                    h, a = named.get(home), named.get(away)
                    if not (valid_price(h) and valid_price(a) and valid_point(h) and valid_point(a)):
                        continue
                    home_line, away_line = float(h["point"]), float(a["point"])
                    if abs(home_line + away_line) > 1e-6:
                        continue
                    spread_rows.append((home_line, float(h["price"]), float(a["price"]), updated))
                elif key == "h2h":
                    h, a = named.get(home), named.get(away)
                    if not (valid_price(h) and valid_price(a)):
                        continue
                    draw = named.get("Draw")
                    draw_price = float(draw["price"]) if valid_price(draw) else None
                    h2h_rows.append((float(h["price"]), float(a["price"]), draw_price, updated))
                elif key == "totals":
                    over, under = named.get("Over"), named.get("Under")
                    if not (valid_price(over) and valid_price(under) and valid_point(over) and valid_point(under)):
                        continue
                    total_line = float(over["point"])
                    if abs(total_line - float(under["point"])) > 1e-6:
                        continue
                    total_rows.append((total_line, float(over["price"]), float(under["price"]), updated))

        markets: dict = {}
        if spread_rows:
            line = median(row[0] for row in spread_rows)
            same = [row for row in spread_rows if row[0] == line]
            if same:
                markets["spread"] = {
                    "line": line,
                    "price_home": _avg([row[1] for row in same]),
                    "price_away": _avg([row[2] for row in same]),
                    "best_home": max(row[0] for row in same),
                    "best_away": min(row[0] for row in same),
                    "n_books": len(same),
                    "fetched_at": min(row[3] for row in same),
                }
        if h2h_rows:
            markets["h2h"] = {
                "price_home": max(row[0] for row in h2h_rows),
                "price_away": max(row[1] for row in h2h_rows),
                "price_draw": max((row[2] for row in h2h_rows if row[2] is not None), default=None),
                "n_books": len(h2h_rows),
                "fetched_at": min(row[3] for row in h2h_rows),
            }
        if total_rows:
            line = median(row[0] for row in total_rows)
            same = [row for row in total_rows if row[0] == line]
            if same:
                markets["totals"] = {
                    "line": line,
                    "price_home": _avg([row[1] for row in same]),
                    "price_away": _avg([row[2] for row in same]),
                    "n_books": len(same),
                    "fetched_at": min(row[3] for row in same),
                }
        return {"ext_id": ev["id"], "home": home, "away": away,
                "kickoff": _parse_dt(ev["commence_time"]), "markets": markets,
                "observations": observations}


def _avg(xs: list) -> Optional[float]:
    xs = [x for x in xs if x]
    return round(sum(xs) / len(xs), 3) if xs else None
