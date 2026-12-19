import datetime as dt
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts"))
import ledger as L  # noqa: E402

NOW = dt.datetime(2026, 12, 19, 12, 0, tzinfo=dt.timezone.utc)
RATE = {"NFL": {"Eagles": 1.0, "Seahawks": 5.0}}


def slate(line=11.5, est=False):
    g = {"l": "nfl", "s": "NFL", "d": "2026-12-19", "t": "17:00", "h": "Eagles", "a": "Seahawks", "line": line, "est": est, "temp": 40, "p": [15, 85]}
    return {"tz": -5, "ratings": RATE, "meta": {"inj_ok": {"NFL": True}}, "games": [g]}


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        L.DATA, L.LED = self.t, os.path.join(self.t, "ledger")

    def entries(self):
        return json.load(open(os.path.join(L.LED, "2026-12.json")))["entries"]


class Grade(unittest.TestCase):
    def test_spread_and_push(self):
        self.assertEqual(L.grade("home", 3.5, 20, 23), 1.0)       # local +3.5 pierde por 3 => cubre
        self.assertEqual(L.grade("away", 3.5, 20, 23), -1.0)
        self.assertEqual(L.grade("home", -3, 23, 20), 0.0)        # push
        self.assertEqual(L.grade("home", -3, 24, 20), 1.0)

    def test_quarter_lines(self):
        self.assertEqual(L.grade("home", 0.25, 1, 1), 0.5)        # empate con +0.25: media ganada
        self.assertEqual(L.grade("home", -0.25, 1, 1), -0.5)
        self.assertEqual(L.grade("away", 0.75, 1, 2), 0.5)       # visitante -0.75 gana por 1: mitad push, mitad gana
        self.assertEqual(L.units_of(1.0), round(L.ODDS_ASSUMED - 1, 3))
        self.assertEqual(L.units_of(-1.0), -1.0)


class Flow(Base):
    def test_register_lock_and_close_line(self):
        L.run(now=NOW, slate=slate(), results={}, fallbacks=[])
        e = self.entries()[0]
        self.assertEqual(e["tier"], "oficial")
        self.assertEqual(e["stake"], 0.0)
        self.assertEqual(e["result"]["status"], "pendiente")
        for k in ("hash", "registered_at", "p_raw", "delta", "flags", "pick", "line_source"):
            self.assertIn(k, e)
        h, side, reg = e["hash"], e["side"], e["registered_at"]
        L.run(now=NOW + dt.timedelta(hours=1), slate=slate(line=10.5), results={}, fallbacks=[])
        e2 = self.entries()[0]
        self.assertEqual((e2["hash"], e2["side"], e2["registered_at"], e2["line_home"]), (h, side, reg, 11.5))   # bloqueado
        self.assertEqual(e2["close"]["line_home"], 10.5)                                                          # solo cambia el cierre
        self.assertEqual(len(self.entries()), 1)

    def test_settle_with_espn(self):
        L.run(now=NOW, slate=slate(), results={}, fallbacks=[])
        res = {"nfl": {"1": ["2026-12-19T22:00Z", "Eagles", "Seahawks", 17, 24, 0]}}
        L.run(now=NOW + dt.timedelta(hours=14), slate={"tz": -5, "ratings": RATE, "games": []}, results=res, fallbacks=[])
        e = self.entries()[0]
        self.assertIn(e["result"]["status"], ("ganada", "perdida"))
        self.assertEqual(e["result"]["score"], "17-24")
        self.assertEqual(e["result"]["sources"], ["espn"])
        s = json.load(open(os.path.join(L.DATA, "ledger_summary.json")))
        self.assertEqual(s["total"]["liquidados"], 1)

    def test_fallback_source_and_dispute(self):
        L.run(now=NOW, slate=slate(), results={}, fallbacks=[])
        later = NOW + dt.timedelta(hours=14)
        fb = [("a", lambda d, s: [dict(home="Philadelphia Eagles", away="Seattle Seahawks", hs=17, as_=24)]), ("b", lambda d, s: [dict(home="Philadelphia Eagles", away="Seattle Seahawks", hs=17, as_=23)])]
        L.run(now=later, slate={"tz": -5, "ratings": RATE, "games": []}, results={}, fallbacks=fb)
        self.assertEqual(self.entries()[0]["result"]["status"], "disputado")      # discrepan => no cuenta
        e = self.entries()[0]
        e["result"] = {"status": "pendiente"}
        L.settle(e, {}, {}, later, fallbacks=fb[:1])
        self.assertEqual(e["result"]["sources"], ["a"])
        self.assertIn(e["result"]["status"], ("ganada", "perdida"))

    def test_no_line_no_entry_and_estimated_is_reference(self):
        L.run(now=NOW, slate=slate(line=None), results={}, fallbacks=[])
        self.assertEqual(self.entries() if os.path.exists(os.path.join(L.LED, "2026-12.json")) else [], [])
        L.run(now=NOW, slate=slate(est=True), results={}, fallbacks=[])
        e = self.entries()[0]
        self.assertEqual(e["tier"], "referencia")
        self.assertIn("linea_real", e["missing"])
        self.assertFalse(e["flags"]["data_completeness"])

    def test_past_kickoff_not_registered(self):
        L.run(now=NOW + dt.timedelta(hours=12), slate=slate(), results={}, fallbacks=[])
        self.assertFalse(os.path.exists(os.path.join(L.LED, "2026-12.json")) and self.entries())


if __name__ == "__main__":
    unittest.main()
