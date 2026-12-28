"""Odds snapshots must retain bookmaker market update timestamps."""
import datetime as dt
import tests._shims  # noqa: F401

from app.ingest.odds_api import OddsApi


def test_normalize_uses_oldest_market_update_not_download_time():
    event = {
        "id": "event-1",
        "home_team": "Home",
        "away_team": "Away",
        "commence_time": "2026-12-29T01:00:00Z",
        "bookmakers": [
            {"markets": [{
                "key": "spreads",
                "last_update": "2026-12-28T12:10:00Z",
                "outcomes": [
                    {"name": "Home", "point": -3.5, "price": 1.91},
                    {"name": "Away", "point": 3.5, "price": 1.91},
                ],
            }]},
            {"markets": [{
                "key": "spreads",
                "last_update": "2026-12-28T12:05:00Z",
                "outcomes": [
                    {"name": "Home", "point": -3.5, "price": 1.90},
                    {"name": "Away", "point": 3.5, "price": 1.92},
                ],
            }]},
        ],
    }

    normalized = OddsApi._normalize(event)
    assert normalized["markets"]["spread"]["fetched_at"] == dt.datetime(
        2026, 12, 28, 12, 5, tzinfo=dt.timezone.utc
    )
