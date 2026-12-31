"""Offline tests for bookmaker- and snapshot-coherent executable views."""
import datetime as dt
import unittest

import tests._shims  # noqa: F401,E402

from app.providers.base import OddsObservation
from app.providers.odds.observation_views import (
    build_executable_markets,
    legacy_consensus_view,
)

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 31, 12, 0, tzinfo=UTC)


def obs(outcome, price, *, outcome_name=None, market="h2h", book="book-a", line=None,
        payload="a" * 64, observed=NOW, received=NOW, period="provider_default"):
    return OddsObservation(
        provider="test-provider", provider_event_id="event-1",
        bookmaker_key=book, bookmaker_title=book.title() if book else None,
        market_key=market, period=period, outcome_key=outcome,
        outcome_name=outcome_name or outcome.title(), line=line, odds_decimal=price,
        observed_at=observed, received_at=received, raw_payload_hash=payload,
        normalizer_version="test-v1",
    )


class ExecutableObservationViewTests(unittest.TestCase):
    def test_h2h_requires_complete_same_book_snapshot(self):
        rows = [
            obs("home", 1.8), obs("draw", 3.4), obs("away", 4.5),
            obs("home", 1.9, book="book-b"), obs("away", 4.2, book="book-b"),
        ]
        markets = build_executable_markets(rows)
        self.assertEqual(len(markets), 1)
        self.assertEqual(markets[0].bookmaker_key, "book-a")
        self.assertEqual({item[0] for item in markets[0].outcomes}, {"home", "draw", "away"})


    def test_provider_team_names_require_explicit_fixture_mapping(self):
        rows = [
            obs("arsenal_fc", 1.8, outcome_name="Arsenal FC"),
            obs("draw", 3.4, outcome_name="Draw"),
            obs("chelsea_fc", 4.5, outcome_name="Chelsea FC"),
        ]
        self.assertEqual(build_executable_markets(rows), [])
        markets = build_executable_markets(
            rows, home_name="Arsenal FC", away_name="Chelsea FC"
        )
        self.assertEqual(len(markets), 1)
        self.assertEqual({item[0] for item in markets[0].outcomes}, {"home", "draw", "away"})

    def test_draw_from_another_book_does_not_complete_h2h(self):
        rows = [obs("home", 1.8), obs("away", 4.5), obs("draw", 3.4, book="book-b")]
        self.assertEqual(build_executable_markets(rows), [])

    def test_h2h_different_snapshot_hash_or_timestamp_does_not_mix(self):
        rows = [
            obs("home", 1.8), obs("draw", 3.4, payload="b" * 64),
            obs("away", 4.5, observed=NOW + dt.timedelta(seconds=1)),
        ]
        self.assertEqual(build_executable_markets(rows), [])

    def test_spread_requires_opposite_compatible_lines_in_same_book(self):
        good = [obs("home", 1.91, market="spreads", line=-2.5),
                obs("away", 1.91, market="spreads", line=2.5)]
        wrong_line = [obs("home", 1.91, market="spreads", line=-3.5, book="book-b"),
                      obs("away", 1.91, market="spreads", line=3.0, book="book-b")]
        markets = build_executable_markets(good + wrong_line)
        self.assertEqual(len(markets), 1)
        self.assertEqual(markets[0].bookmaker_key, "book-a")

    def test_totals_requires_same_line_period_and_snapshot(self):
        good = [obs("over", 1.9, market="totals", line=2.5),
                obs("under", 1.9, market="totals", line=2.5)]
        bad = [obs("over", 1.9, market="totals", line=3.5, book="book-b"),
               obs("under", 1.9, market="totals", line=3.5, book="book-b", period="first_half")]
        markets = build_executable_markets(good + bad)
        self.assertEqual(len(markets), 1)
        self.assertEqual(markets[0].line, 2.5)

    def test_unknown_bookmaker_identity_never_forms_executable_market(self):
        rows = [obs("home", 1.8, book=None), obs("draw", 3.4, book=None),
                obs("away", 4.5, book=None)]
        self.assertEqual(build_executable_markets(rows), [])

    def test_duplicate_outcome_invalidates_group(self):
        rows = [obs("home", 1.8), obs("home", 1.82), obs("draw", 3.4), obs("away", 4.5)]
        self.assertEqual(build_executable_markets(rows), [])

    def test_legacy_aggregate_is_explicitly_consensus_only(self):
        view = legacy_consensus_view("h2h", {"price_home": 1.8, "price_away": 4.5, "n_books": 4})
        self.assertFalse(view.executable)
        self.assertEqual(view.source_kind, "legacy_consensus")
        self.assertEqual(view.market_key, "h2h")


if __name__ == "__main__":
    unittest.main()
