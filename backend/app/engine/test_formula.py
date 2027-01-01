import datetime as dt
import unittest

import tests._shims  # noqa: F401
from app.engine import walters_core as W

D = dt.date


def match(**k):
    m = {"sport": "NBA", "lg": "nba", "line": 0.0, "id": 1, "date": D(2026, 3, 10), "qb_ok": True}
    m.update(k)
    return m


ODDS = {"home": 1.91, "away": 1.91}
ACT = {"A": 1.0, "B": 0.0, "active": True}


class T(unittest.TestCase):
    def test_no_leakage(self):
        t = D(2026, 3, 10)
        g = [{"d": D(2026, 3, 1), "h": "A", "a": "B", "m": 3.0}, {"d": t, "h": "A", "a": "B", "m": 40.0}, {"d": D(2026, 3, 12), "h": "A", "a": "B", "m": -50.0}]
        self.assertEqual(W.ratings_asof(g, t, "NBA"), W.ratings_asof(g[:1], t, "NBA"))
        with self.assertRaises(ValueError):
            W.ratings_asof([{"h": "A", "a": "B", "m": 1}], t, "NBA")

    def test_edge_outlier_13(self):
        o = W.evaluate(match(), "spread", ODDS, 9.0, 0.0, params=ACT)
        self.assertGreaterEqual(o["p11"], 13.0)
        self.assertEqual(o["units"], 0.0)
        self.assertTrue(o["p13"]["outlier"])

    def test_cup_max_units(self):
        for r in (3.0, 5.0, 8.0):
            o = W.evaluate(match(sport="SOC", lg="fa_cup", comp="fa_cup", rd="Quarter-finals", line=0.0), "spread", ODDS, r * 0.12, 0.0, params={"A": .2, "B": 0, "active": True})
            self.assertLessEqual(o["units"], 1.0)
        o = W.evaluate(match(sport="SOC", comp="fa_cup", rd="Quarter-finals"), "spread", ODDS, 0.6, 0.0, params={"A": .15, "B": 0, "active": True})
        self.assertLessEqual(o["p12"]["max_units"], 1.0)

    def test_neutral_no_home(self):
        o = W.evaluate(match(sport="SOC", comp="supercopa_espana"), "spread", ODDS, 0.5, 0.0, params=ACT)
        self.assertEqual(o["home_advantage"], 0.0)
        self.assertTrue(o["p13"]["neutral_venue"])
        self.assertGreater(W.evaluate(match(sport="SOC"), "spread", ODDS, 0.5, 0.0, params=ACT)["home_advantage"], 0)

    def test_incomplete_data_out(self):
        for kw, odds in ((dict(line_est=True), ODDS), ({}, None), (dict(sport="NFL", qb_ok=False), ODDS), (dict(outdoor=True), ODDS)):
            o = W.evaluate(match(**kw), "spread", odds, 5.0, 0.0, params=ACT)
            self.assertFalse(o["p13"]["data_completeness"])
            self.assertEqual(o["units"], 0.0)
        self.assertIsNone(W.evaluate(match(), "spread", None, 5.0, 0.0)["p14"]["p_cal"])

    def test_form_low_data_zero(self):
        p = [{"t": "h", "key": True, "form": [1.0, 2.0, 3.0], "st": None}]
        adj, det, low = W.players_adj(p, "NBA")
        self.assertTrue(low)
        self.assertEqual(adj["h"], 0.0)
        p2 = [{"t": "h", "key": True, "form": [1, 2, 3, 4, 5, 6], "v": 8.75, "bk": 2.5, "st": "Out"}]
        a2, d2, low2 = W.players_adj(p2, "NFL")
        self.assertFalse(low2)
        self.assertLess(a2["h"], 0)
        self.assertLessEqual(abs(d2["form"]["h"]), abs(d2["inj"]["h"]))

    def test_ratings_asof_aggregates_all_games_for_team_within_week(self):
        t = D(2026, 3, 10)
        games = [
            {"d": D(2026, 3, 2), "h": "A", "a": "B", "m": 10.0},
            {"d": D(2026, 3, 5), "h": "A", "a": "C", "m": -10.0},
        ]
        ratings, _ = W.ratings_asof(games, t, "NBA")
        hfa = W.F.hfa * W.sc("NBA")
        expected_a = 0.1 * (((10.0 - hfa) + (-10.0 - hfa)) / 2)
        self.assertAlmostEqual(ratings["A"], expected_a)

    def test_probability_from_delta_matches_legacy_transform(self):
        self.assertAlmostEqual(
            W.probability_from_delta(2.0, 10.0),
            W.sigmoid(1.702 * 2.0 / 10.0),
        )

    def test_probability_from_delta_rejects_invalid_scale(self):
        for sd in (0.0, -1.0, float("inf")):
            with self.assertRaises(ValueError):
                W.probability_from_delta(2.0, sd)


if __name__ == "__main__":
    unittest.main()
