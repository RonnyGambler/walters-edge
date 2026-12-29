"""API de Walters Engine.

GET  /api/matches?deporte=&fecha=&mercado=&solo_value=&unidades=
GET  /api/matches/{id}
GET  /api/health
WS   /ws/matches   (envía la lista actualizada cada 30 s)
GET  /api/top5  ·  GET /api/top5/history  ·  WS /ws/top5   (ver api/top5.py)
"""
from __future__ import annotations

import asyncio
import datetime as dt
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from . import cache
from .config import settings
from .auth.dependencies import authenticate_websocket_ticket, require_auth
from .db import SessionLocal, get_db, init_db
from .logs import logj
from .models import Match, Prediction
from .providers import registry
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from .api.admin_calibration import router as admin_calibration_router
from .api.combo import router as combo_router
from .api.cron import router as cron_router
from .api.health import router as health_router
from .api.top5 import router as top5_router
from .auth.routes import limiter, router as auth_router
from .views import match_card, match_detail

app = FastAPI(title="WolfEdge API", version="6.1")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
# CORS estricto: solo el frontend de GitHub Pages y el entorno local de desarrollo.
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()], allow_credentials=True,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type"])

@app.middleware("http")
async def _access_log(request, call_next):
    import time as _t
    t0 = _t.monotonic()
    resp = await call_next(request)
    if request.url.path != "/health":
        logj("info", "request", endpoint=request.url.path, method=request.method, status=resp.status_code, latency_ms=round((_t.monotonic() - t0) * 1000))
    return resp


app.include_router(health_router)     # /health (público)
app.include_router(auth_router)       # /api/auth/*  /api/admin/*
app.include_router(top5_router)       # /api/top5 (requiere login)
app.include_router(cron_router)       # /api/cron/* (CRON_SECRET)
app.include_router(admin_calibration_router)   # /api/admin/calibration* (admin)
app.include_router(combo_router)      # /api/combo (requiere login)

SPORT_ALIAS = {"nfl": "NFL", "nba": "NBA", "mlb": "MLB", "futbol": "SOC", "fútbol": "SOC", "soc": "SOC", "football": "SOC"}


@app.on_event("startup")
def _startup():
    # Seguridad: sin un JWT_SECRET propio (32+ caracteres) cualquiera podría forjar tokens → la API se niega a arrancar.
    if settings.jwt_secret.startswith("CAMBIA-ESTO") or len(settings.jwt_secret) < 32:
        raise RuntimeError("JWT_SECRET no definido o demasiado corto (mínimo 32 caracteres). Genera uno con: openssl rand -hex 32")
    init_db()
    try:
        from .auth.seed_admin import ensure_admin
        logj("info", "ensure_admin", result=ensure_admin())
    except Exception as e:  # noqa: BLE001
        logj("error", "ensure_admin_failed", error=str(e))


def query_matches(db: Session, deporte: Optional[str], fecha: Optional[str], mercado: Optional[str],
                  solo_value: bool, unidades: Optional[int], tz: float = 0.0) -> list:
    q = select(Match).where(Match.status != "final")
    if deporte:
        q = q.where(Match.sport == SPORT_ALIAS.get(deporte.lower(), deporte.upper()))
    if fecha:
        try:
            d0 = dt.datetime.fromisoformat(fecha).replace(tzinfo=dt.timezone.utc) - dt.timedelta(hours=tz)
        except ValueError:
            raise HTTPException(400, "fecha debe ser YYYY-MM-DD")
        q = q.where(Match.kickoff >= d0, Match.kickoff < d0 + dt.timedelta(days=1))
    else:
        q = q.where(Match.kickoff >= dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=3))
    ms = db.scalars(q.order_by(Match.kickoff).limit(300)).all()
    out = []
    for m in ms:
        card = match_card(db, m)
        preds = card["predictions"]
        if mercado:
            preds = [p for p in preds if p["market"] == mercado]
            if not preds:
                continue
            card["predictions"] = preds
            card["main"] = max(preds, key=lambda p: (p["units"], abs(p["edge_pct"] or 0)))
        if solo_value and not any(p["units"] > 0 for p in preds):
            continue
        if unidades and not any(p["units"] == unidades for p in preds):
            continue
        out.append(card)
    return out


@app.get("/api/matches", dependencies=[Depends(require_auth)])
def list_matches(deporte: Optional[str] = None, fecha: Optional[str] = None, mercado: Optional[str] = None,
                 solo_value: bool = False, unidades: Optional[int] = None, tz: float = 0.0, db: Session = Depends(get_db)):
    return {"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "matches": query_matches(db, deporte, fecha, mercado, solo_value, unidades, tz)}


@app.get("/api/matches/{match_id}", dependencies=[Depends(require_auth)])
def get_match(match_id: int, db: Session = Depends(get_db)):
    m = db.get(Match, match_id)
    if not m:
        raise HTTPException(404, "partido no encontrado")
    return match_detail(db, m)


@app.get("/api/health")
def health(full: bool = False, db: Session = Depends(get_db)):
    try:
        db.execute(text("select 1"))
        n_matches = db.scalar(select(func.count(Match.id)))
        n_preds = db.scalar(select(func.count(Prediction.id)))
        db_ok = True
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"base de datos caída: {e}")
    src = cache.sources_status()
    down = sorted(k for k, v in src.items() if v and not v.get("ok"))
    return {"status": "degraded" if (down or not cache.ping()) else "ok", "database": db_ok, "redis": cache.ping(),
            "matches": n_matches, "predictions": n_preds, "last_cycle": cache.get_json("last_cycle"),
            "sources_down": down, "sources": src, "providers": registry.health() if full else None}


@app.websocket("/ws/matches")
async def ws_matches(ws: WebSocket, deporte: Optional[str] = None, solo_value: bool = False):
    """Refresca cuotas y delta cada 30 s (los datos los actualiza el scheduler; aquí solo se releen)."""
    if authenticate_websocket_ticket(ws) is None:
        await ws.close(code=4401, reason="No autorizado")
        return
    await ws.accept()
    try:
        while True:
            db = SessionLocal()
            try:
                data = query_matches(db, deporte, None, None, solo_value, None)
            finally:
                db.close()
            await ws.send_json({"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(), "matches": data})
            await asyncio.sleep(30)
    except (WebSocketDisconnect, RuntimeError):
        return
