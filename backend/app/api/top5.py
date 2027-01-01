"""Endpoints del Top 5 del Día (GET /api/top5, GET /api/top5/history, WS /ws/top5) y generación/guardado de versiones.

COMPLIANCE: Este módulo NO ejecuta apuestas. Solo genera recomendaciones
basadas en la fórmula Walters. Respetar los Términos de Servicio de cada
proveedor de datos. Para uso comercial, obtener licencias oficiales.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import cache, views
from ..auth.dependencies import authenticate_websocket_ticket, require_auth
from ..config import settings
from ..db import SessionLocal, get_db
from ..engine.top5 import Candidate, Top5Selector
from ..engine.walters import SPORT_CFG, scale
from ..logs import logj
from ..models import Match, OddsSnap, Prediction, RatingRec, Team, TeamStat, Top5History, WeatherSnap

router = APIRouter()
SPORT_OUT = {"NFL": "nfl", "NBA": "nba", "MLB": "mlb", "SOC": "soccer"}
SPORT_IN = {"nfl": "nfl", "nba": "nba", "mlb": "mlb", "soccer": "soccer", "futbol": "soccer", "fútbol": "soccer"}
METHOD = "Ranking por Delta normalizado + confianza + diversificación de mercado (máx. 2 por deporte, 1 por liga, 2 por mercado; edge mínimo 5.5 %)."
SRC_NAME = {"odds_api": "The Odds API", "odds_api_io": "Odds-API.io", "api_football": "API-Football", "rotowire": "RotoWire",
            "sportsdata_injuries": "SportsDataIO", "api_football_injuries": "API-Football", "file_injuries": "Archivo local de lesiones",
            "open_meteo": "Open-Meteo", "openweather": "OpenWeatherMap", "newsapi": "NewsAPI"}


def _utc(d: dt.datetime) -> dt.datetime:
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


def _prediction_is_current(prediction, match: Match, now: dt.datetime,
                           max_age_minutes: int | None = None) -> bool:
    """Only use positive-stake predictions updated recently and strictly pre-kickoff."""
    updated_at = getattr(prediction, "updated_at", None)
    units = getattr(prediction, "units", None)
    if not isinstance(updated_at, dt.datetime) or isinstance(units, bool) or not isinstance(units, (int, float)) or units <= 0:
        return False
    updated, kickoff, current = _utc(updated_at), _utc(match.kickoff), _utc(now)
    age_seconds = (current - updated).total_seconds()
    limit = settings.odds_stale_minutes if max_age_minutes is None else max_age_minutes
    return updated < kickoff and 0 <= age_seconds <= limit * 60


def _history_is_current(row: Top5History, now: dt.datetime,
                        max_age_minutes: int | None = None) -> bool:
    generated_at = getattr(row, "generated_at", None)
    if not isinstance(generated_at, dt.datetime):
        return False
    age_seconds = (_utc(now) - _utc(generated_at)).total_seconds()
    limit = settings.odds_stale_minutes if max_age_minutes is None else max_age_minutes
    return 0 <= age_seconds <= limit * 60


def day_window(date_str: str, tz: float = 0.0):
    d0 = dt.datetime.fromisoformat(date_str).replace(tzinfo=dt.timezone.utc) - dt.timedelta(hours=tz)
    return d0, d0 + dt.timedelta(days=1)


def _price(o: Optional[OddsSnap], side: str) -> Optional[float]:
    if not o:
        return None
    return o.price_home if side in ("home", "over", "yes") else o.price_away


def _consistency(p: Prediction, m: Match, ho: list, ao: list, h2h: list, line: Optional[float]) -> Optional[float]:
    marks = []
    if p.market in ("spread", "h2h"):
        rows = ho if p.side == "home" else ao
        if len(rows) >= 5:
            marks.append(1.0 if sum(r["result"] == "W" for r in rows) / len(rows) >= 0.5 else 0.0)
        if len(h2h) >= 3:
            w = sum(r["winner"] == p.side for r in h2h)
            l = sum(r["winner"] not in (p.side, "draw") for r in h2h)
            marks.append(1.0 if w >= l else 0.0)
    elif p.market == "totals" and line is not None and len(ho) + len(ao) >= 10:
        tot = [r["gf"] + r["ga"] for r in ho + ao]
        over = sum(t > line for t in tot) / len(tot)
        marks.append(1.0 if (over >= 0.5) == (p.side == "over") else 0.0)
    return sum(marks) / len(marks) if marks else None


def build_candidates(db: Session, d0: dt.datetime, d1: dt.datetime) -> list:
    t_now = dt.datetime.now(dt.timezone.utc)
    ms = db.scalars(select(Match).where(Match.status != "final", Match.kickoff >= d0, Match.kickoff < d1)
                    .order_by(Match.kickoff)).all()
    out = []
    for m in ms:
        home, away = db.get(Team, m.home_id), db.get(Team, m.away_id)
        preds = db.scalars(select(Prediction).where(Prediction.match_id == m.id)).all()
        preds = [
            p for p in preds
            if p.side != "none" and p.delta > 0 and _prediction_is_current(p, m, t_now)
        ]
        if not preds:
            continue
        odds = {o.market: o for o in db.scalars(select(OddsSnap).where(OddsSnap.match_id == m.id)).all()}
        w = db.get(WeatherSnap, m.id)
        inj = cache.get_json(f"injuries_status:{m.sport}")
        inj_ok = bool(inj) and (inj["provider"] != "file_injuries" or inj["rows"] > 0)
        rated = db.get(RatingRec, home.id) and db.get(RatingRec, away.id)
        need_weather = SPORT_CFG[m.sport]["outdoor"] and home.roof != "D"
        req = ["ratings", "lesiones"] + (["clima"] if need_weather else []) + (["xG"] if m.sport == "SOC" else [])
        missing = []
        if not rated:
            missing.append("ratings")
        if not inj_ok:
            missing.append("lesiones")
        if need_weather and not w:
            missing.append("clima")
        if m.sport == "SOC":
            for t in (home, away):
                n = len(db.scalars(select(TeamStat.id).where(TeamStat.team_id == t.id, TeamStat.xg_for.is_not(None)).limit(5)).all())
                if n < 5 and "xG" not in missing:
                    missing.append("xG")
        ho, ao, hh = views.last_games(db, home, m.kickoff), views.last_games(db, away, m.kickoff), views.h2h(db, m)
        stamps = [o.fetched_at for o in odds.values()] + ([w.fetched_at] if (w and need_weather) else [])
        if inj:
            stamps.append(dt.datetime.fromisoformat(inj["at"]))
        age = max(((t_now - _utc(s)).total_seconds() / 60 for s in stamps), default=0.0)
        for p in preds:
            o = odds.get(p.market)
            line = o.line if (o and p.market == "totals") else None
            delta_eq = p.delta if p.market == "totals" else p.delta / scale(m.sport)
            sources = [SRC_NAME.get(s, s) for s in ("odds_api",)] + ["Ratings propios (resultados históricos)"]
            if inj:
                sources.append(SRC_NAME.get(inj["provider"], inj["provider"]))
            if w:
                sources.append("Open-Meteo / OpenWeatherMap")
            if m.sport == "SOC":
                sources.append("API-Football")
            out.append(Candidate(
                match_id=m.id, sport=SPORT_OUT[m.sport], league=m.league, home=home.name, away=away.name, kickoff=_utc(m.kickoff),
                market=p.market, market_label=p.tip if p.market != "spread" else f"Hándicap {p.tip}", odds=_price(o, p.side),
                model_prob=p.prob_model, implied_prob=p.prob_market, edge_pct=p.edge_pct, delta=delta_eq, reasoning=p.reasoning,
                n_books=(o.n_books if o else 0), missing=missing + [x for x in (p.detail or {}).get('missing', []) if x not in missing], required=len(req),
                max_units=float((p.detail or {}).get('max_units', 3.0)), data_complete=bool((p.detail or {}).get('data_complete', True)),
                calibrated=bool((p.detail or {}).get('calibrated', False)),
                delta_history=cache.get_json(f"dh:{m.id}:{p.market}") or [], consistency=_consistency(p, m, ho, ao, hh, line),
                age_minutes=age, sources=list(dict.fromkeys(sources)),
                evidence={"last10_home": {"team": home.short, "games": ho}, "last10_away": {"team": away.short, "games": ao},
                          "h2h": hh, "trends": [t["label"] for t in views.trends(ho, m.sport, home.short)[:3] +
                                                  views.trends(ao, m.sport, away.short)[:3]]}))
    return out


def compute(db: Session, date_str: str, tz: float = 0.0, sport: str = "all", min_units: float = 0.5) -> dict:
    d0, d1 = day_window(date_str, tz)
    cands = build_candidates(db, d0, d1)
    if sport != "all":
        cands = [c for c in cands if c.sport == SPORT_IN.get(sport, sport)]
    r = Top5Selector(hours=settings.top5_hours).select(cands, min_units=min_units)
    return {"date": date_str, "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(), "methodology": METHOD,
            "picks": r.picks, "warning": " ".join(r.warnings) or None, "n_candidates": r.n_candidates, "excluded": r.excluded}


def latest(db: Session, date_str: str) -> Optional[Top5History]:
    return db.scalar(select(Top5History).where(Top5History.date == date_str).order_by(Top5History.id.desc()).limit(1))


def publish_top5_updates(payloads: list) -> None:
    """Publish WebSocket notifications only after the owning DB transaction commits."""
    for payload in payloads:
        cache.publish("top5_updates", json.dumps({"date": payload["date"], "version": payload["version"]}))
        logj("info", "top5_generated", date=payload["date"], version=payload["version"],
             candidates=payload["n_candidates"], picks=len(payload["picks"]))


def generate_and_store(db: Session, days: int = 2, *, commit: bool = True) -> list:
    """Store daily Top 5 versions; commit=True preserves legacy per-day commits.

    With commit=False, the caller owns the transaction and must publish the
    returned updates with publish_top5_updates only after its transaction exits.
    """
    t0, out = time.monotonic(), []
    today = dt.datetime.now(dt.timezone.utc).date()
    for i in range(days):
        ds = (today + dt.timedelta(days=i)).isoformat()
        payload = compute(db, ds)
        prev = latest(db, ds)
        row = Top5History(date=ds, version=(prev.version + 1) if prev else 1, n_candidates=payload["n_candidates"], payload=payload)
        db.add(row)
        db.flush()
        if commit:
            db.commit()
        payload["version"] = row.version
        out.append(payload)
        if commit:
            publish_top5_updates([payload])
    return out


def _stored(db: Session, date_str: str) -> Optional[dict]:
    row = latest(db, date_str)
    if not row or not _history_is_current(row, dt.datetime.now(dt.timezone.utc)):
        return None
    return {**row.payload, "version": row.version, "generated_at": row.generated_at.isoformat()}


@router.get("/api/top5", dependencies=[Depends(require_auth)])
def get_top5(date: Optional[str] = None, sport: str = "all", min_units: float = 0.5, tz: float = 0.0, db: Session = Depends(get_db)):
    ds = date or dt.datetime.now(dt.timezone.utc).date().isoformat()
    try:
        dt.date.fromisoformat(ds)
    except ValueError:
        raise HTTPException(400, "date debe ser YYYY-MM-DD")
    if sport != "all" and sport not in SPORT_IN:
        raise HTTPException(400, "sport: all|nfl|nba|mlb|soccer")
    if sport == "all" and min_units <= 0.5 and tz == 0.0:
        hit = _stored(db, ds)
        if hit:
            return hit
    return compute(db, ds, tz, sport, min_units)


@router.get("/api/top5/history", dependencies=[Depends(require_auth)])
def top5_history(date: Optional[str] = None, limit: int = 50, db: Session = Depends(get_db)):
    q = select(Top5History).order_by(Top5History.id.desc()).limit(min(limit, 200))
    if date:
        q = q.where(Top5History.date == date)
    return [{"id": r.id, "date": r.date, "version": r.version, "generated_at": r.generated_at.isoformat(),
             "n_candidates": r.n_candidates, "picks": [{"rank": p["rank"], "match": f'{p["home"]} - {p["away"]}', "market": p["market"],
                                                         "delta": p["delta"], "units": p["units"]} for p in r.payload.get("picks", [])]}
            for r in db.scalars(q).all()]


@router.websocket("/ws/top5")
async def top5_ws(ws: WebSocket):
    """Envía el Top 5 actual al conectar y de nuevo cada vez que el job lo regenera (canal Redis `top5_updates`)."""
    if authenticate_websocket_ticket(ws) is None:
        await ws.close(code=4401, reason="No autorizado")
        return
    await ws.accept()

    def snapshot():
        db = SessionLocal()
        try:
            ds = dt.datetime.now(dt.timezone.utc).date().isoformat()
            return _stored(db, ds) or compute(db, ds)
        finally:
            db.close()

    sub = None
    try:
        await ws.send_json(await asyncio.to_thread(snapshot))
        try:
            import redis.asyncio as aredis
            rc = aredis.Redis.from_url(settings.redis_url, decode_responses=True)
            sub = rc.pubsub()
            await sub.subscribe("top5_updates")
        except Exception as e:  # noqa: BLE001
            logj("warn", "top5_ws_no_pubsub", error=str(e))
            sub = None
        while True:
            if sub:
                try:
                    msg = await sub.get_message(ignore_subscribe_messages=True, timeout=60)
                except Exception:  # noqa: BLE001
                    sub, msg = None, None
                if msg:
                    await ws.send_json(await asyncio.to_thread(snapshot))
                else:
                    await ws.send_json({"heartbeat": True})
            else:
                await asyncio.sleep(30)                      # sin Redis: sondeo cada 30 s
                await ws.send_json(await asyncio.to_thread(snapshot))
    except (WebSocketDisconnect, RuntimeError):
        return
    finally:
        if sub:
            try:
                await sub.close()
            except Exception:  # noqa: BLE001
                pass
