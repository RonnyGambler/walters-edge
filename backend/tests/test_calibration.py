"""Calibración, guardrails, copas y anti-fuga de datos (sin red, sin BD)."""
import datetime as dt
import json
import os
import random
import tempfile
import unittest

import tests._shims  # noqa: F401

from app.config import competitions as C                                                      # noqa: E402
from app.engine import calibration as cal                                                     # noqa: E402
from app.engine.competition_resolver import pick_league, resolve
from app.ingest.base import ProviderTransportError                              # noqa: E402
from app.engine.top5 import Candidate, Top5Selector                                           # noqa: E402
from app.engine.walters import GameContext, TeamState, WaltersEngine                          # noqa: E402

NOW = dt.datetime(2026, 12, 12, 12, 0, tzinfo=dt.timezone.utc)
ACTIVE = {"A": 1.0, "B": 0.0, "active": True}


def ctx(**kw):
    return GameContext(sport=kw.pop("sport", "NBA"), home=TeamState("L", rating=kw.pop("rl", 6.0)), away=TeamState("V", rating=kw.pop("rv", 0.0)),
                       line_home_margin=kw.pop("line", 0.0), **kw)


class NoLeak(unittest.TestCase):
    def test_rating_never_uses_match_on_or_after_date(self):
        d = dt.date(2026, 3, 10)
        games = [("A", "B", 3.0, False, d - dt.timedelta(days=5)), ("B", "C", 1.0, False, d - dt.timedelta(days=2)),
                 ("A", "C", 40.0, False, d),                                   # el partido que se predice: NO debe usarse
                 ("A", "B", -50.0, False, d + dt.timedelta(days=3))]           # futuro: NO debe usarse
        used = WaltersEngine.games_before(games, d)
        self.assertEqual(len(used), 2)
        self.assertTrue(all(g[2] in (3.0, 1.0) for g in used))
        r_with, _ = WaltersEngine.power_ratings(games, "NBA", as_of=d)
        r_clean, _ = WaltersEngine.power_ratings(games[:2], "NBA", as_of=d)
        self.assertEqual(r_with, r_clean)                                      # los resultados >= fecha no cambian nada

    def test_as_of_requires_dates(self):
        with self.assertRaises(ValueError):
            WaltersEngine.power_ratings([("A", "B", 3.0, False)], "NBA", as_of=dt.date(2026, 1, 1))


class Platt(unittest.TestCase):
    def test_apply_matches_formula(self):
        p = {"A": 0.5, "B": 0.1, "active": True}
        got, ok = cal.apply_platt(0.8, p)
        self.assertTrue(ok)
        self.assertAlmostEqual(got, cal.sigmoid(0.5 * cal.logit(0.8) + 0.1))

    def test_delta_probability_uses_production_sd_and_logistic(self):
        from app.providers.http_clients import get_sd
        expected = {"NBA": 11.5, "NFL": 13.5, "MLB": 4.0, "NHL": 3.0, "SOC": 1.6}
        for sport, sd in expected.items():
            self.assertEqual(get_sd(sport), sd)
            self.assertAlmostEqual(cal.probability_from_delta(2.5, get_sd(sport)), cal.sigmoid(1.702 * 2.5 / sd))
        with self.assertRaises(ValueError):
            cal.probability_from_delta(2.5, 0)

    def test_inactive_returns_raw_and_flag(self):
        got, ok = cal.apply_platt(0.8, {"A": .5, "B": 0, "active": False})
        self.assertFalse(ok); self.assertAlmostEqual(got, 0.8)

    def test_fit_shrinks_overconfident_model(self):
        rnd = random.Random(3)
        ps, ys = [], []
        for _ in range(4000):
            t = rnd.uniform(.5, .58)
            ps.append(min(.95, t + rnd.uniform(.05, .3))); ys.append(int(rnd.random() < t))
        A, B = cal.fit_platt(ps, ys)
        self.assertLess(A, 0.5)
        pc = [cal.sigmoid(A * cal.logit(p) + B) for p in ps]
        self.assertLess(cal.brier(pc, ys), cal.brier(ps, ys))
        self.assertLess(cal.log_loss(pc, ys), cal.log_loss(ps, ys))

    def test_missing_file_is_inactive(self):
        self.assertFalse(cal.load_params("/no/existe.json")["active"])

    def test_active_file_without_holdout_improvement_is_forced_inactive(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "bad_metrics.json")
            provenance = {"verified": True, "source": "versioned_production_predictions",
                          "engine_version": cal.PRODUCTION_ENGINE_VERSION, "n_versioned": 300}
            metrics = {"brier_before": 0.2, "brier_after": 0.2, "logloss_before": 0.6, "logloss_after": 0.5}
            with open(f, "w", encoding="utf-8") as stream:
                json.dump({"A": 0.8, "B": 0.1, "active": True, "provenance": provenance, "metrics": metrics}, stream)
            self.assertFalse(cal.load_params(f)["active"])

    def test_legacy_active_file_without_provenance_is_forced_inactive(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "legacy.json")
            with open(f, "w", encoding="utf-8") as stream:
                json.dump({"A": 0.8, "B": 0.1, "active": True}, stream)
            loaded = cal.load_params(f)
            self.assertFalse(loaded["active"])
            self.assertIn("procedencia", loaded["reason"])

    def test_roundtrip_preserves_activation_provenance(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "candidate.json")
            provenance = {"verified": True, "source": "versioned_production_predictions",
                          "engine_version": cal.PRODUCTION_ENGINE_VERSION, "n_versioned": 300}
            metrics = {"brier_before": 0.3, "brier_after": 0.25, "logloss_before": 0.8, "logloss_after": 0.7}
            cal.save_params({"A": 0.8, "B": 0.1, "active": True, "provenance": provenance, "metrics": metrics}, f)
            loaded = cal.load_params(f)
            self.assertEqual(loaded["provenance"], provenance)
            self.assertTrue(cal.activation_provenance_ok(loaded))
            self.assertTrue(loaded["active"])

    def test_roundtrip_and_invalid_file(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "c.json")
            with open(f, "w", encoding="utf-8") as stream:
                json.dump({"A": 0.7, "B": 0.1, "active": True, "n": 10}, stream)
            self.assertFalse(cal.load_params(f)["active"])  # sin provenance versionada, fail closed
            open(f, "w").write(json.dumps({"A": -1, "B": 0, "active": True}))
            self.assertFalse(cal.load_params(f)["active"])                     # A <= 0 => inválido => inactivo

    def test_should_activate_needs_both_metrics(self):
        self.assertTrue(cal.should_activate(.3, .25, .8, .7))
        self.assertFalse(cal.should_activate(.3, .25, .7, .8))
        self.assertFalse(cal.should_activate(.25, .25, .7, .7))

    def test_activation_requires_verified_current_engine_provenance(self):
        good = {"provenance": {"verified": True, "source": "versioned_production_predictions",
                               "engine_version": cal.PRODUCTION_ENGINE_VERSION, "n_versioned": 300}}
        self.assertTrue(cal.activation_provenance_ok(good))
        for bad in (
            {},
            {"provenance": {"verified": True, "source": "synthetic_test_data", "engine_version": cal.PRODUCTION_ENGINE_VERSION, "n_versioned": 300}},
            {"provenance": {"verified": True, "source": "versioned_production_predictions", "engine_version": "old", "n_versioned": 300}},
            {"provenance": {"verified": True, "source": "versioned_production_predictions", "engine_version": cal.PRODUCTION_ENGINE_VERSION, "n_versioned": 299}},
        ):
            self.assertFalse(cal.activation_provenance_ok(bad))

    def test_no_vig_sum_method(self):
        a, b = cal.no_vig_probs([1.91, 1.91])
        self.assertAlmostEqual(a, .5); self.assertAlmostEqual(a + b, 1)
        self.assertAlmostEqual(cal.edge_pct(.58, .5), 8.0)


class Guardrails(unittest.TestCase):
    def test_scale(self):
        cases = {None: 0, 0: 0, 5.49: 0, 5.5: .5, 6.9: .5, 7.0: 1, 8.9: 1, 9.0: 1.5, 10.9: 1.5, 11.0: 2, 12.99: 2, 13.0: 0, 30: 0}
        for e, u in cases.items():
            self.assertEqual(cal.units_for_edge(e), u, e)

    def test_edge_12_is_outlier_zero_stake(self):
        d = cal.stake_decision(13.0)
        self.assertEqual(d["units"], 0); self.assertTrue(d["outlier"]); self.assertFalse(d["bet"])
        self.assertTrue(any("outlier" in f for f in d["flags"]))

    def test_engine_outlier(self):
        d = WaltersEngine().evaluate(ctx(line=0.0), 1.91, 1.91, params=ACTIVE)    # delta enorme => p_raw ~ 1 => edge >= 12
        self.assertTrue(d.outlier); self.assertEqual(d.units, 0)

    def test_cup_max_one_unit(self):
        self.assertLessEqual(cal.stake_decision(11.5, is_cup=True)["units"], 1.0)
        d = WaltersEngine().evaluate(ctx(sport="SOC", rl=0.55, rv=0.0, line=0.0, competition="fa_cup", round_name="Quarter-finals"), 1.91, 1.91, params=ACTIVE)
        self.assertLessEqual(d.units, 1.0); self.assertEqual(d.max_units, 1.0); self.assertTrue(d.is_cup)

    def test_rotation_never_increases(self):
        a = cal.stake_decision(8.0)["units"]
        b = cal.stake_decision(8.0, rotation_risk=True)["units"]
        self.assertLess(b, a)

    def test_uncalibrated_no_bet(self):
        d = WaltersEngine().evaluate(ctx(line=3.0, rl=4.0), 1.91, 1.91, params={"A": 1, "B": 0, "active": False})
        self.assertEqual(d.units, 0); self.assertFalse(d.calibrated)
        self.assertGreater(WaltersEngine().evaluate(ctx(line=3.0, rl=4.0), 1.91, 1.91, params={"A": .3, "B": 0, "active": True}).p_cal, 0)

    def test_kelly_never_above_cap(self):
        self.assertLessEqual(cal.stake_decision(11.5, odds=5.0, p_cal=.95)["kelly_fraction_pct"], 3.0)
        self.assertLessEqual(cal.stake_decision(11.5, is_cup=True, odds=5.0, p_cal=.95)["kelly_fraction_pct"], 1.0)


class Neutral(unittest.TestCase):
    def test_neutral_venue_zero_home_advantage(self):
        d = WaltersEngine().evaluate(ctx(sport="SOC", rl=1.0, rv=0.0, line=0.5, competition="supercopa_espana"), 1.91, 1.91, params=ACTIVE)
        self.assertEqual(d.home_advantage, 0.0)
        self.assertFalse(any(a.key == "localia" for a in d.adjustments))
        d2 = WaltersEngine().evaluate(ctx(sport="SOC", rl=1.0, rv=0.0, line=0.5), 1.91, 1.91, params=ACTIVE)
        self.assertGreater(d2.home_advantage, 0)

    def test_catalog_rules(self):
        for k in ("community_shield", "supercopa_espana", "uefa_super_cup"):
            self.assertTrue(C.neutral_venue(k))
        self.assertTrue(C.neutral_venue("copa_del_rey", "Final"))
        self.assertFalse(C.neutral_venue("copa_del_rey", "Round of 16"))
        self.assertTrue(all(c["max_units"] <= 1 for c in C.COMPETITIONS.values()))
        self.assertTrue(C.rotation_risk("fa_cup", "3rd Round")); self.assertFalse(C.rotation_risk("fa_cup", "Final"))
        self.assertEqual(C.NO_OWN_CUP["laliga2"], "copa_del_rey")
        self.assertNotIn("id", " ".join(map(str, C.COMPETITIONS.values())).lower().replace("idade", ""))   # sin ids hardcodeados


class Resolver(unittest.TestCase):
    ENTRIES = [{"league": {"id": 45, "name": "FA Cup", "type": "Cup"}, "country": {"name": "England"}},
               {"league": {"id": 999, "name": "FA Cup", "type": "Cup"}, "country": {"name": "Wales"}},
               {"league": {"id": 46, "name": "FA Cup Women", "type": "League"}, "country": {"name": "England"}}]

    def test_filters_country_and_type(self):
        self.assertEqual(pick_league(self.ENTRIES, C.COMPETITIONS["fa_cup"])["id"], 45)

    def test_unresolved_is_inactive_and_cached(self):
        store, calls = {}, []
        fetch = lambda p, q: (calls.append(q) or [])                                                    # noqa: E731
        self.assertIsNone(resolve("fa_cup", fetch, store.get, lambda k, v, t: store.__setitem__(k, v)))
        n = len(calls)
        self.assertIsNone(resolve("fa_cup", fetch, store.get, lambda k, v, t: store.__setitem__(k, v)))
        self.assertEqual(len(calls), n)                                                                 # fallo cacheado: sin reintento inmediato

    def test_network_error_is_inactive(self):
        def boom(p, q): raise RuntimeError("sin red")
        with self.assertRaisesRegex(RuntimeError, "sin red"):
            resolve("fa_cup", boom)

    def test_resolved_is_cached(self):
        store = {}
        r = resolve("fa_cup", lambda p, q: self.ENTRIES, store.get, lambda k, v, t: store.__setitem__(k, v))
        self.assertEqual(r["id"], 45); self.assertEqual(store["comp_id:fa_cup"]["id"], 45)


class Top5Rules(unittest.TestCase):
    def cand(self, **k):
        base = dict(match_id=1, sport="nba", league="nba", home="A", away="B", kickoff=NOW + dt.timedelta(hours=5), market="spread", market_label="x",
                    odds=1.91, model_prob=.6, implied_prob=.5, edge_pct=8.0, delta=3.0, reasoning="", n_books=8, missing=[], required=1,
                    delta_history=[1, 1, 1], consistency=1.0, age_minutes=10)
        base.update(k)
        return Candidate(**base)

    def test_missing_critical_data_not_in_top5(self):
        d = WaltersEngine().evaluate(ctx(line=3.0, rl=4.0, missing=["xG"]), 1.91, 1.91, params=ACTIVE)
        self.assertFalse(d.data_complete); self.assertEqual(d.units, 0)
        r = Top5Selector().select([self.cand(data_complete=False), self.cand(match_id=2, missing=["clima"])], now=NOW)
        self.assertEqual(r.picks, [])

    def test_estimated_line_is_incomplete(self):
        d = WaltersEngine().evaluate(ctx(line=3.0, rl=4.0, line_is_estimated=True), 1.91, 1.91, params=ACTIVE)
        self.assertFalse(d.data_complete); self.assertEqual(d.units, 0)

    def test_outlier_and_uncalibrated_excluded(self):
        r = Top5Selector().select([self.cand(edge_pct=15.0), self.cand(match_id=2, calibrated=False)], now=NOW)
        self.assertEqual(r.picks, []); self.assertEqual(r.excluded["outlier_edge>=13%"], 1); self.assertEqual(r.excluded["sin_calibracion"], 1)

    def test_cup_candidate_max_one_unit(self):
        r = Top5Selector().select([self.cand(edge_pct=11.5, max_units=1.0)], now=NOW)
        self.assertEqual(r.picks[0]["units"], 1.0)


class SportCalibrationIsolation(unittest.TestCase):
    def candidate(self, sport, **overrides):
        version = cal.production_engine_version(sport)
        params = {
            "sport": sport, "engine_version": version,
            "A": 0.9, "B": 0.05, "active": True, "n": 750,
            "metrics": {"brier_before": 0.30, "brier_after": 0.25,
                        "logloss_before": 0.80, "logloss_after": 0.70,
                        "n_train": 450, "n_holdout": 300},
            "provenance": {"verified": True, "source": "versioned_production_predictions",
                           "sport": sport, "engine_version": version,
                           "n_versioned": 750, "n_oos": 300},
        }
        params.update(overrides)
        return params

    def test_sport_paths_are_distinct(self):
        self.assertNotEqual(cal.sport_calibration_path("NBA"), cal.sport_calibration_path("SOC"))
        self.assertTrue(cal.sport_calibration_path("NBA").endswith("calibration_nba.json"))
        self.assertTrue(cal.sport_calibration_path("SOC").endswith("calibration_soc.json"))

    def test_valid_sport_file_loads_only_for_matching_sport(self):
        with tempfile.TemporaryDirectory() as d:
            nba_path = os.path.join(d, "nba.json")
            cal.save_params(self.candidate("NBA"), nba_path)
            nba = cal.load_params_for_sport("NBA", nba_path)
            soc = cal.load_params_for_sport("SOC", nba_path)
            self.assertTrue(nba["active"])
            self.assertFalse(soc["active"])
            self.assertIn("incompatible", soc["reason"])

    def test_sport_calibration_rejects_wrong_engine_version(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "nba.json")
            params = self.candidate("NBA", engine_version="old-engine")
            params["provenance"]["engine_version"] = "old-engine"
            with open(path, "w", encoding="utf-8") as stream:
                json.dump(params, stream)
            loaded = cal.load_params_for_sport("NBA", path)
            self.assertFalse(loaded["active"])

    def test_activation_provenance_requires_sport_and_version(self):
        params = self.candidate("NBA")
        self.assertTrue(cal.activation_provenance_ok_for_sport(params, "NBA"))
        self.assertFalse(cal.activation_provenance_ok_for_sport(params, "SOC"))
        params["provenance"]["sport"] = "SOC"
        self.assertFalse(cal.activation_provenance_ok_for_sport(params, "NBA"))


    def test_sport_loader_never_falls_back_to_global_calibration(self):
        with tempfile.TemporaryDirectory() as d:
            global_path = os.path.join(d, "calibration.json")
            missing_sport_path = os.path.join(d, "calibration_nba.json")
            global_params = {
                "A": 0.8, "B": 0.1, "active": True,
                "provenance": {"verified": True, "source": "versioned_production_predictions",
                               "engine_version": cal.PRODUCTION_ENGINE_VERSION, "n_versioned": 750, "n_oos": 300},
                "metrics": {"brier_before": 0.30, "brier_after": 0.25,
                            "logloss_before": 0.80, "logloss_after": 0.70},
            }
            cal.save_params(global_params, global_path)
            loaded = cal.load_params_for_sport("NBA", missing_sport_path)
            self.assertFalse(loaded["active"])

    def test_sport_loader_rejects_candidate_without_holdout_improvement(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "nba.json")
            params = self.candidate("NBA")
            params["metrics"] = {"brier_before": 0.20, "brier_after": 0.20,
                                 "logloss_before": 0.60, "logloss_after": 0.50}
            with open(path, "w", encoding="utf-8") as stream:
                json.dump(params, stream)
            loaded = cal.load_params_for_sport("NBA", path)
            self.assertFalse(loaded["active"])

    def test_sport_save_rejects_cross_sport_candidate(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "soc.json")
            with self.assertRaises(ValueError):
                cal.save_params_for_sport(self.candidate("NBA"), "SOC", path)

    def test_activation_requires_candidate_count_to_match_provenance(self):
        params = self.candidate("NBA")
        params["n"] = 299
        self.assertFalse(cal.activation_provenance_ok_for_sport(params, "NBA"))
        params = self.candidate("NBA")
        params["provenance"]["n_versioned"] = 351
        self.assertFalse(cal.activation_provenance_ok_for_sport(params, "NBA"))

    def test_unsupported_sport_fails_closed(self):
        with self.assertRaises(ValueError):
            cal.load_params_for_sport("TENNIS")


class StrictCalibrationFileValidation(unittest.TestCase):
    def test_load_params_rejects_truthy_string_active_and_boolean_coefficients(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "malformed.json")
            provenance = {
                "verified": True,
                "source": "versioned_production_predictions",
                "engine_version": cal.PRODUCTION_ENGINE_VERSION,
                "n_versioned": 300,
            }
            metrics = {
                "brier_before": 0.3, "brier_after": 0.2,
                "logloss_before": 0.8, "logloss_after": 0.7,
            }
            for payload in (
                {"A": 0.8, "B": 0.1, "active": "false", "provenance": provenance, "metrics": metrics},
                {"A": True, "B": 0.1, "active": True, "provenance": provenance, "metrics": metrics},
                {"A": 0.8, "B": False, "active": True, "provenance": provenance, "metrics": metrics},
                {"A": 0.8, "B": 0.1, "active": True, "provenance": provenance, "metrics": []},
            ):
                with open(path, "w", encoding="utf-8") as stream:
                    json.dump(payload, stream)
                self.assertFalse(cal.load_params(path)["active"])

    def test_save_params_rejects_non_boolean_active_flag_and_boolean_coefficients(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "invalid.json")
            for payload in (
                {"A": 1.0, "B": 0.0, "active": "false"},
                {"A": True, "B": 0.0, "active": False},
                {"A": 1.0, "B": False, "active": False},
            ):
                with self.assertRaises(ValueError):
                    cal.save_params(payload, path)


    def test_edge_exclusion_diagnostic_uses_requested_threshold(self):
        candidate = Candidate(
            match_id=99, sport="nba", league="nba", home="A", away="B",
            kickoff=NOW + dt.timedelta(hours=2), market="spread", market_label="x",
            odds=1.91, model_prob=.55, implied_prob=.5, edge_pct=2.5,
            delta=2.0, reasoning="", calibrated=True, data_complete=True,
        )
        result = Top5Selector().select([candidate], now=NOW, min_edge=3.0)
        self.assertEqual(result.excluded["edge<3%"], 1)


    def test_load_params_rejects_impossible_oos_metrics(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "invalid_metrics.json")
            provenance = {
                "verified": True,
                "source": "versioned_production_predictions",
                "engine_version": cal.PRODUCTION_ENGINE_VERSION,
                "n_versioned": 300,
            }
            invalid_metrics = (
                {"brier_before": 0.2, "brier_after": -0.1, "logloss_before": 0.6, "logloss_after": 0.5},
                {"brier_before": 0.2, "brier_after": 1.2, "logloss_before": 0.6, "logloss_after": 0.5},
                {"brier_before": 0.2, "brier_after": 0.1, "logloss_before": 0.6, "logloss_after": -0.1},
                {"brier_before": 0.2, "brier_after": 0.1, "logloss_before": 0.6},
            )
            for metrics in invalid_metrics:
                with open(path, "w", encoding="utf-8") as stream:
                    json.dump({
                        "A": 0.8, "B": 0.1, "active": True,
                        "provenance": provenance, "metrics": metrics,
                    }, stream)
                self.assertFalse(cal.load_params(path)["active"])

    def test_save_params_requires_valid_oos_metrics_for_activation(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "invalid_active.json")
            with self.assertRaisesRegex(ValueError, "valid OOS metrics"):
                cal.save_params({
                    "A": 0.8, "B": 0.1, "active": True,
                    "provenance": {
                        "verified": True,
                        "source": "versioned_production_predictions",
                        "engine_version": cal.PRODUCTION_ENGINE_VERSION,
                        "n_versioned": 300,
                    },
                    "metrics": {
                        "brier_before": 0.2, "brier_after": -1,
                        "logloss_before": 0.6, "logloss_after": 0.5,
                    },
                }, path)

if __name__ == "__main__":
    unittest.main()
