"""v6.1: escala de unidades por Edge, JWT, refresh, combo y health (sin red, sin BD)."""
import datetime as dt
import unittest

import jwt as pyjwt

import tests._shims  # noqa: F401

from app.healthcore import age_check, compute_global_status                          # noqa: E402
from app.auth.jwt_handler import (RefreshView, TokenError, create_access_token, decide_refresh, decode_access_token,  # noqa: E402
                                  hash_token, new_refresh_token)
from app.engine.combo import Leg, select_combo, WARNING                              # noqa: E402
from app.engine.walters import calcular_stake, units_for_edge                        # noqa: E402

NOW = dt.datetime(2026, 12, 12, 12, 0, tzinfo=dt.timezone.utc)
S = "x" * 40
KW = dict(secret=S, issuer="wolfedge", audience="wolfedge-web")


class Units(unittest.TestCase):
    def test_scale(self):
        cases = {None: 0, 0: 0, 5.49: 0, 5.5: .5, 6.9: .5, 7.0: 1, 8.9: 1, 9.0: 1.5, 10.9: 1.5, 11.0: 2, 11.99: 2, 12.0: 0, 12.9: 0, 13.0: 0, 15.0: 0, 99: 0}   # >=12 % = outlier = 0u
        for e, u in cases.items():
            self.assertEqual(units_for_edge(e), u, e)

    def test_stake_cap(self):
        r = calcular_stake(11.5, 1000, odds=3.0, model_prob=.9)
        self.assertEqual(r["units"], 2.0)
        self.assertEqual(r["amount"], 20.0)
        self.assertEqual(calcular_stake(50, 1000)["units"], 0)       # outlier: no se apuesta
        self.assertLessEqual(r["kelly_fraction_pct"], 3.0)
        self.assertEqual(calcular_stake(4, 1000)["amount"], 0)


class Jwt(unittest.TestCase):
    def tok(self, **k):
        return create_access_token(email="a@b.co", role="admin", now=k.pop("now", None), **{**KW, **k})

    def test_roundtrip(self):
        c = decode_access_token(self.tok(), **KW)
        self.assertEqual((c["sub"], c["role"]), ("a@b.co", "admin"))

    def test_rejects(self):
        with self.assertRaises(TokenError):
            decode_access_token(self.tok(audience="otro"), **KW)
        with self.assertRaises(TokenError):
            decode_access_token(self.tok(issuer="otro"), **KW)
        with self.assertRaises(TokenError):
            decode_access_token(self.tok(now=NOW - dt.timedelta(hours=2)), **KW)
        with self.assertRaises(TokenError):
            decode_access_token(self.tok() + "x", **KW)

    def test_algorithm_is_pinned(self):
        now = dt.datetime.now(dt.timezone.utc)
        p = {"sub": "a@b.co", "role": "admin", "iss": "wolfedge", "aud": "wolfedge-web", "iat": now, "exp": now + dt.timedelta(minutes=5), "typ": "access"}
        with self.assertRaises(TokenError):
            decode_access_token(pyjwt.encode(p, S, algorithm="HS512"), **KW)                  # otro algoritmo
        with self.assertRaises(TokenError):
            decode_access_token(pyjwt.encode(p, None, algorithm="none"), **KW)                # alg=none

    def test_refresh_type_not_accepted_as_access(self):
        now = dt.datetime.now(dt.timezone.utc)
        p = {"sub": "a@b.co", "iss": "wolfedge", "aud": "wolfedge-web", "iat": now, "exp": now + dt.timedelta(minutes=5), "typ": "refresh"}
        with self.assertRaises(TokenError):
            decode_access_token(pyjwt.encode(p, S, algorithm="HS256"), **KW)

    def test_refresh_decision(self):
        fut, past = NOW + dt.timedelta(days=1), NOW - dt.timedelta(days=1)
        self.assertEqual(decide_refresh(None, NOW), "invalid")
        self.assertEqual(decide_refresh(RefreshView(False, fut, True), NOW), "ok")
        self.assertEqual(decide_refresh(RefreshView(True, fut, True), NOW), "reuse")       # reutilización → se revoca la familia
        self.assertEqual(decide_refresh(RefreshView(False, past, True), NOW), "expired")
        self.assertEqual(decide_refresh(RefreshView(False, fut, False), NOW), "inactive")  # usuario suspendido

    def test_refresh_tokens_are_random_and_hashed(self):
        a, b = new_refresh_token(), new_refresh_token()
        self.assertNotEqual(a, b)
        self.assertEqual(len(hash_token(a)), 64)
        self.assertNotIn(a, hash_token(a))


def leg(i, home, away, prob=.6, odds=1.95, edge=6.0, sport="nba", league="nba", conf=70, delta=3):
    return Leg(i, sport, league, home, away, "h2h", f"Gana {home}", odds, prob, edge, delta, conf)


class Combo(unittest.TestCase):
    def test_not_enough(self):
        r = select_combo([leg(1, "A", "B")])
        self.assertIsNone(r["combo"])
        self.assertEqual(r["message"], "Hoy no hay combinada validada. Solo 1 picks pasaron los filtros; se necesitan al menos 2.")

    def test_same_match_or_team_never_together(self):
        r = select_combo([leg(1, "A", "B"), leg(1, "A", "B"), leg(2, "A", "C")])
        self.assertIsNone(r["combo"])

    def test_picks_valid_combo_1u(self):
        r = select_combo([leg(1, "A", "B", sport="nba"), leg(2, "C", "D", sport="nfl", league="nfl"), leg(3, "E", "F", sport="soccer", league="epl")])
        c = r["combo"]
        self.assertIsNotNone(c)
        self.assertEqual(c["units"], 1.0)
        self.assertGreaterEqual(c["combined_edge_pct"], 5.0)
        self.assertTrue(2 <= c["n_legs"] <= 5)
        ms = [l["match_id"] for l in c["legs"]]
        self.assertEqual(len(ms), len(set(ms)))
        self.assertEqual(r["warning"], WARNING)

    def test_min_combined_edge(self):
        r = select_combo([leg(1, "A", "B", prob=.52, odds=1.9, edge=3.1), leg(2, "C", "D", prob=.52, odds=1.9, edge=3.1)])
        self.assertIsNone(r["combo"])
        self.assertIn("edge combinado", r["message"])

    def test_leg_filters(self):
        r = select_combo([leg(1, "A", "B", edge=2.0), leg(2, "C", "D", conf=40), leg(3, "E", "F", delta=-1)])
        self.assertEqual(r["n_candidates"], 0)


class Health(unittest.TestCase):
    def ok(self):
        return {"status": "ok"}

    def checks(self, **k):
        c = {"database": "ok", "redis": "ok", "celery_worker": self.ok(), "last_top5_generation": self.ok(), "last_odds_refresh": self.ok()}
        c.update(k)
        return c

    def test_status(self):
        self.assertEqual(compute_global_status(self.checks()), "healthy")
        self.assertEqual(compute_global_status(self.checks(database="fail: x")), "unhealthy")
        self.assertEqual(compute_global_status(self.checks(redis="fail: x")), "unhealthy")
        self.assertEqual(compute_global_status(self.checks(celery_worker={"status": "stale"})), "degraded")
        self.assertEqual(compute_global_status(self.checks(last_top5_generation={"status": "stale"})), "degraded")
        self.assertEqual(compute_global_status(self.checks(last_top5_generation={"status": "never"})), "degraded")

    def test_v7_without_redis(self):
        c = {"database": "ok", "redis": "disabled", "cron_scheduler": self.ok(), "last_top5_generation": self.ok(), "last_odds_refresh": self.ok()}
        self.assertEqual(compute_global_status(c), "healthy")
        c.pop("redis")
        self.assertEqual(compute_global_status(c), "healthy")
        self.assertEqual(compute_global_status({**c, "cron_scheduler": {"status": "stale"}}), "degraded")   # cron-job.org dejó de llamar
        self.assertEqual(compute_global_status({**c, "last_top5_generation": {"status": "stale"}}), "degraded")
        self.assertEqual(compute_global_status({**c, "database": "fail: x"}), "unhealthy")
        self.assertEqual(compute_global_status({**c, "redis": "fail: x"}), "unhealthy")                     # Redis configurado y caído

    def test_age_thresholds(self):
        m = lambda x: NOW - dt.timedelta(minutes=x)                                        # noqa: E731
        self.assertEqual(age_check(m(9), dt.timedelta(minutes=10), NOW)["status"], "ok")
        self.assertEqual(age_check(m(11), dt.timedelta(minutes=10), NOW)["status"], "stale")
        self.assertEqual(age_check(NOW - dt.timedelta(hours=27), dt.timedelta(hours=26), NOW)["status"], "stale")
        self.assertEqual(age_check(None, dt.timedelta(hours=26), NOW)["status"], "never")


if __name__ == "__main__":
    unittest.main()
