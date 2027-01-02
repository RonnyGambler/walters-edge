import datetime as dt
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import tests._shims  # noqa: F401
from app.engine import pipeline as PL

K = dt.datetime(2026, 12, 20, 20, 0, tzinfo=dt.timezone.utc)
FX = {"id": 7, "sport": "NBA", "lg": "nba", "home": "Celtics", "away": "Knicks", "hid": 1, "aid": 2, "kickoff": K}
PARAMS = {"A": 0.5, "B": 0.0, "active": True}


class Fake:
    def __init__(self, odds=True):
        self.o, self.rows = odds, []

    def fixtures(self, d, s): return [FX]
    def odds(self, fx): return {"line": 3.0, "price_home": 1.91, "price_away": 1.91, "books": 6, "fetched_at": dt.datetime.now(dt.timezone.utc)} if self.o else None
    def rating(self, t, fx=None): return {1: 5.0, 2: 2.0}[t]
    def players(self, fx): return []
    def weather(self, fx): return None
    def rest(self, fx): return {"tz_shift": 0, "rest_h": 2, "rest_a": 2}
    def qb_ok(self, s, match_id=None): return True
    def xg_ok(self, fx): return False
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

    def test_stale_odds_are_rejected(self):
        class D(Fake):
            def odds(self, fx):
                return {"line": 3.0, "price_home": 1.91, "price_away": 1.91, "books": 6,
                        "fetched_at": dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=2)}
        r = PL.run_pipeline("2026-12-20", "NBA", data=D(), params=PARAMS)[0]
        self.assertFalse(r["p13"]["data_completeness"])
        self.assertEqual(r["units"], 0.0)
        self.assertIn("cuota_real", r["p1"]["missing"])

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


class SocT(unittest.TestCase):
    def test_soccer_without_xg_incomplete(self):
        fx = dict(FX, sport="SOC", lg="epl")

        class D(Fake):
            def fixtures(self, d, s): return [fx]
            def rest(self, f): return {"tz_shift": 0, "rest_h": 3, "rest_a": 3}

        d = D()
        d.rating = lambda t, fx=None: {1: 0.8, 2: 0.2}[t]
        orig = PL.Data
        r = PL.run_pipeline("2026-12-20", "SOC", data=d, params=PARAMS)[0]
        self.assertFalse(r["p13"]["data_completeness"])
        self.assertEqual(r["units"], 0.0)
        self.assertIn("xg", r["p1"]["missing"])
        self.assertEqual(r["p13"]["confidence"], "low")
        from app.providers.http_clients import get_sd
        self.assertEqual(get_sd("soccer"), 1.6)
        self.assertIs(PL.Data, orig)

    def test_soccer_with_verified_xg_can_pass_xg_gate(self):
        fx = dict(FX, sport="SOC", lg="epl", roof="D")

        class D(Fake):
            def fixtures(self, d, s): return [fx]
            def rest(self, f): return {"tz_shift": 0, "rest_h": 3, "rest_a": 3}
            def xg_ok(self, f): return True

        d = D()
        d.rating = lambda t, fx=None: {1: 0.8, 2: 0.2}[t]
        r = PL.run_pipeline("2026-12-20", "SOC", data=d, params=PARAMS)[0]
        self.assertNotIn("xg", r["p1"]["missing"])
        self.assertEqual(r["p13"]["confidence"], "ok")

    def test_odds_provider_uses_one_market_and_sport_region(self):
        from app.providers.odds.the_odds_api import TheOddsApi

        class HTTP:
            def __init__(self): self.calls = []
            def get(self, path, params):
                self.calls.append((path, params))
                return []

        for league, region, sport_key in (("nba", "us", "basketball_nba"), ("epl", "eu", "soccer_epl")):
            provider = TheOddsApi()
            provider.source_gate = lambda **kwargs: SimpleNamespace(
                eligible=True, source_id="test-odds-source",
                catalog_version="test-catalog-v1", contract_revision="test-contract-r1",
                reasons=(),
            )
            provider._active = lambda: {sport_key}
            spent = []
            provider._spend = lambda cost: spent.append(cost)
            http = HTTP()
            provider.api.http = http
            self.assertEqual(provider.fetch(league), [])
            self.assertEqual(spent, [1])
            self.assertEqual(http.calls[0][1]["regions"], region)
            self.assertEqual(http.calls[0][1]["markets"], "spreads")

    def test_rating_rejects_stale_wrong_sport_and_small_samples(self):
        data = PL.Data.__new__(PL.Data)
        rec = SimpleNamespace(rating=4.25, sport="NBA", as_of=K - dt.timedelta(days=1))

        class Rows:
            def __init__(self, n): self.n = n
            def all(self): return list(range(self.n))

        class DB:
            count = 5
            def get(self, model, tid): return rec
            def scalars(self, statement): return Rows(self.count)

        data.db = DB()
        fx = dict(FX, kickoff=K)
        self.assertEqual(data.rating(1, fx), 4.25)
        data.db.count = 4
        self.assertIsNone(data.rating(1, fx))
        data.db.count = 5
        rec.as_of = K - dt.timedelta(days=8)
        self.assertIsNone(data.rating(1, fx))
        rec.as_of = K + dt.timedelta(hours=1)
        self.assertIsNone(data.rating(1, fx))
        rec.as_of = K - dt.timedelta(days=1)
        rec.sport = "SOC"
        self.assertIsNone(data.rating(1, fx))

    def test_active_odds_use_shared_registry_and_normalize_home_line(self):
        data = PL.Data.__new__(PL.Data)
        data._ev = {}
        event = {"home": "Celtics", "away": "Knicks", "fetched_at": K,
                 "markets": {"spread": {"line": -3.5, "price_home": 1.91,
                                        "price_away": 1.91, "n_books": 8, "fetched_at": K}}}
        from app import providers
        with patch.object(providers.registry, "call", return_value=SimpleNamespace(data=[event])) as call:
            rows = data._events(dict(FX, lg="nba"))
        call.assert_called_once_with("odds", league="nba", hours=72)
        self.assertEqual(rows[0]["line"], 3.5)
        self.assertEqual(rows[0]["books"], 8)
        self.assertEqual(rows[0]["fetched_at"], K)

    def test_xg_gate_requires_five_verified_paired_fixtures_per_team(self):
        data = PL.Data.__new__(PL.Data)
        data.db = object()
        fx = dict(FX, sport="SOC", kickoff=K)
        with patch("app.engine.soccer_xg_data.load_verified_team_xg",
                   side_effect=[[object()] * 5, [object()] * 5]) as loader:
            self.assertTrue(data.xg_ok(fx))
        self.assertEqual(loader.call_count, 2)
        self.assertEqual([call.args[1] for call in loader.call_args_list], [1, 2])
        self.assertEqual(loader.call_args.kwargs["lookback_days"], 420)
        with patch("app.engine.soccer_xg_data.load_verified_team_xg",
                   side_effect=[[object()] * 5, [object()] * 4]):
            self.assertFalse(data.xg_ok(fx))


class StoreLineTests(unittest.TestCase):
    def test_versioned_prediction_persists_selected_side_spread_line(self):
        from app.models import ModelPrediction
        from app.engine import calibration as cal

        class DB:
            def __init__(self):
                self.rows = []
            def scalar(self, statement):
                return None
            def add(self, row):
                self.rows.append(row)

        for side, expected_line in (("home", -3.5), ("away", 3.5)):
            db = DB()
            data = PL.Data.__new__(PL.Data)
            data.db = db
            fx = dict(FX, kickoff=dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=2))
            row = {
                "sport": "NBA", "league": "nba", "side": side, "odds": 1.91,
                "p_raw": 0.55, "p_cal": 0.55, "p_implied_novig": 0.5,
                "edge_pct": 0.0, "stake": 0.0,
                "flags": {"outlier": False, "rotation_risk": False, "neutral_venue": False},
            }
            output = {
                "p14": row, "side": side, "units": 0.0, "p7": 0.0, "p6": 0.0,
                "p1": {"missing": []}, "p12": {"flags": [], "max_units": 3.0},
                "home_advantage": 0.0,
            }
            odds = {
                "line": 3.5, "price_home": 1.91, "price_away": 1.91,
                "books": 6, "fetched_at": dt.datetime.now(dt.timezone.utc),
            }
            with patch.object(PL, "validate_prediction_for_storage"):
                with patch.object(cal, "production_engine_version", return_value="walters-core-v2"):
                    with patch("app.pipeline._save_pred"):
                        data.store(fx, output, odds)
            stored = next(item for item in db.rows if isinstance(item, ModelPrediction))
            self.assertEqual(stored.side, side)
            self.assertEqual(stored.line, expected_line)


class OddsSnapshotOrderingTests(unittest.TestCase):
    def test_older_snapshot_cannot_replace_newer_persisted_odds(self):
        existing = SimpleNamespace(
            fetched_at=K, line=-3.5, price_home=1.91, price_away=1.91,
            n_books=8,
        )

        class DB:
            def scalar(self, statement): return existing
            def add(self, row): raise AssertionError("existing snapshot should not be re-added")

        from app import pipeline as P

        P.upsert_odds(
            DB(), 7, "spread",
            {"line": -2.5, "price_home": 1.80, "price_away": 2.00, "n_books": 3},
            fetched_at=K - dt.timedelta(minutes=5),
        )

        self.assertEqual(existing.fetched_at, K)
        self.assertEqual(existing.line, -3.5)
        self.assertEqual(existing.price_home, 1.91)
        self.assertEqual(existing.price_away, 1.91)
        self.assertEqual(existing.n_books, 8)


class ActiveOddsSnapshotOrderingTests(unittest.TestCase):
    def test_prediction_writer_does_not_replace_newer_odds_snapshot(self):
        from app.engine import calibration as cal
        existing = SimpleNamespace(
            fetched_at=K, line=-3.5, price_home=1.91, price_away=1.91,
            n_books=8,
        )

        class DB:
            def __init__(self): self.calls = 0; self.added = []
            def scalar(self, statement):
                self.calls += 1
                return None if self.calls == 1 else existing
            def add(self, row): self.added.append(row)

        db = DB()
        data = PL.Data.__new__(PL.Data)
        data.db = db
        fx = dict(FX, kickoff=dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=2))
        row = {
            "sport": "NBA", "league": "nba", "side": "home", "odds": 1.91,
            "p_raw": 0.55, "p_cal": 0.55, "p_implied_novig": 0.5,
            "edge_pct": 0.0, "stake": 0.0,
            "flags": {"outlier": False, "rotation_risk": False, "neutral_venue": False},
        }
        output = {
            "p14": row, "side": "home", "units": 0.0, "p7": 0.0, "p6": 0.0,
            "p1": {"missing": []}, "p12": {"flags": [], "max_units": 3.0},
            "home_advantage": 0.0,
        }
        older_odds = {
            "line": 2.5, "price_home": 1.80, "price_away": 2.00,
            "books": 3, "fetched_at": K - dt.timedelta(minutes=5),
        }
        with patch.object(PL, "validate_prediction_for_storage"):
            with patch.object(cal, "production_engine_version", return_value="walters-core-v2"):
                with patch("app.pipeline._save_pred"):
                    data.store(fx, output, older_odds)

        self.assertEqual(existing.fetched_at, K)
        self.assertEqual(existing.line, -3.5)
        self.assertEqual(existing.price_home, 1.91)
        self.assertEqual(existing.n_books, 8)


class ExactTeamIdentityTests(unittest.TestCase):
    def test_same_requires_exact_normalized_team_label(self):
        self.assertTrue(PL.same("Atlético Madrid", "Atletico Madrid"))
        self.assertTrue(PL.same("Manchester City FC", "Manchester City"))
        self.assertFalse(PL.same("Manchester City", "Manchester City U21"))
        self.assertFalse(PL.same("Inter", "Inter Milan"))
        self.assertFalse(PL.same("", ""))

    def test_odds_match_abstains_for_similar_but_distinct_team_names(self):
        data = PL.Data.__new__(PL.Data)
        data._ev = {"basketball_nba": [{
            "home": "New York Knicks G League", "away": "Boston Celtics",
            "line": 2.5, "price_home": 1.91, "price_away": 1.91,
        }]}
        fixture = dict(FX, home="New York Knicks", away="Boston Celtics")
        self.assertIsNone(data.odds(fixture))
