import os
import tests._shims  # noqa: F401
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.engine.poisson import btts_prob, expected_goals, over_prob, result_probs  # noqa: E402
from app.engine.walters import (GameContext, Injury, TeamState, WaltersEngine, Weather, scale)  # noqa: E402


def ctx(**kw):
    home = TeamState("Local", rating=kw.pop("rl", 3.0))
    away = TeamState("Visita", rating=kw.pop("rv", 2.0))
    return GameContext(sport=kw.pop("sport", "NFL"), home=home, away=away,
                       line_home_margin=kw.pop("line", 0.0), **kw)


class Engine(unittest.TestCase):
    def setUp(self):
        self.e = WaltersEngine()

    def test_delta_formula(self):
        self.assertAlmostEqual(self.e.calcular_delta(5, [2.5], 3, [0.4], 3.5), 0.6)

    def test_home_advantage_and_value_on_home(self):
        c = ctx(line=0.0)           # margen previsto = 3-2+2.5 = 3.5 ; casa espera 0
        d = self.e.evaluate(c)
        self.assertEqual(d.side, "home")
        self.assertAlmostEqual(d.delta_home, 3.5)
        self.assertEqual(d.units, 0)        # sin Platt activo ni cuotas reales no hay stake (el Delta solo da dirección)
        self.assertFalse(d.data_complete)

    def test_value_on_away_when_line_too_big(self):
        d = self.e.evaluate(ctx(line=8.0))    # margen 3.5 vs 8 -> delta -4.5
        self.assertEqual(d.side, "away")
        self.assertEqual(d.units, 0)

    def test_no_bet_when_marginal(self):
        d = self.e.evaluate(ctx(line=3.0))    # delta 0.5 < 1.0
        self.assertEqual((d.side, d.units), ("none", 0))

    def test_units_bounds(self):
        self.assertEqual(self.e.stake_units(0.5, "NFL"), 0)
        self.assertEqual(self.e.stake_units(1.5, "NFL"), 1)
        self.assertEqual(self.e.stake_units(4.0, "NFL"), 2)
        self.assertEqual(self.e.stake_units(6.0, "NFL"), 3)
        # el mismo delta relativo en fútbol (sd menor) da las mismas unidades
        self.assertEqual(self.e.stake_units(6.0 * scale("SOC"), "SOC"), 3)

    def test_qb_out_uses_backup(self):
        c = ctx(line=3.5)
        c.away.injuries = [Injury("QB Visita", "out", is_qb=True, value=9.5, backup_value=3.0)]
        adjs = self.e.adjustments(c)
        qb = [a for a in adjs if a.key == "qb"][0]
        self.assertEqual(qb.team, "away")
        self.assertAlmostEqual(qb.points, -6.5)

    def test_qb_status_multipliers(self):
        for st, mult in (("doubtful", .8), ("questionable", .4), ("probable", .1)):
            c = ctx()
            c.home.injuries = [Injury("QB", st, is_qb=True, value=6.0, backup_value=0.0)]
            qb = [a for a in self.e.adjustments(c) if a.key == "qb"][0]
            self.assertAlmostEqual(qb.points, -6.0 * mult)

    def test_non_qb_out_and_doubtful(self):
        c = ctx()
        c.home.injuries = [Injury("A", "out", value=2.0), Injury("B", "doubtful", value=2.0)]
        pts = sum(a.points for a in self.e.adjustments(c) if a.key == "lesion")
        self.assertAlmostEqual(pts, -3.0)

    def test_weather_only_outdoor_and_dome_visitor(self):
        c = ctx(weather=Weather(temp_f=18))
        c.away.home_is_dome = True
        self.assertAlmostEqual([a for a in self.e.adjustments(c) if a.key == "clima"][0].points, -1.0)
        c.stadium_closed = True
        self.assertFalse([a for a in self.e.adjustments(c) if a.key == "clima"])
        n = ctx(sport="NBA", weather=Weather(temp_f=10))
        n.away.home_is_dome = True
        self.assertFalse([a for a in self.e.adjustments(n) if a.key == "clima"])

    def test_travel_east(self):
        c = ctx(away_tz_shift_east=3)
        a = [x for x in self.e.adjustments(c) if x.key == "viaje"][0]
        self.assertEqual((a.team, a.points), ("home", 0.4))
        self.assertFalse([x for x in self.e.adjustments(ctx(away_tz_shift_east=1)) if x.key == "viaje"])

    def test_rest_and_bounce(self):
        c = ctx()
        c.home.rest_days, c.away.rest_days = 3, 7
        a = [x for x in self.e.adjustments(c) if x.key == "descanso"][0]
        self.assertEqual((a.team, a.points), ("away", 0.8))
        c2 = ctx()
        c2.away.last_margin = -31
        b = [x for x in self.e.adjustments(c2) if x.key == "rebote"][0]
        self.assertEqual((b.team, b.points), ("away", 0.8))

    def test_no_vig(self):
        p = WaltersEngine.no_vig([1.91, 1.91])
        self.assertAlmostEqual(p[0], 0.5)
        p = WaltersEngine.no_vig([1.5, 3.0])
        self.assertAlmostEqual(sum(p), 1.0)
        self.assertGreater(p[0], p[1])

    def test_missing_ratings(self):
        c = ctx()
        c.home.rating = None
        self.assertEqual(self.e.evaluate(c).side, "none")

    def test_power_ratings_recover_order(self):
        random.seed(3)
        true = {"A": 8, "B": 3, "C": 0, "D": -4, "E": -8}
        games = []
        import itertools
        for h, a in itertools.permutations(true, 2):
            for _ in range(3):
                games.append((h, a, round(true[h] - true[a] + 2.5 + random.gauss(0, 7)), False))
        r, hfa = WaltersEngine.power_ratings(games, "NFL")
        order = sorted(r, key=r.get, reverse=True)
        self.assertEqual((order[0], order[-1]), ("A", "E"))
        self.assertTrue(1.0 < hfa < 4.5)
        idx = WaltersEngine.rating_index(r)
        self.assertEqual((max(idx.values()), min(idx.values())), (10.0, -10.0))

    def test_poisson(self):
        lh, la = expected_goals(1.8, 1.0, 1.2, 1.4)
        h, d, a = result_probs(lh, la)
        self.assertAlmostEqual(h + d + a, 1.0, places=3)
        self.assertTrue(0 < over_prob(lh, la) < 1 and 0 < btts_prob(lh, la) < 1)
        self.assertGreater(over_prob(3.0, 2.5), over_prob(1.0, 1.0))


    def test_poisson_result_probabilities_are_symmetric_and_normalized(self):
        home, draw, away = result_probs(8.0, 1.0)
        away_swapped, draw_swapped, home_swapped = result_probs(1.0, 8.0)
        self.assertAlmostEqual(home, home_swapped, places=8)
        self.assertAlmostEqual(away, away_swapped, places=8)
        self.assertAlmostEqual(draw, draw_swapped, places=8)
        self.assertAlmostEqual(home + draw + away, 1.0, places=10)

if __name__ == "__main__":
    unittest.main()
