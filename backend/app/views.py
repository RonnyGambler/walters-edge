"""Construcción de las respuestas de la API: tarjeta, vista de equipo, H2H y tendencias."""
from __future__ import annotations

import datetime as dt
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import cache
from .ingest import ApiFootball, SourceError
from .models import Match, OddsSnap, Prediction, RatingRec, Team, TeamStat, WeatherSnap
from .providers import registry


def _iso(d: Optional[dt.datetime]):
    return d.isoformat() if d else None


def _result(gf: int, ga: int) -> str:
    return "W" if gf > ga else "L" if gf < ga else "D"


def team_brief(db: Session, t: Team) -> dict:
    r = db.get(RatingRec, t.id)
    return {"id": t.id, "name": t.name, "short": t.short, "rating": r.rating if r else None, "rating_index": r.index if r else None}


def pred_dict(p: Prediction) -> dict:
    return {"market": p.market, "side": p.side, "tip": p.tip, "delta": p.delta, "units": p.units, "edge_pct": p.edge_pct,
            "prob_model": p.prob_model, "prob_market": p.prob_market, "reasoning": p.reasoning, "detail": p.detail,
            "updated_at": _iso(p.updated_at)}


def match_card(db: Session, m: Match) -> dict:
    preds = db.scalars(select(Prediction).where(Prediction.match_id == m.id)).all()
    main = max(preds, key=lambda p: (p.units, abs(p.edge_pct or 0)), default=None)
    odds_at = db.scalars(select(OddsSnap.fetched_at).where(OddsSnap.match_id == m.id)).all()
    return {
        "id": m.id, "sport": m.sport, "league": m.league, "kickoff": _iso(m.kickoff), "status": m.status,
        "score": [m.home_score, m.away_score] if m.home_score is not None else None,
        "home": team_brief(db, db.get(Team, m.home_id)), "away": team_brief(db, db.get(Team, m.away_id)),
        "main": pred_dict(main) if main else None, "predictions": [pred_dict(p) for p in preds],
        "odds_updated_at": _iso(max(odds_at)) if odds_at else None,
        "updated_at": _iso(max((p.updated_at for p in preds), default=None)),
    }


def last_games(db: Session, team: Team, before: dt.datetime, n: int = 10) -> list:
    """Últimos n partidos. Fútbol: team_stats (con xG); resto: resultados guardados (sin xG)."""
    if team.sport == "SOC":
        rows = db.scalars(select(TeamStat).where(TeamStat.team_id == team.id, TeamStat.date < before)
                          .order_by(TeamStat.date.desc()).limit(n)).all()
        if rows:
            return [{"date": _iso(r.date), "venue": r.venue, "opponent": r.opponent, "gf": r.gf, "ga": r.ga,
                     "result": _result(r.gf, r.ga), "xg_for": r.xg_for, "xg_against": r.xg_against, "corners": r.corners,
                     "cards": r.cards, "source": r.source, "updated_at": _iso(r.updated_at)} for r in rows]
    ms = db.scalars(select(Match).where(or_(Match.home_id == team.id, Match.away_id == team.id), Match.status == "final",
                                        Match.kickoff < before).order_by(Match.kickoff.desc()).limit(n)).all()
    out = []
    for g in ms:
        home = g.home_id == team.id
        gf, ga = (g.home_score, g.away_score) if home else (g.away_score, g.home_score)
        opp = db.get(Team, g.away_id if home else g.home_id)
        out.append({"date": _iso(g.kickoff), "venue": "H" if home else "A", "opponent": opp.name, "gf": gf, "ga": ga,
                    "result": _result(gf, ga), "xg_for": None, "xg_against": None, "corners": None, "cards": None,
                    "source": "resultados guardados", "updated_at": None})
    return out


def trends(rows: list, sport: str, team: str) -> list:
    """Patrones activos a partir de los últimos partidos. Cada uno lleva fuente y fecha de actualización."""
    if len(rows) < 5:
        return []
    n = len(rows)
    upd = max((r["updated_at"] for r in rows if r.get("updated_at")), default=None)
    src = rows[0]["source"]
    pct = lambda k: round(100 * k / n)       # noqa: E731
    out = [{"label": f"{team} ganó {pct(sum(r['result'] == 'W' for r in rows))} % de sus últimos {n}", "value": pct(sum(r['result'] == 'W' for r in rows))}]
    home = [r for r in rows if r["venue"] == "H"]
    away = [r for r in rows if r["venue"] == "A"]
    if len(home) >= 3:
        out.append({"label": f"En casa: {round(100 * sum(r['result'] == 'W' for r in home) / len(home))} % de victorias ({len(home)} partidos)", "value": None})
    if len(away) >= 3:
        out.append({"label": f"De visitante: {round(100 * sum(r['result'] == 'W' for r in away) / len(away))} % de victorias ({len(away)} partidos)", "value": None})
    if sport == "SOC":
        out.append({"label": f"Más de 2.5 goles en {pct(sum(r['gf'] + r['ga'] > 2.5 for r in rows))} % de los últimos {n}", "value": pct(sum(r['gf'] + r['ga'] > 2.5 for r in rows))})
        out.append({"label": f"Ambos anotan en {pct(sum(r['gf'] > 0 and r['ga'] > 0 for r in rows))} % de los últimos {n}", "value": pct(sum(r['gf'] > 0 and r['ga'] > 0 for r in rows))})
        out.append({"label": f"Portería a cero en {pct(sum(r['ga'] == 0 for r in rows))} % de los últimos {n}", "value": pct(sum(r['ga'] == 0 for r in rows))})
    else:
        out.append({"label": f"Promedio {sum(r['gf'] for r in rows) / n:.1f} a favor y {sum(r['ga'] for r in rows) / n:.1f} en contra", "value": None})
    for t in out:
        t["source"], t["updated_at"] = src, upd
    return out


def h2h(db: Session, m: Match, n: int = 10) -> list:
    """Enfrentamientos directos. `winner` es relativo a los equipos de ESTE partido ('home' = gana el local actual)."""
    home, away = db.get(Team, m.home_id), db.get(Team, m.away_id)
    rows: list = []
    if home.api_id and away.api_id:
        key = f"h2h:{home.api_id}:{away.api_id}"
        data = cache.get_json(key)
        if data is None:
            try:
                data = [{"date": x["date"].isoformat(), "home_api_id": x["home_api_id"], "hg": x["home_goals"], "ag": x["away_goals"],
                         "home": x["home"], "away": x["away"], "status": x["status"]} for x in ApiFootball(source_gate=registry.source_gate).h2h(home.api_id, away.api_id, n)]
                cache.set_json(key, data, 24 * 3600)
            except SourceError:
                data = None
        for x in data or []:
            if x["hg"] is None or x["status"] not in ("FT", "AET", "PEN"):
                continue
            cur_home_at_home = x["home_api_id"] == home.api_id
            cur_g, opp_g = (x["hg"], x["ag"]) if cur_home_at_home else (x["ag"], x["hg"])
            winner = "draw" if cur_g == opp_g else ("home" if cur_g > opp_g else "away")
            rows.append({"date": x["date"], "home": x["home"], "away": x["away"], "score": [x["hg"], x["ag"]],
                         "home_is_current_home": cur_home_at_home, "winner": winner, "source": "api_football"})
    if not rows:
        ms = db.scalars(select(Match).where(Match.status == "final", or_(
            (Match.home_id == home.id) & (Match.away_id == away.id), (Match.home_id == away.id) & (Match.away_id == home.id)))
            .order_by(Match.kickoff.desc()).limit(n)).all()
        for g in ms:
            cur = g.home_id == home.id
            d = g.home_score - g.away_score
            winner = "draw" if d == 0 else ("home" if (d > 0) == cur else "away")
            rows.append({"date": _iso(g.kickoff), "home": db.get(Team, g.home_id).name, "away": db.get(Team, g.away_id).name,
                         "score": [g.home_score, g.away_score], "home_is_current_home": cur, "winner": winner, "source": "resultados guardados"})
    return rows[:n]


def match_detail(db: Session, m: Match) -> dict:
    home, away = db.get(Team, m.home_id), db.get(Team, m.away_id)
    before = m.kickoff
    ho, aw = last_games(db, home, before), last_games(db, away, before)
    w = db.get(WeatherSnap, m.id)
    card = match_card(db, m)
    card.update({
        "overview": {"home": ho, "away": aw},
        "trends": {"home": trends(ho, m.sport, home.short), "away": trends(aw, m.sport, away.short)},
        "h2h": h2h(db, m),
        "weather": {"temp_f": w.temp_f, "wind_mph": w.wind_mph, "precip_mm": w.precip_mm, "updated_at": _iso(w.fetched_at)} if w else None,
        "odds": [{"market": o.market, "line": o.line, "price_home": o.price_home, "price_away": o.price_away,
                  "price_draw": o.price_draw, "best_home": o.best_home, "best_away": o.best_away, "n_books": o.n_books,
                  "updated_at": _iso(o.fetched_at)} for o in db.scalars(select(OddsSnap).where(OddsSnap.match_id == m.id)).all()],
    })
    return card
