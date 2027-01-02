"""Noticias por equipo (NewsAPI) y ajuste de 'sentimiento' por palabras clave.

El ajuste es deliberadamente pequeño (máx. ±0.5 pts NFL-equivalentes) y se multiplica por NEWS_WEIGHT.
Si la fuente falla, el ajuste vale 0 y el sistema sigue.
"""
from __future__ import annotations

from ..config import settings
from .base import HttpClient, SourceError, require_source_eligibility

NEGATIVE = ("out for", "ruled out", "doubtful", "suspended", "suspension", "flu", "illness", "injured", "injury",
            "travel delay", "stranded", "unavailable", "sidelined", "trade request")
POSITIVE = ("returns", "back in training", "cleared", "activated", "returning")


class NewsApi:
    name = "newsapi"

    def __init__(self, source_gate=None):
        self.source_gate = source_gate
        self.http = HttpClient("https://newsapi.org/v2", headers={"X-Api-Key": settings.newsapi_key}, min_interval=0.5)

    def headlines(self, team_name: str, n: int = 15) -> list:
        if not settings.newsapi_key:
            raise SourceError("NEWSAPI_KEY no configurada")
        params = {"q": f'"{team_name}"', "language": "en", "sortBy": "publishedAt", "pageSize": n}
        require_source_eligibility(
            self.source_gate, provider=self, category="news",
            endpoint="/everything", params=params,
        )
        r = self.http.get("everything", params)
        return [{"title": a["title"], "url": a.get("url"), "source": (a.get("source") or {}).get("name", "newsapi")}
                for a in r.get("articles", []) if a.get("title")]


def sentiment_points(titles: list) -> float:
    """Puntos (negativo = malas noticias para el equipo), acotado a ±0.5 y escalado por NEWS_WEIGHT."""
    pts = 0.0
    for t in titles:
        low = t.lower()
        if any(k in low for k in NEGATIVE):
            pts -= 0.1
        if any(k in low for k in POSITIVE):
            pts += 0.05
    return round(max(-0.5, min(0.5, pts)) * settings.news_weight, 3)
