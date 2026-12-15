"""Motor de cálculo estilo Computer Group / Billy Walters.

Módulo puro (solo biblioteca estándar) para poder probarlo sin base de datos ni red.

Convenciones:
  * Todos los márgenes se expresan desde el punto de vista del LOCAL: positivo = el local gana por esa cantidad.
  * `line_home_margin` es el margen que espera la casa: spread del local -3.5  ->  line_home_margin = +3.5.
  * Los pesos de FACTORES están en "puntos NFL"; para otros deportes se escalan por sd / 13.5.
  * Un ajuste con points > 0 FAVORECE al equipo indicado.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import NormalDist
from typing import Iterable, Optional

REF_SD = 13.5

SPORT_CFG = {
    "NFL": {"sd": 13.5, "hfa": 2.5, "cap": 28, "unit": "pts", "outdoor": True},
    "NBA": {"sd": 12.0, "hfa": 2.5, "cap": 25, "unit": "pts", "outdoor": False},
    "MLB": {"sd": 4.4, "hfa": 0.3, "cap": 9, "unit": "carreras", "outdoor": True},
    "SOC": {"sd": 1.6, "hfa": 0.35, "cap": 4, "unit": "goles", "outdoor": True},
    "NHL": {"sd": 2.3, "hfa": 0.25, "cap": 6, "unit": "goles", "outdoor": False},   # pabellón cerrado: sin clima
}

# Pesos del sistema (puntos NFL). Editables: son la parte "documentada" de la fórmula.
FACTORES = {
    "qb_titular_elite": 9.5,
    "qb_promedio": 6.0,
    "qb_suplente_defecto": 3.0,     # valor del suplente si no se conoce
    "localia_moderna": 2.5,         # en otros deportes se usa SPORT_CFG[sport]["hfa"]
    "clima_30f": -0.5,
    "clima_20f": -1.0,
    "viaje_oeste_a_este": 0.4,      # para el rival del que viaja >= 2 husos al este
    "local_mnf_y_viaje": 0.8,       # para el rival del que jugó el lunes noche y viaja
    "rebote_derrota_29": 0.8,       # para el equipo que perdió por >= 29 el partido anterior
    "descanso_corto": 0.8,          # para el rival del equipo con <= 3 días de descanso (juego del jueves)
}

STATUS_QB = {"out": 1.0, "doubtful": 0.8, "questionable": 0.4, "probable": 0.1}
STATUS_OTHER = {"out": 1.0, "doubtful": 0.5, "questionable": 0.2, "probable": 0.0}

from . import calibration as cal
from ..config import competitions as comps

MAX_UNITS = 3
MAX_STAKE_PCT = 3.0     # techo absoluto: 3 % del bankroll (3u), también para Kelly fraccional
KELLY_FRACTION = cal.KELLY_FRACTION


def units_for_edge(edge_pct: Optional[float], max_units: float = MAX_UNITS) -> float:
    """Guardrails: <5.5 → 0 · 5.5–7 → 0.5 · 7–9 → 1 · 9–11 → 1.5 · 11–12 → 2 · ≥12 → 0 (outlier). Techo 3u."""
    return cal.units_for_edge(edge_pct, max_units)


def calcular_stake(edge_pct: Optional[float], bankroll: float, odds: Optional[float] = None, model_prob: Optional[float] = None,
                   max_units: float = MAX_UNITS) -> dict:
    """Stake recomendado (1u = 1 % del bankroll). Kelly fraccional (15 %) solo como referencia y nunca por encima del techo."""
    d = cal.stake_decision(edge_pct, max_units=max_units, odds=odds, p_cal=model_prob, bankroll=bankroll)
    out = {"units": d["units"], "amount": d["amount"], "pct_bankroll": d["units"], "outlier": d["outlier"]}
    if "kelly_fraction_pct" in d:
        out["kelly_fraction_pct"] = d["kelly_fraction_pct"]
    return out


MIN_DELTA = 1.0         # delta mínimo (en puntos NFL) para apostar; por debajo, no hay apuesta


def scale(sport: str) -> float:
    return SPORT_CFG[sport]["sd"] / REF_SD


@dataclass
class Injury:
    player: str
    status: str                       # out / doubtful / questionable / probable
    is_qb: bool = False
    value: float = 0.0                # 0..3 para no-QB con rating conocido; QB: valor del titular
    backup_value: Optional[float] = None


@dataclass
class TeamState:
    name: str
    rating: Optional[float] = None
    injuries: list = field(default_factory=list)
    rest_days: Optional[int] = None
    prev_was_mnf: bool = False
    last_margin: Optional[float] = None   # margen del partido anterior, desde su punto de vista
    home_is_dome: bool = False            # su estadio habitual es cerrado
    qb_tier: str = "promedio"             # "elite" | "promedio"
    news_points: float = 0.0              # ajuste de noticias (ya acotado), + favorece


@dataclass
class Weather:
    temp_f: Optional[float] = None
    wind_mph: Optional[float] = None
    precip_mm: Optional[float] = None


@dataclass
class GameContext:
    sport: str
    home: TeamState
    away: TeamState
    line_home_margin: float
    weather: Optional[Weather] = None
    stadium_closed: bool = False
    away_tz_shift_east: float = 0.0       # horas hacia el este que viaja el visitante
    neutral: bool = False
    competition: Optional[str] = None     # clave de config/competitions.py (copa/supercopa) o None (liga)
    round_name: Optional[str] = None
    line_is_estimated: bool = False       # la línea salió de un moneyline, no de un hándicap real
    missing: list = field(default_factory=list)   # datos críticos ausentes (xG, clima, lesiones...)


@dataclass
class Adj:
    team: str            # "home" | "away"
    key: str
    points: float        # > 0 favorece a `team`
    note: str


@dataclass
class Decision:
    side: str                            # "home" | "away" | "none"
    delta_home: float                    # (rating_ajust_local - rating_ajust_visit) - línea de la casa
    delta_side: float                    # ventaja del lado elegido, siempre >= 0 si hay apuesta
    units: float
    margin_pred: float
    prob_model: Optional[float]
    prob_market: Optional[float]
    edge_pct: Optional[float]
    adjustments: list
    reasoning: str
    p_raw: Optional[float] = None         # Φ(Delta/sd): señal sin calibrar
    p_cal: Optional[float] = None         # Platt(p_raw): la que se compara con la casa
    calibrated: bool = False
    p_implied_novig: Optional[float] = None
    stake: dict = field(default_factory=dict)
    flags: list = field(default_factory=list)
    data_complete: bool = True
    outlier: bool = False
    home_advantage: float = 0.0
    max_units: float = 3.0
    is_cup: bool = False


class WaltersEngine:
    def __init__(self, factores: Optional[dict] = None, min_delta: float = MIN_DELTA):
        self.f = dict(FACTORES)
        if factores:
            self.f.update(factores)
        self.min_delta = min_delta

    # ---------- A) Power ratings ----------
    @staticmethod
    def base_margin(rating_local: float, rating_visitante: float) -> float:
        return rating_local - rating_visitante

    @staticmethod
    def power_ratings(games: Iterable, sport: str, iters: int = 400, lam: float = 2.0, k_hfa: float = 20.0, as_of=None):
        """Ratings por mínimos cuadrados regularizados (Massey con ridge) y ventaja de local estimada.

        games: iterable de (local, visitante, margen_local, neutral[, fecha]).
        as_of: si se indica, SOLO se usan partidos con fecha ESTRICTAMENTE anterior (sin fuga de datos). Exige la fecha en cada partido.
        Devuelve (ratings en puntos, hfa).  `rating_index` los lleva a la escala -10..+10 para mostrarlos.
        """
        cfg = SPORT_CFG[sport]
        games = WaltersEngine.games_before(games, as_of) if as_of is not None else [g[:4] for g in games]
        gs = [(h, a, max(-cfg["cap"], min(cfg["cap"], m)), bool(n)) for h, a, m, n in games]
        if not gs:
            return {}, cfg["hfa"]
        teams = {t for g in gs for t in g[:2]}
        r = {t: 0.0 for t in teams}
        hfa = cfg["hfa"]
        for _ in range(iters):
            acc = {t: [0.0, 0] for t in teams}
            for h, a, m, neu in gs:
                hf = 0.0 if neu else hfa
                acc[h][0] += r[a] + m - hf
                acc[h][1] += 1
                acc[a][0] += r[h] - m + hf
                acc[a][1] += 1
            for t in teams:
                s, n = acc[t]
                r[t] = s / (n + lam)
            res = [m - (r[h] - r[a]) for h, a, m, neu in gs if not neu]
            hfa = (sum(res) + k_hfa * cfg["hfa"]) / (len(res) + k_hfa)
        return {t: round(v, 3) for t, v in r.items()}, round(hfa, 3)

    @staticmethod
    def games_before(games: Iterable, as_of) -> list:
        """Filtro anti-fuga: solo partidos con fecha < as_of (nunca >=). Un partido sin fecha es un error, no se asume."""
        out = []
        for g in games:
            if len(g) < 5 or g[4] is None:
                raise ValueError("as_of exige la fecha en cada partido: (local, visitante, margen, neutral, fecha)")
            if g[4] < as_of:
                out.append(tuple(g[:4]))
        return out

    @staticmethod
    def rating_index(ratings: dict) -> dict:
        """Escala -10..+10 (mejor equipo +10, peor -10) solo para presentación."""
        if not ratings:
            return {}
        hi, lo = max(ratings.values()), min(ratings.values())
        if hi == lo:
            return {t: 0.0 for t in ratings}
        return {t: round(-10 + 20 * (v - lo) / (hi - lo), 1) for t, v in ratings.items()}

    # ---------- B) Game factors ----------
    def adjustments(self, ctx: GameContext) -> list:
        sc = scale(ctx.sport)
        cfg = SPORT_CFG[ctx.sport]
        adjs: list = []
        if not (ctx.neutral or comps.neutral_venue(ctx.competition or "", ctx.round_name)):
            hfa = self.f["localia_moderna"] if ctx.sport == "NFL" else cfg["hfa"]
            adjs.append(Adj("home", "localia", hfa, "ventaja de local"))

        # Lesiones
        for side, team in (("home", ctx.home), ("away", ctx.away)):
            for inj in team.injuries:
                st = (inj.status or "").lower()
                if inj.is_qb:
                    mult = STATUS_QB.get(st, 0.0)
                    if mult <= 0:
                        continue
                    starter = inj.value or (self.f["qb_titular_elite"] if team.qb_tier == "elite" else self.f["qb_promedio"])
                    backup = inj.backup_value if inj.backup_value is not None else self.f["qb_suplente_defecto"]
                    pts = -mult * max(0.0, starter - backup) * sc
                    adjs.append(Adj(side, "qb", pts, f"QB {inj.player} ({st}) sustituido por suplente"))
                else:
                    mult = STATUS_OTHER.get(st, 0.0)
                    if mult <= 0 or inj.value <= 0:
                        continue
                    adjs.append(Adj(side, "lesion", -mult * min(3.0, inj.value) * sc, f"{inj.player} ({st})"))

        # Clima: solo al aire libre; el penalizado es el visitante acostumbrado a estadio cerrado
        w = ctx.weather
        if cfg["outdoor"] and not ctx.stadium_closed and w and w.temp_f is not None and ctx.away.home_is_dome:
            if w.temp_f <= 20:
                adjs.append(Adj("away", "clima", self.f["clima_20f"] * sc, f"{w.temp_f:.0f}°F: visitante de estadio cerrado"))
            elif w.temp_f <= 30:
                adjs.append(Adj("away", "clima", self.f["clima_30f"] * sc, f"{w.temp_f:.0f}°F: visitante de estadio cerrado"))

        # Viaje al este (>= 2 husos): suma al local
        if ctx.away_tz_shift_east >= 2:
            adjs.append(Adj("home", "viaje", self.f["viaje_oeste_a_este"] * sc,
                            f"visitante viaja {ctx.away_tz_shift_east:.0f} husos al este"))

        # Lunes noche + viaje: suma al rival del que viaja
        if ctx.away.prev_was_mnf and abs(ctx.away_tz_shift_east) >= 1:
            adjs.append(Adj("home", "mnf_viaje", self.f["local_mnf_y_viaje"] * sc, "visitante jugó el lunes noche y viaja"))

        # Descanso corto (<= 3 días) frente a rival descansado (>= 6)
        hr, ar = ctx.home.rest_days, ctx.away.rest_days
        if hr is not None and ar is not None:
            if hr <= 3 and ar >= 6:
                adjs.append(Adj("away", "descanso", self.f["descanso_corto"] * sc, f"local con {hr} días de descanso"))
            elif ar <= 3 and hr >= 6:
                adjs.append(Adj("home", "descanso", self.f["descanso_corto"] * sc, f"visitante con {ar} días de descanso"))

        # Rebote tras goleada recibida (umbral escalado)
        thr = 29.0 * sc
        for side, team in (("home", ctx.home), ("away", ctx.away)):
            if team.last_margin is not None and team.last_margin <= -thr:
                adjs.append(Adj(side, "rebote", self.f["rebote_derrota_29"] * sc, f"perdió por {abs(team.last_margin):.0f} el partido anterior"))

        # Noticias (ya acotadas)
        for side, team in (("home", ctx.home), ("away", ctx.away)):
            if team.news_points:
                adjs.append(Adj(side, "noticias", team.news_points * sc, "titulares recientes"))
        return adjs

    # ---------- C) Delta ----------
    @staticmethod
    def calcular_delta(rating_l, ajustes_l, rating_v, ajustes_v, linea_casa) -> float:
        """delta = (rating_aj_local - rating_aj_visit) - linea_casa  (linea_casa = margen esperado del local)."""
        return (rating_l + sum(ajustes_l)) - (rating_v + sum(ajustes_v)) - linea_casa

    def evaluate(self, ctx: GameContext, price_home: Optional[float] = None, price_away: Optional[float] = None,
                 params: Optional[dict] = None, require_calibrated: bool = True) -> Decision:
        """price_*: cuotas decimales del spread (si faltan se asume 1.91 a cada lado: NO es una línea real => dato incompleto).

        Delta = señal direccional. p_raw = Φ(Delta/sd). p_cal = Platt(p_raw). edge = p_cal − p_implied_novig. Stake según guardrails.
        """
        cfg = SPORT_CFG[ctx.sport]
        adjs = self.adjustments(ctx)
        is_cup = comps.is_cup(ctx.competition)
        cup = comps.get(ctx.competition) if is_cup else None
        neutral = ctx.neutral or (is_cup and comps.neutral_venue(ctx.competition, ctx.round_name))
        hfa_used = 0.0 if neutral else (self.f["localia_moderna"] if ctx.sport == "NFL" else cfg["hfa"])
        cap_u = min(float(MAX_UNITS), cup["max_units"]) if cup else float(MAX_UNITS)
        missing = list(ctx.missing)
        if ctx.line_is_estimated:
            missing.append("linea_real")
        if price_home is None or price_away is None:
            missing.append("cuotas_reales")
        base = dict(home_advantage=hfa_used, max_units=cap_u, is_cup=is_cup)
        if ctx.home.rating is None or ctx.away.rating is None:
            return Decision("none", 0.0, 0.0, 0, 0.0, None, None, None, adjs, "Sin power ratings de ambos equipos: no hay apuesta.",
                            data_complete=False, flags=["datos_incompletos: ratings"], **base)
        adj_h = [a.points for a in adjs if a.team == "home"]
        adj_a = [a.points for a in adjs if a.team == "away"]
        margin = (ctx.home.rating + sum(adj_h)) - (ctx.away.rating + sum(adj_a))
        delta_home = margin - ctx.line_home_margin
        side = "home" if delta_home >= 0 else "away"
        d_side = abs(delta_home)
        ph, pa = price_home or 1.91, price_away or 1.91
        p_imp = self.no_vig([ph, pa])[0 if side == "home" else 1]
        p_raw = NormalDist().cdf(d_side / cfg["sd"])
        p_cal, calibrated = cal.apply_platt(p_raw, params)
        edge = cal.edge_pct(p_cal, p_imp)
        sdec = cal.stake_decision(edge, is_cup=is_cup, max_units=cap_u, rotation_risk=bool(cup and comps.rotation_risk(ctx.competition, ctx.round_name)),
                                  data_complete=not missing, calibrated=calibrated, require_calibrated=require_calibrated,
                                  odds=(ph if side == "home" else pa), p_cal=p_cal)
        flags = list(sdec["flags"]) + [f"dato_critico_ausente: {m}" for m in missing]
        units = sdec["units"]
        if self.stake_units(d_side, ctx.sport) == 0:     # Delta mínimo: sin ventaja direccional no hay apuesta
            units, side = 0.0, "none"
            flags.append("delta < mínimo")
        reasoning = self.explain(ctx, adjs, side, delta_home, units)
        return Decision(side, round(delta_home, 2), round(d_side, 2), units, round(margin, 2),
                        round(p_cal, 4), round(p_imp, 4), round(edge, 2), adjs, reasoning,
                        p_raw=round(p_raw, 4), p_cal=round(p_cal, 4), calibrated=calibrated, p_implied_novig=round(p_imp, 4),
                        stake=sdec, flags=flags, data_complete=not missing, outlier=sdec["outlier"], **base)

    # ---------- D) Bankroll ----------
    def stake_units(self, delta_side: float, sport: str) -> int:
        d = delta_side / scale(sport)            # a puntos NFL equivalentes
        if d < self.min_delta:
            return 0
        if d < 3:
            return 1                             # ventaja marginal: máximo 1u
        if d <= 5:
            return 2
        return MAX_UNITS

    # ---------- E) Probabilidades ----------
    @staticmethod
    def no_vig(prices: list) -> list:
        """Probabilidades implícitas sin margen a partir de cuotas decimales."""
        raw = [1.0 / p for p in prices]
        tot = sum(raw)
        return [x / tot for x in raw]

    @staticmethod
    def moneyline_edge(margin_pred: float, sport: str, price_home: float, price_away: float) -> dict:
        p_home = NormalDist().cdf(margin_pred / SPORT_CFG[sport]["sd"])
        mh, ma = WaltersEngine.no_vig([price_home, price_away])
        return {"p_home_model": p_home, "p_home_market": mh, "edge_home_pct": (p_home - mh) * 100,
                "edge_away_pct": ((1 - p_home) - ma) * 100}

    # ---------- Explicación ----------
    @staticmethod
    def explain(ctx: GameContext, adjs: list, side: str, delta_home: float, units: int) -> str:
        if side == "none":
            return f"Delta {delta_home:+.1f}: sin ventaja suficiente frente a la línea. No apostar."
        team = ctx.home.name if side == "home" else ctx.away.name
        main = sorted((a for a in adjs if a.key != "localia" and abs(a.points) >= 0.2), key=lambda a: -abs(a.points))[:3]
        txt = "; ".join(f"{a.note} ({a.points:+.1f})" for a in main)
        base = f"Valor en {team}: Delta {abs(delta_home):+.1f} → {units}u."
        return f"{base} Factores: {txt}." if txt else base
