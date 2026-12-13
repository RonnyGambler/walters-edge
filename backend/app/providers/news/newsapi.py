"""NewsAPI — titulares por equipo para el ajuste de noticias (palabras clave: out, doubtful, suspended, trade, flu...)."""
from __future__ import annotations

from ...ingest.news import NewsApi
from ..base import BaseProvider


class NewsApiProvider(BaseProvider):
    name = "newsapi"
    category = "news"
    env_key = "newsapi_key"

    def __init__(self):
        self.api = NewsApi()

    def fetch(self, team: str, n: int = 15, **_):
        return self.api.headlines(team, n)

    def normalize(self, raw, **_):
        return raw

    def health_check(self) -> bool:
        return isinstance(self.api.http.get("top-headlines", {"country": "us", "pageSize": 1}), dict)
