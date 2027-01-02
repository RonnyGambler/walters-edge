"""NewsAPI — titulares por equipo para el ajuste de noticias."""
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
        self.api.source_gate = getattr(self, "source_gate", None)
        return self.api.headlines(team, n)

    def normalize(self, raw, **_):
        return raw

    def health_check(self) -> bool:
        # External probes remain disabled; ProviderRegistry has a separate health gate.
        return False
