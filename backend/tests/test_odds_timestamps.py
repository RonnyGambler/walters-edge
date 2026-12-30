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


def test_normalize_excludes_bookmaker_without_market_update_timestamp():
    event = {
        "id": "event-2", "home_team": "Home", "away_team": "Away",
        "commence_time": "2026-12-30T20:00:00Z",
        "bookmakers": [
            {"markets": [{"key": "spreads", "last_update": "2026-12-30T10:00:00Z", "outcomes": [
                {"name": "Home", "point": -3.5, "price": 1.91},
                {"name": "Away", "point": 3.5, "price": 1.91},
            ]}]},
            {"markets": [{"key": "spreads", "outcomes": [
                {"name": "Home", "point": -3.5, "price": 2.10},
                {"name": "Away", "point": 3.5, "price": 1.70},
            ]}]},
        ],
    }

    normalized = OddsApi._normalize(event)
    market = normalized["markets"]["spread"]
    assert market["n_books"] == 1
    assert market["price_home"] == 1.91
    assert market["price_away"] == 1.91
    assert market["fetched_at"] == dt.datetime(2026, 12, 30, 10, 0, tzinfo=dt.timezone.utc)


def test_normalize_rejects_naive_or_malformed_market_update_timestamp():
    event = {
        "id": "event-3", "home_team": "Home", "away_team": "Away",
        "commence_time": "2026-12-30T20:00:00Z",
        "bookmakers": [
            {"markets": [{"key": "spreads", "last_update": "2026-12-30T10:00:00", "outcomes": [
                {"name": "Home", "point": -3.5, "price": 1.91},
                {"name": "Away", "point": 3.5, "price": 1.91},
            ]}]},
            {"markets": [{"key": "spreads", "last_update": "not-a-date", "outcomes": [
                {"name": "Home", "point": -3.5, "price": 2.10},
                {"name": "Away", "point": 3.5, "price": 1.70},
            ]}]},
        ],
    }

    assert OddsApi._normalize(event)["markets"] == {}



def test_normalize_requires_paired_spread_outcomes_from_same_bookmaker():
    event = {
        "id": "event-4", "home_team": "Home", "away_team": "Away",
        "commence_time": "2026-12-30T20:00:00Z",
        "bookmakers": [
            {"markets": [{"key": "spreads", "last_update": "2026-12-30T10:00:00Z",
                          "outcomes": [{"name": "Home", "point": -3.5, "price": 1.91}]}]},
            {"markets": [{"key": "spreads", "last_update": "2026-12-30T10:01:00Z",
                          "outcomes": [{"name": "Away", "point": 3.5, "price": 1.91}]}]},
        ],
    }
    assert OddsApi._normalize(event)["markets"] == {}


def test_normalize_rejects_mismatched_lines_and_invalid_decimal_prices():
    event = {
        "id": "event-5", "home_team": "Home", "away_team": "Away",
        "commence_time": "2026-12-30T20:00:00Z",
        "bookmakers": [
            {"markets": [{"key": "spreads", "last_update": "2026-12-30T10:00:00Z",
                          "outcomes": [
                              {"name": "Home", "point": -3.5, "price": 1.91},
                              {"name": "Away", "point": 4.5, "price": 1.91},
                          ]}]},
            {"markets": [{"key": "spreads", "last_update": "2026-12-30T10:01:00Z",
                          "outcomes": [
                              {"name": "Home", "point": -3.5, "price": float("nan")},
                              {"name": "Away", "point": 3.5, "price": 1.91},
                          ]}]},
        ],
    }
    assert OddsApi._normalize(event)["markets"] == {}
