"""Top 5 del Día — selector puro (sin BD ni red), probado con tests unitarios.

COMPLIANCE: Este módulo NO ejecuta apuestas. Solo genera recomendaciones
basadas en la fórmula Walters. Respetar los Términos de Servicio de cada
proveedor de datos. Para uso comercial, obtener licencias oficiales.

Algoritmo (6 pasos de la especificación):
 1. Candidatos: delta > 0 y partido dentro de la ventana (36 h).
 2. Calidad: descarta edge < 5.5 %, confianza < "media" (score < 50) y datos incompletos (no se inventan valores).
 3. Confianza 0-100: completitud 30 % · estabilidad del delta 25 % · liquidez 20 % · consistencia H2H/tendencias 15 % · frescura 10 %.
 4. Diversificación: máx. 2 por deporte, 1 por liga, 2 por mercado (y 1 por partido). Si faltan, se permite un 3.º del
    mismo deporte (con advertencia) y, al final, candidatos con delta < 1.5 marcados "baja confianza (delta < 1.5)".
 5. Orden: delta * confianza/100, desempate por edge.
 6. Unidades por Edge: 5.5–7 % -> 0.5u; 7–9 % -> 1u; 9–11 % -> 1.5u; 11–13 % -> 2u; >=13 % -> outlier y 0u. Copas: máximo 1u.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Optional

MIN_EDGE = 5.5          # v6.1: por debajo de 5.5 % la escala de unidades da 0u (no apostar)
MIN_CONF = 50.0
MAX_PER_SPORT, MAX_PER_LEAGUE, MAX_PER_MARKET = 2, 1, 2
WEIGHTS = {"completeness": 30, "stability": 25, "liquidity": 20, "consistency": 15, "freshness": 10}


@dataclass
class Candidate:
    match_id: int
    sport: str                       # nfl | nba | mlb | soccer
    league: str
    home: str
    away: str
    kickoff: dt.datetime
    market: str                      # spread | h2h | totals
    market_label: str
    odds: Optional[float]
    model_prob: Optional[float]
    implied_prob: Optional[float]
    edge_pct: Optional[float]
    delta: float                     # ya en puntos equivalentes NFL (comparable entre deportes)
    reasoning: str
    n_books: int = 0
    missing: list = field(default_factory=list)       # datos requeridos que faltan
    required: int = 1                                  # nº de datos requeridos
    delta_history: list = field(default_factory=list)  # últimas actualizaciones (más reciente al final)
    consistency: Optional[float] = None                # 0-1 (alineación con H2H/tendencias); None = sin datos
    age_minutes: float = 0.0                           # antigüedad del dato más viejo usado
    sources: list = field(default_factory=list)
    evidence: dict = field(default_factory=dict)
    max_units: float = 3.0                             # 1.0 en copas/supercopas
    data_complete: bool = True                         # False => no entra en Top5 ni en Combo
    calibrated: bool = True                            # False => el edge no es fiable (sin Platt activo)


def units_for(edge_pct: float, max_units: float = 3.0) -> float:
    """Unidades por Edge con guardrails (≥12 % = outlier = 0; copas máx. 1u). Ver calibration.units_for_edge."""
    from .calibration import units_for_edge
    return units_for_edge(edge_pct, max_units)


def confidence(c: Candidate) -> dict:
    comp = max(0.0, 1 - len(c.missing) / max(c.required, 1))
    hist = c.delta_history[-3:]
    stab = sum(1 for d in hist if d > 0) / 3 if hist else 0.0
    liq = min(c.n_books / 8, 1.0)
    cons = 0.5 if c.consistency is None else c.consistency
    fresh = 1.0 if c.age_minutes <= 120 else max(0.0, 1 - (c.age_minutes - 120) / 360)
    parts = {"completeness": comp, "stability": stab, "liquidity": liq, "consistency": cons, "freshness": fresh}
    score = sum(WEIGHTS[k] * v for k, v in parts.items())
    return {"score": round(score, 1), "parts": {k: round(v, 2) for k, v in parts.items()},
            "label": "alta" if score >= 70 else "media" if score >= MIN_CONF else "baja"}


@dataclass
class TopResult:
    picks: list
    warnings: list
    n_candidates: int
    excluded: dict
    pool: list = field(default_factory=list)      # [(Candidate, confidence)] validados (para la Combinada)


class Top5Selector:
    def __init__(self, hours: int = 36, size: int = 5):
        self.hours, self.size = hours, size

    def select(self, cands: list, now: Optional[dt.datetime] = None, min_units: float = 0.5, min_edge: float = MIN_EDGE) -> TopResult:
        now = now or dt.datetime.now(dt.timezone.utc)
        edge_exclusion_key = f"edge<{min_edge:g}%"
        ex: dict = {"delta<=0": 0, "fuera_de_ventana": 0, edge_exclusion_key: 0, "sin_cuota": 0, "datos_incompletos": 0, "confianza_baja": 0, "outlier_edge>=13%": 0, "sin_calibracion": 0}
        incomplete_by_sport: dict = {}
        pool = []
        for c in cands:                                                      # PASO 1
            if c.delta <= 0:
                ex["delta<=0"] += 1; continue
            if not (now <= c.kickoff <= now + dt.timedelta(hours=self.hours)):
                ex["fuera_de_ventana"] += 1; continue
            if c.edge_pct is None or c.odds is None:                         # PASO 2
                ex["sin_cuota"] += 1; continue
            if c.edge_pct >= 13.0:                                           # outlier: posible error de datos, no se apuesta
                ex["outlier_edge>=13%"] += 1; continue
            if not c.calibrated:
                ex["sin_calibracion"] += 1; continue
            if not c.data_complete:
                ex["datos_incompletos"] += 1; continue
            if c.edge_pct < min_edge:
                ex[edge_exclusion_key] += 1; continue
            if c.missing:
                ex["datos_incompletos"] += 1
                incomplete_by_sport.setdefault(c.sport, set()).update(c.missing); continue
            conf = confidence(c)                                              # PASO 3
            if conf["score"] < MIN_CONF:
                ex["confianza_baja"] += 1; continue
            pool.append((c, conf))
        score = lambda cc: (cc[0].delta * cc[1]["score"] / 100, cc[0].edge_pct)       # noqa: E731
        pool.sort(key=score, reverse=True)
        main = [x for x in pool if x[0].delta >= 1.5]
        filler = [x for x in pool if x[0].delta < 1.5]
        warnings: list = []
        chosen: list = []                                                     # (cand, conf, flag)

        def can(c, sport_cap):
            return (sum(p[0].match_id == c.match_id for p in chosen) == 0 and
                    sum(p[0].sport == c.sport for p in chosen) < sport_cap and
                    sum(p[0].league == c.league for p in chosen) < MAX_PER_LEAGUE and
                    sum(p[0].market == c.market for p in chosen) < MAX_PER_MARKET)

        for x in main:                                                        # PASO 4
            if len(chosen) < self.size and can(x[0], MAX_PER_SPORT):
                chosen.append((*x, None))
        for x in main + filler:
            if len(chosen) >= self.size:
                break
            if any(p[0] is x[0] for p in chosen):
                continue
            if x[0].delta >= 1.5 and can(x[0], MAX_PER_SPORT + 1):
                chosen.append((*x, "tercer pick del mismo deporte (único modo de completar 5)"))
        for x in filler:
            if len(chosen) >= self.size:
                break
            if not any(p[0] is x[0] for p in chosen) and can(x[0], MAX_PER_SPORT + 1):
                chosen.append((*x, "baja confianza (delta < 1.5)"))
        chosen.sort(key=lambda t: (t[0].delta * t[1]["score"] / 100, t[0].edge_pct), reverse=True)   # PASO 5
        picks = []
        for c, conf, flag in chosen:
            u = units_for(c.edge_pct, c.max_units)                                         # PASO 6 (escala por Edge)
            if u <= 0 or u < min_units:
                continue
            picks.append({"rank": len(picks) + 1, "match_id": c.match_id, "sport": c.sport, "league": c.league,
                          "home": c.home, "away": c.away, "kickoff": c.kickoff.isoformat(), "market": c.market_label,
                          "market_key": c.market, "odds": c.odds, "model_probability": c.model_prob,
                          "implied_probability": c.implied_prob, "edge_pct": round(c.edge_pct, 1), "delta": round(c.delta, 1),
                          "units": u, "confidence": conf["label"] if not flag == "baja confianza (delta < 1.5)" else "baja",
                          "confidence_score": conf["score"], "confidence_parts": conf["parts"], "reasoning": c.reasoning,
                          "sources": c.sources, "evidence": c.evidence, "warning": flag})
            if flag:
                warnings.append(f"#{len(picks)} {c.home}-{c.away}: {flag}")
        if len(picks) < self.size:
            why = [f"{k}: {v}" for k, v in ex.items() if v]
            warnings.append(f"Solo {len(picks)} de {self.size} picks cumplen los filtros de calidad y diversificación"
                            + (f" (descartes → {', '.join(why)})" if why else "") + ".")
        for sp, miss in incomplete_by_sport.items():
            warnings.append(f"{sp}: candidatos excluidos por datos incompletos ({', '.join(sorted(miss))}). No se inventan valores.")
        return TopResult(picks, warnings, len(cands), ex, pool)
