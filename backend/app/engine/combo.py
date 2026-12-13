"""Combinada del Día (parlay 2–5 patas).

Reglas:
  * Candidatas = pool validado: Delta > 0, edge ≥ LEG_EDGE, datos completos, confianza ≥ media, cuota REAL del proveedor.
  * Correlación: nunca dos patas del mismo partido ni del mismo equipo; mismo deporte+liga penaliza (×0.9 por par).
  * Prob. combinada = producto de probabilidades del modelo; cuota combinada = producto de cuotas.
  * Edge combinado (pp) = (prob − 1/cuota) × 100; EV = prob × cuota − 1.
  * Factor por nº de patas [1.0, 0.95, 0.88, 0.80] para 2,3,4,5 patas. Edge combinado mínimo 5 pp.
  * Siempre 1u. Nunca se llama "segura". NO apuesta: solo recomienda.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Optional

MIN_LEGS, MAX_LEGS = 2, 5
LEG_EDGE = 3.0
MIN_COMBINED_EDGE = 5.0
DECAY = [1.0, 0.95, 0.88, 0.80]
SAME_LEAGUE_PENALTY = 0.9
POOL_SIZE = 16
WARNING = "Las combinadas multiplican la varianza. Una racha negativa es normal incluso con Edge positivo."


@dataclass
class Leg:
    match_id: int
    sport: str
    league: str
    home: str
    away: str
    market: str
    tip: str
    odds: float
    prob: float
    edge_pct: float
    delta: float
    confidence: float
    kickoff: str = ""
    sources: list = field(default_factory=list)

    def teams(self):
        return {(self.sport, self.home), (self.sport, self.away)}


def legs_from_pool(pool: list) -> list:
    """pool = [(Candidate, conf_dict)] de Top5Selector.select(...).pool"""
    out = []
    for c, conf in pool:
        if c.odds and c.model_prob and c.odds > 1:
            out.append(Leg(c.match_id, c.sport, c.league, c.home, c.away, c.market, c.market_label, float(c.odds), float(c.model_prob),
                           float(c.edge_pct), float(c.delta), float(conf["score"]), c.kickoff.isoformat() if c.kickoff else "", list(c.sources)))
    return out


def compatible(a: Leg, b: Leg) -> bool:
    return a.match_id != b.match_id and not (a.teams() & b.teams())


def select_combo(legs: list, *, min_combined_edge: float = MIN_COMBINED_EDGE, leg_edge: float = LEG_EDGE, min_conf: float = 50.0) -> dict:
    ok = [l for l in legs if l.edge_pct >= leg_edge and l.delta > 0 and l.confidence >= min_conf and l.odds > 1 and 0 < l.prob < 1]
    if len(ok) < MIN_LEGS:
        return {"combo": None, "n_candidates": len(ok), "message": f"Hoy no hay combinada validada. Solo {len(ok)} picks pasaron los filtros; se necesitan al menos {MIN_LEGS}.", "warning": WARNING}
    pool = sorted(ok, key=lambda l: l.edge_pct * l.confidence, reverse=True)[:POOL_SIZE]
    best, tested = None, 0
    for n in range(MIN_LEGS, MAX_LEGS + 1):
        for combo in itertools.combinations(pool, n):
            if not all(compatible(a, b) for a, b in itertools.combinations(combo, 2)):
                continue
            tested += 1
            p = 1.0
            o = 1.0
            for l in combo:
                p *= l.prob
                o *= l.odds
            pen = 1.0
            for a, b in itertools.combinations(combo, 2):
                if (a.sport, a.league) == (b.sport, b.league):
                    pen *= SAME_LEAGUE_PENALTY
            edge = (p - 1 / o) * 100
            score = edge * DECAY[n - 2] * pen
            if best is None or score > best["score"]:
                best = {"legs": combo, "prob": p, "odds": o, "edge": edge, "ev": p * o - 1, "score": score, "penalty": pen}
    if best is None:
        return {"combo": None, "n_candidates": len(ok), "message": f"Hoy no hay combinada validada. Hay {len(ok)} picks, pero todos comparten partido o equipo.", "warning": WARNING}
    if best["edge"] < min_combined_edge:
        return {"combo": None, "n_candidates": len(ok), "message": f"Hoy no hay combinada validada. La mejor combinación tiene edge combinado {best['edge']:.1f} % (mínimo {min_combined_edge:g} %).", "warning": WARNING}
    return {"combo": {"legs": [l.__dict__ | {"probability": round(l.prob, 4)} for l in best["legs"]], "n_legs": len(best["legs"]),
                      "combined_probability": round(best["prob"], 4), "combined_odds": round(best["odds"], 2), "combined_edge_pct": round(best["edge"], 1),
                      "ev_per_unit": round(best["ev"], 3), "units": 1.0, "same_league_penalty": round(best["penalty"], 3), "combinations_tested": tested},
            "n_candidates": len(ok), "message": None, "warning": WARNING}
