"""Lógica pura de /health (sin FastAPI ni BD: se puede probar aislada)."""
import datetime as dt
from typing import Optional


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def age_check(at: Optional[dt.datetime], max_age: dt.timedelta, now: Optional[dt.datetime] = None) -> dict:
    """{status: ok|stale|never, at, age_minutes}"""
    now = now or utcnow()
    if at is None:
        return {"status": "never", "at": None, "age_minutes": None}
    if at.tzinfo is None:
        at = at.replace(tzinfo=dt.timezone.utc)
    age = (now - at).total_seconds() / 60
    return {"status": "ok" if age <= max_age.total_seconds() / 60 else "stale", "at": at.isoformat(), "age_minutes": round(age, 1)}


def compute_global_status(checks: dict) -> str:
    """unhealthy: BD caída (o Redis caído SI está configurado). degraded: planificador/Top 5/cuotas retrasados."""
    if checks.get("database") != "ok" or checks.get("redis", "ok") not in ("ok", "disabled"):
        return "unhealthy"
    for k in ("celery_worker", "cron_scheduler", "last_top5_generation", "last_odds_refresh"):
        if k not in checks:
            continue
        v = checks[k]
        if not isinstance(v, dict) or v.get("status") != "ok":
            return "degraded"
    return "healthy"
