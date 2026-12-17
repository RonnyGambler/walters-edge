import datetime as dt
import os
import unittest

import tests._shims  # noqa: F401
from app.engine import pipeline as PL

K = dt.datetime(2026, 12, 20, 20, 0, tzinfo=dt.timezone.utc)
FX = {"id": 7, "sport": "NBA", "lg": "nba", "home": "Celtics", "away": "Knicks", "hid": 1, "aid": 2, "kickoff": K}
PARAMS = {"A": 0.5, "B": 0.0, "active": True}


class Fake:
    def __init__(self, odds=True):
        self.o, self.rows = odds, []

    def fixtures(self, d, s): return [FX]
    def odds(self, fx): return {"line": 3.0, "price_home": 1.91, "price_away": 1.91, "books": 6} if self.o else None
    def rating(self, t): return {1: 5.0, 2: 2.0}[t]
    def players(self, fx): return []
    def weather(self, fx): return None
    def rest(self, fx): return {"tz_shift": 0, "rest_h": 2, "rest_a": 2}
    def qb_ok(self, s): return True
    def store(self, fx, o, od): self.rows.append(o["p14"])


class T(unittest.TestCase):
    def test_row_has_14_fields_and_flags(self):
        d = Fake()
        r = PL.run_pipeline("2026-12-20", "NBA", data=d, params=PARAMS)[0]
        for k in ["p%d" % i for i in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14)]:
            self.assertIn(k, r)
        row = d.rows[0]
        for k in ("match_id", "match_date", "sport", "league", "market", "odds", "p_raw", "p_cal", "p_implied_novig", "edge_pct", "stake", "flags", "result"):
            self.assertIn(k, row)
        for k in ("data_completeness", "outlier", "rotation_risk", "is_playoff", "form_low_data", "neutral_venue"):
            self.assertIn(k, row["flags"])
        self.assertIsNone(row["result"])

    def test_no_odds_incomplete(self):
        d = Fake(odds=False)
        r = PL.run_pipeline("2026-12-20", "NBA", data=d, params=PARAMS)[0]
        self.assertFalse(r["p13"]["data_completeness"])
        self.assertEqual(r["units"], 0.0)
        self.assertEqual(len(d.rows), 1)

    def test_calibration_inactive_zero_stake(self):
        r = PL.run_pipeline("2026-12-20", "NBA", data=Fake(), params={"A": 1, "B": 0, "active": False})[0]
        self.assertEqual(r["units"], 0.0)

    def test_no_keys_empty(self):
        for k in ("ODDS_API_KEY", "APIFOOTBALL_KEY", "API_FOOTBALL_KEY"):
            os.environ.pop(k, None)
        self.assertEqual(PL.run_pipeline("2026-12-20", "SOC", db=object()), [])
        self.assertEqual(PL.run_pipeline("2026-12-20", "NBA", db=object()), [])


if __name__ == "__main__":
    unittest.main()
