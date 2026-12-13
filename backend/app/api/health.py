"""GET /health — público, sin auth (UptimeRobot / LED del frontend / self-ping).

GET /api/ping → {"status":"alive"} sin BD (keep-alive).

healthy   → todo ok.
degraded  → BD ok (y Redis si existe), pero el latido del planificador cron (>10 min), el último Top 5 (>26 h) o la última carga de cuotas están retrasados. HTTP 200.
unhealthy → BD (o Redis, si está configurado) caída. HTTP 503.
"""
from __future__ import annotations

import datetime as dt
from typing import Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from ..config import settings
from ..healthcore import age_check, compute_global_status, utcnow  # noqa: F401

router = APIRouter()


def check_postgres() -> str:
    try:
        from sqlalchemy import text
        from ..db import engine
        with engine.connect() as c:
            c.execute(text("select 1"))
        return "ok"
    except Exception as e:  # noqa: BLE001
        return f"fail: {type(e).__name__}"


def check_redis() -> str:
    try:
        from .. import cache
        if not cache.enabled():
            return "disabled"          # v7: sin Redis (caché en PostgreSQL)
        return "ok" if cache.ping() else "fail: sin respuesta"
    except Exception as e:  # noqa: BLE001
        return f"fail: {type(e).__name__}"


def _parse(v) -> Optional[dt.datetime]:
    try:
        return dt.datetime.fromisoformat(v) if v else None
    except Exception:  # noqa: BLE001
        return None


def last_top5() -> Optional[dt.datetime]:
    try:
        from sqlalchemy import func, select
        from ..db import SessionLocal
        from ..models import Top5History
        with SessionLocal() as db:
            return db.scalar(select(func.max(Top5History.generated_at)))
    except Exception:  # noqa: BLE001
        return None


def build_checks(now: Optional[dt.datetime] = None) -> dict:
    from .. import cache
    now = now or utcnow()
    db_s, redis_s = check_postgres(), check_redis()
    store_ok = db_s == "ok" and redis_s in ("ok", "disabled")
    # cualquier llamada de cron-job.org (o el latido de Celery) deja "heartbeat:cron"
    hb = _parse((cache.get_json("heartbeat:cron") or {}).get("at")) if store_ok else None
    odds = _parse((cache.get_json("last_odds_refresh") or {}).get("at")) if store_ok else None
    t5 = last_top5() if db_s == "ok" else None
    out = {"api": "ok", "database": db_s, "cron_scheduler": age_check(hb, dt.timedelta(minutes=settings.heartbeat_stale_minutes), now),
           "last_top5_generation": age_check(t5, dt.timedelta(hours=settings.top5_stale_hours), now),
           "last_odds_refresh": age_check(odds, dt.timedelta(minutes=settings.odds_stale_minutes), now)}
    if redis_s != "disabled":
        out["redis"] = redis_s
    return out


@router.get("/api/ping")
def ping():
    """Keep-alive para UptimeRobot (anti-sleep de Render): instantáneo, sin tocar la base de datos."""
    return JSONResponse({"status": "alive"}, headers={"Cache-Control": "no-store"})


@router.get("/health")
def health_check():
    checks = build_checks()
    status = compute_global_status(checks)
    return JSONResponse({"status": status, "checks": checks, "timestamp": utcnow().isoformat()}, status_code=503 if status == "unhealthy" else 200,
                        headers={"Cache-Control": "no-store"})
