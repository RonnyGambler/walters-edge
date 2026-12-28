"""The Odds API v4 (https://the-odds-api.com/liveapi/guides/v4/). Cuotas en decimal.

Cuota gratuita: 500 créditos/mes (1 crédito = 1 región x 1 mercado por petición). El caché y la frecuencia
del scheduler están pensados para respetarla; ajusta ODDS_REGIONS y los mercados según tu plan.
"""
from __future__ import annotations

import datetime as dt
from statistics import median
from typing import Optional

from ..config import settings
from .base import HttpClient, SourceError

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


def _parse_dt(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


class OddsApi:
    name = "the_odds_api"

    def __init__(self):
        self.http = HttpClient("https://api.the-odds-api.com/v4", min_interval=0.5)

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
        data = self.http.get(f"sports/{SPORT_KEYS[league]}/odds", params)
        return [self._normalize(ev) for ev in data]

    def scores(self, league: str, days: int = 3) -> list:
        """Resultados recientes (máximo 3 días hacia atrás)."""
        self._need_key()
        data = self.http.get(f"sports/{SPORT_KEYS[league]}/scores", {"apiKey": settings.odds_api_key, "daysFrom": min(days, 3), "dateFormat": "iso"})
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
        sp_h, sp_a, h2h_h, h2h_a, h2h_d, tot = [], [], [], [], [], []
        market_updates = {"spreads": [], "h2h": [], "totals": []}
        for bk in ev.get("bookmakers", []):
            for mk in bk.get("markets", []):
                key = mk.get("key")
                if key in market_updates and mk.get("last_update"):
                    try:
                        market_updates[key].append(_parse_dt(mk["last_update"]))
                    except (TypeError, ValueError):
                        pass
                for oc in mk.get("outcomes", []):
                    nm, pt, pr = oc.get("name"), oc.get("point"), oc.get("price")
                    if key == "spreads" and pt is not None:
                        (sp_h if nm == home else sp_a).append((pt if nm == home else -pt, pr))   # línea en perspectiva del local
                    elif key == "h2h":
                        if nm == home:
                            h2h_h.append(pr)
                        elif nm == away:
                            h2h_a.append(pr)
                        else:
                            h2h_d.append(pr)
                    elif key == "totals" and pt is not None:
                        tot.append((nm, pt, pr))
        markets: dict = {}
        if sp_h and sp_a:
            line = median(p for p, _ in sp_h)
            markets["spread"] = {
                "line": line,
                "price_home": _avg([pr for p, pr in sp_h if p == line] or [pr for _, pr in sp_h]),
                "price_away": _avg([pr for p, pr in sp_a if p == line] or [pr for _, pr in sp_a]),
                "best_home": max(p for p, _ in sp_h), "best_away": min(p for p, _ in sp_a),
                "n_books": len(sp_h),
            }
        if h2h_h and h2h_a:
            markets["h2h"] = {"price_home": max(h2h_h), "price_away": max(h2h_a),
                              "price_draw": max(h2h_d) if h2h_d else None, "n_books": len(h2h_h)}
        if tot:
            line = median(p for _, p, _ in tot)
            ov = [pr for n, p, pr in tot if n == "Over" and p == line]
            un = [pr for n, p, pr in tot if n == "Under" and p == line]
            if ov and un:
                markets["totals"] = {"line": line, "price_home": _avg(ov), "price_away": _avg(un), "n_books": len(ov)}
        for api_key, market_name in (("spreads", "spread"), ("h2h", "h2h"), ("totals", "totals")):
            if market_name in markets and market_updates[api_key]:
                # La hora conservadora es la más antigua de las cuotas agregadas, no la hora de descarga.
                markets[market_name]["fetched_at"] = min(market_updates[api_key])
        return {"ext_id": ev["id"], "home": home, "away": away, "kickoff": _parse_dt(ev["commence_time"]), "markets": markets}


def _avg(xs: list) -> Optional[float]:
    xs = [x for x in xs if x]
    return round(sum(xs) / len(xs), 3) if xs else None
