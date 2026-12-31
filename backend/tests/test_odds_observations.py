"""Offline tests for bookmaker-level odds observation preservation."""
import datetime as dt
import unittest

import tests._shims  # noqa: F401,E402

from app.ingest.odds_api import OddsApi
from app.providers.base import OddsObservation
from app.providers.odds.the_odds_api import TheOddsApi

NOW = dt.datetime.now(dt.timezone.utc)


def outcome(name, price, point=None):
    item = {"name": name, "price": price}
    if point is not None:
        item["point"] = point
    return item


def event(bookmakers):
    return {
        "id": "event-1",
        "home_team": "Home",
        "away_team": "Away",
        "commence_time": (NOW + dt.timedelta(hours=2)).isoformat(),
        "bookmakers": bookmakers,
    }


def book(key, outcomes, market="h2h", updated=None):
    return {
        "key": key,
        "title": key.title(),
        "markets": [{
            "key": market,
            "last_update": (updated or NOW).isoformat(),
            "outcomes": outcomes,
        }],
    }


class OddsObservationTests(unittest.TestCase):
    def test_h2h_keeps_each_book_and_outcome_separate(self):
        raw = event([
            book("book-a", [outcome("Home", 1.8), outcome("Draw", 3.4), outcome("Away", 4.5)]),
            book("book-b", [outcome("Home", 1.9), outcome("Draw", 3.5), outcome("Away", 4.2)]),
        ])
        normalized = OddsApi._normalize(raw)
        rows = normalized["observations"]
        self.assertEqual(len(rows), 6)
        self.assertEqual({row["bookmaker_key"] for row in rows}, {"book-a", "book-b"})
        self.assertEqual(
            {(row["bookmaker_key"], row["outcome_key"], row["odds_decimal"]) for row in rows},
            {
                ("book-a", "home", 1.8), ("book-a", "draw", 3.4), ("book-a", "away", 4.5),
                ("book-b", "home", 1.9), ("book-b", "draw", 3.5), ("book-b", "away", 4.2),
            },
        )
        self.assertTrue(all(row["raw_payload_hash"] and len(row["raw_payload_hash"]) == 64 for row in rows))
        self.assertTrue(all(row["observed_at"] == NOW for row in rows))
        self.assertTrue(all(row["received_at"].tzinfo is not None for row in rows))

    def test_spread_observations_preserve_book_and_side_lines(self):
        raw = event([
            book("book-a", [outcome("Home", 1.91, -2.5), outcome("Away", 1.91, 2.5)], "spreads"),
            book("book-b", [outcome("Home", 1.95, -3.5), outcome("Away", 1.87, 3.5)], "spreads"),
        ])
        rows = OddsApi._normalize(raw)["observations"]
        self.assertEqual(len(rows), 4)
        self.assertEqual(
            {(r["bookmaker_key"], r["outcome_key"], r["line"]) for r in rows},
            {
                ("book-a", "home", -2.5), ("book-a", "away", 2.5),
                ("book-b", "home", -3.5), ("book-b", "away", 3.5),
            },
        )

    def test_totals_observations_keep_line_and_period(self):
        raw = event([
            book("book-a", [outcome("Over", 1.9, 2.5), outcome("Under", 1.9, 2.5)], "totals"),
        ])
        rows = OddsApi._normalize(raw)["observations"]
        self.assertEqual({r["line"] for r in rows}, {2.5})
        self.assertEqual({r["period"] for r in rows}, {"provider_default"})
        self.assertEqual({r["outcome_key"] for r in rows}, {"over", "under"})

    def test_adapter_builds_typed_observations(self):
        raw = [event([
            book("book-a", [outcome("Home", 1.8), outcome("Draw", 3.4), outcome("Away", 4.5)])
        ])]
        matches = TheOddsApi().normalize(raw, league="epl")
        self.assertEqual(len(matches), 1)
        self.assertEqual(len(matches[0].observations), 3)
        self.assertTrue(all(isinstance(row, OddsObservation) for row in matches[0].observations))


if __name__ == "__main__":
    unittest.main()
