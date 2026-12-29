"""OPCIONAL (VM con Redis, p. ej. Oracle): programación con Celery beat. Los cuerpos de las tareas viven en app/tasks.py.
En Render gratuito NO se usa Celery: cron-job.org llama a /api/cron/* (ver app/api/cron.py y deploy/cron-jobs.md)."""
from celery import Celery
from celery.schedules import crontab

from . import cache, pipeline, tasks
from .config import settings
from .db import init_db, session_scope
from .logs import logj

celery = Celery("walters", broker=settings.redis_url, backend=settings.redis_url)
celery.conf.timezone = "UTC"
celery.conf.beat_schedule = {
    "live-odds-5min": {"task": "app.scheduler.refresh_live_odds", "schedule": 5 * 60},
    "prematch-odds-15min": {"task": "app.scheduler.refresh_prematch_odds", "schedule": 15 * 60},
    "injuries-2h": {"task": "app.scheduler.refresh_injuries", "schedule": 2 * 3600},
    "news-3h": {"task": "app.scheduler.refresh_news", "schedule": 3 * 3600},
    "weather-6h": {"task": "app.scheduler.refresh_weather", "schedule": 6 * 3600},
    "top5-2h": {"task": "app.scheduler.regenerate_top5", "schedule": settings.top5_interval_hours * 3600},
    "soc-shadow-2h": {"task": "app.scheduler.collect_soccer_shadow", "schedule": settings.soccer_shadow_interval_hours * 3600},
    "combo-2h": {"task": "app.scheduler.regenerate_combo", "schedule": settings.top5_interval_hours * 3600},
    "heartbeat-2min": {"task": "app.scheduler.celery_heartbeat", "schedule": 2 * 60},
    "self-ping-5min": {"task": "app.scheduler.self_ping", "schedule": 5 * 60},
    "ratings-top5-daily": {"task": "app.scheduler.recalculate_ratings_and_top5", "schedule": crontab(hour=0, minute=0)},
}

for _name in ("refresh_live_odds", "refresh_prematch_odds", "refresh_injuries", "refresh_news", "refresh_weather",
              "regenerate_top5", "regenerate_combo", "collect_soccer_shadow",
              "recalculate_ratings_and_top5", "bootstrap"):
    celery.task(name=f"app.scheduler.{_name}")(getattr(tasks, _name))


@celery.task(name="app.scheduler.celery_heartbeat")
def celery_heartbeat():
    """Cada 2 min: /health lee este latido (heartbeat:cron) para saber que el planificador está vivo."""
    cache.set_json("heartbeat:cron", {"at": pipeline.now().isoformat()}, 3600)


@celery.task(name="app.scheduler.self_ping")
def self_ping():
    """Cada 5 min: petición a /health local (mantiene activa la VM). Si falla → audit_log action='self_ping_failed'."""
    import httpx
    reason = None
    try:
        r = httpx.get(settings.self_ping_url, timeout=10)
        if r.status_code >= 500:
            reason = f"HTTP {r.status_code}"
    except Exception as e:  # noqa: BLE001
        reason = f"{type(e).__name__}: {e}"[:200]
    if reason:
        from .auth.models import AuditLog
        try:
            init_db()
            with session_scope() as db:
                db.add(AuditLog(admin_email="system", action="self_ping_failed", target_email=None, extra={"reason": reason, "url": settings.self_ping_url}))
        except Exception as e:  # noqa: BLE001
            logj("error", "self_ping_audit_failed", error=str(e))
        logj("error", "self_ping_failed", reason=reason)
    else:
        logj("info", "self_ping_ok")
