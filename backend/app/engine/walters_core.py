import datetime as dt
import statistics as st
from collections import defaultdict
from dataclasses import dataclass, field

from ..config import competitions as C
from ..providers.http_clients import get_sd
from .calibration import apply_platt, load_params, logit, no_vig_probs, sigmoid, probability_from_delta, stake_decision, edge_pct, clip  # noqa: F401

# dos sd distintas: RATING_SD para escalar ratings, SD_BY_SPORT para convertir Delta a probabilidad
RATING_SD = {"NFL": 13.5, "NBA": 12.0, "MLB": 4.4, "SOC": 1.6, "NHL": 2.3}
ORDER = ["SOC", "NBA", "NHL", "MLB", "NFL"]
SRC = {"SOC": ["api_football", "football_data", "football_charts"], "players_SOC": ["fotmob", "sofascore"], "NBA": ["stats_nba", "mysportsfeeds"],
       "NHL": ["api_web_nhle", "chickenstats", "api_nhle_stats"], "MLB": ["statsapi_mlb", "mysportsfeeds"], "NFL": ["mysportsfeeds", "sportsdataio"],
       "weather": ["open_meteo", "openweathermap"], "odds": ["the_odds_api", "odds_api_io"]}


@dataclass
class FactorConfig:
    hfa: float = 2.5
    hfa_laliga2: float = 3.0
    trav: dict = field(default_factory=lambda: {"NFL": 0.4, "mls": 0.6})
    tz_min: int = 2
    b2b: float = -1.5
    rest: float = 0.8
    rest_days: int = 3
    rebound: float = 0.8
    rebound_loss: float = 29.0
    cold: tuple = ((20.0, -1.0), (30.0, -0.5))
    alt_m: float = 1500.0
    alt: float = -0.3
    heat_c: float = 32.0
    heat: float = -0.4
    mult: dict = field(default_factory=lambda: {"Out": 1.0, "Doubtful": 0.5, "Questionable": 0.4, "Probable": 0.1})
    tier: dict = field(default_factory=lambda: {"elite": 8.75, "avg": 5.0, "bk": 2.5, "oth": 1.5})
    fw_field: float = 0.5
    fw_key: float = 1.0
    form_min: int = 5
    form_max: int = 10
    blend: float = 0.90
    rmax: float = 10.0
    pdo_hi: float = 102.0
    pdo_k: float = 0.25


F = FactorConfig()


def sc(sport):
    return RATING_SD[sport] / 13.5


def cl(x, a):
    return max(-a, min(a, x))


def games_before(games, t):
    out = []
    for g in games:
        if g.get("d") is None:
            raise ValueError("cada partido necesita fecha 'd'")
        if g["d"] < t:
            out.append(g)
    return out


def ratings_asof(games, t, sport, cfg=F):
    # P2: solo d < t; semanal: new = 0.90*old + 0.10*TGPL; SOC sin xG => conf low
    gs = sorted(games_before(games, t), key=lambda g: g["d"])
    s, hf = sc(sport), cfg.hfa * sc(sport)
    r, wk, conf = defaultdict(float), defaultdict(list), "ok"
    for g in gs:
        wk[g["d"].isocalendar()[:2]].append(g)
        if sport == "SOC" and g.get("src", "xg") != "xg":
            conf = "low"
    for k in sorted(wk):
        # A team may play multiple games in one ISO week (especially NBA).
        # Aggregate every game-level rating estimate instead of letting the
        # last iterated matchup overwrite the team's earlier observations.
        tg = defaultdict(list)
        for g in wk[k]:
            m = g["m"] - (0 if g.get("n") else hf)
            tg[g["h"]].append(r[g["a"]] + m)
            tg[g["a"]].append(r[g["h"]] - m)
        for tm, estimates in tg.items():
            v = sum(estimates) / len(estimates)
            r[tm] = cl(cfg.blend * r[tm] + (1 - cfg.blend) * v, cfg.rmax * s)
    return dict(r), conf


def pdo_adj(pdo, sport, cfg=F):
    return -(pdo - cfg.pdo_hi) * cfg.pdo_k * sc(sport) if pdo and pdo > cfg.pdo_hi else 0.0


def players_adj(pl, sport, cfg=F):
    # P5: lesión = (titular - suplente) * mult estado; forma menor, nunca > lesión confirmada
    s = sc(sport)
    inj, frm, low, keyfrm = {"h": 0.0, "a": 0.0}, {"h": 0.0, "a": 0.0}, False, {"h": 0.0, "a": 0.0}
    for p in pl or []:
        t = p["t"]
        v = p.get("v", cfg.tier[p.get("tier", "oth")])
        b = p.get("bk", cfg.tier[p.get("btier", "oth")])
        inj[t] -= max(0.0, v - b) * cfg.mult.get(p.get("st"), 0.0) * s
        f = (p.get("form") or [])[-cfg.form_max:]
        if len(f) < cfg.form_min:
            low = True
            continue
        sdv = st.pstdev(f) or 1.0
        w = cfg.fw_key if p.get("key") else cfg.fw_field
        frm[t] += cl(st.mean(f) / sdv, 1.0) * w * s
    for t in "ha":
        if inj[t] < 0:
            frm[t] = cl(frm[t], -inj[t])
    return {t: inj[t] + frm[t] for t in "ha"}, {"inj": inj, "form": frm}, low


def ctx(m, cfg=F):
    # P4: cada ajuste solo si se cumple su condición. Devuelve (ctx_L, ctx_V, penalización clima/calor a |margen|, flags)
    sp, s, lg = m["sport"], sc(m["sport"]), m.get("lg")
    cup = C.get(m.get("comp"))
    neutral = bool(m.get("neutral") or (cup and C.neutral_venue(m["comp"], m.get("rd"))))
    L = V = w = 0.0
    if not neutral and m.get("home_stadium", True):
        L += (cfg.hfa_laliga2 if lg == "laliga2" else cfg.hfa) * s
    tv = cfg.trav.get("mls" if lg == "mls" else sp)
    if tv and not m.get("po") and (m.get("tz_shift") or 0) >= cfg.tz_min:
        L += tv * s
    for side, k in (("L", "h"), ("V", "a")):
        d, x = m.get("rest_" + k), 0.0
        if sp == "NHL" and not m.get("po") and d == 1:
            x += cfg.b2b * s
        elif d is not None and d >= cfg.rest_days and not m.get("po"):
            x += cfg.rest * s
        if (m.get("loss_" + k) or 0) >= cfg.rebound_loss * s:
            x += cfg.rebound * s
        if side == "L":
            L += x
        else:
            V += x
    if m.get("outdoor") and m.get("roof") != "D" and m.get("temp_f") is not None:
        for lim, pen in cfg.cold:
            if m["temp_f"] <= lim:
                w += -pen * s
                break
    if lg == "mls":
        if (m.get("alt_m") or 0) > cfg.alt_m and not m.get("po"):
            V += cfg.alt * s
        if m.get("temp_c") is not None and m["temp_c"] > cfg.heat_c:
            w += -cfg.heat * s
    return L, V, w, neutral


def evaluate(m, market, odds, rl=None, rv=None, players=None, params=None, cfg=F, require_cal=True):
    sp = m["sport"]
    comp = C.get(m.get("comp"))
    miss = []
    if odds is None or any(v is None for v in odds.values()):
        miss.append("cuota_real")
    if "draw" in (odds or {}):
        miss.append("mercado_3way_no_soportado")
    if m.get("line") is None or m.get("line_est"):
        miss.append("linea_real")
    if rl is None or rv is None:
        miss.append("rating")
    if sp in ("NFL", "NHL") and not m.get("qb_ok"):
        miss.append("qb_portero")
    if m.get("outdoor") and m.get("roof") != "D" and m.get("temp_f") is None:
        miss.append("clima")
    xg_ok = m.get("xg_ok", True) if sp == "SOC" else True
    if sp == "SOC" and m.get("xg_critical") and not xg_ok:
        miss.append("xg")
    L, V, w, neutral = ctx(m, cfg)
    pj, pdet, low = players_adj(players, sp, cfg)
    po = bool(m.get("po") or (comp and comp["is_playoff"]))
    rot = bool(comp and C.rotation_risk(m["comp"], m.get("rd")))
    flags = {"data_completeness": not miss, "outlier": False, "rotation_risk": rot, "is_playoff": po, "form_low_data": low, "neutral_venue": neutral,
             "confidence": "low" if not xg_ok else "ok"}
    out = {"p1": {"sport": sp, "market": market, "odds": odds, "missing": miss}, "p2": {"rl": rl, "rv": rv}, "p4": {"ctx_L": L, "ctx_V": V, "weather_heat": w},
           "p5": pdet, "p13": flags, "home_advantage": 0.0 if neutral else L, "side": "none", "units": 0.0}
    if miss:
        out.update(p12={"units": 0.0, "bet": False, "flags": ["datos_incompletos: " + ",".join(miss)]}, p14=row(m, market, odds, None, None, None, None, 0.0, flags))
        return out
    mb = rl - rv
    mf = rl + L + pj["h"] - (rv + V + pj["a"])
    mf -= (1 if mf > 0 else -1) * w
    delta = mf - m["line"]
    side = "home" if delta >= 0 else "away"
    ds = abs(delta)
    pr = probability_from_delta(ds, get_sd(sp))  # misma transformación usada por el calibrador walk-forward
    pc, ok = apply_platt(pr, params if params is not None else load_params())
    keys = ("home", "away")
    pi = no_vig_probs([odds[keys[0]], odds[keys[1]]])[0 if side == "home" else 1]
    ed = edge_pct(pc, pi)
    stk = stake_decision(ed, is_cup=bool(comp), max_units=comp["max_units"] if comp else None, rotation_risk=rot, data_complete=True, calibrated=ok,
                         require_calibrated=require_cal, odds=odds[side], p_cal=pc)
    flags["outlier"] = stk["outlier"]
    if ds == 0:
        stk["units"], stk["bet"] = 0.0, False
    out.update(p3=mb, p6=mf, p7=delta, p8=pr, p9={"p_cal": pc, "calibrated": ok}, p10=pi, p11=ed, p12=stk, side=side, units=stk["units"],
               p14=row(m, market, odds, pr, pc, pi, ed, stk["units"], flags, side))
    return out


def row(m, market, odds, pr, pc, pi, ed, stake, flags, side=None):
    o = (odds or {}).get(side) if side else None
    return {"match_id": m.get("id"), "match_date": m.get("date"), "sport": m["sport"], "league": m.get("lg"), "market": market, "side": side or "none", "odds": o,
            "p_raw": pr, "p_cal": pc, "p_implied_novig": pi, "edge_pct": ed, "stake": stake, "flags": flags, "result": None}


def cascade(fns, key, cget=None, cset=None):
    for f in fns:
        try:
            v = f()
        except Exception:  # noqa: BLE001
            v = None
        if v is not None:
            if cset:
                cset(key, v, 3600)
            return v
    v = cget(key) if cget else None
    return v
