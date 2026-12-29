"""Endpoints para el planificador EXTERNO (cron-job.org). Sustituyen a Celery en Render gratuito.

Seguridad: Authorization: Bearer <CRON_SECRET> (comparación en tiempo constante). Sin CRON_SECRET configurado (o con menos de 24 caracteres)
los endpoints responden 503: nunca quedan abiertos por olvido.
Diseño: cada endpoint responde 202 al instante y ejecuta la tarea en segundo plano (cron-job.org corta a los ~30 s); un candado impide
que dos ejecuciones de la misma tarea se solapen. Cada llamada autenticada escribe heartbeat:cron (lo lee /health).
"""
from __future__ import annotations

import hmac

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request

from .. import cache, pipeline, tasks
from ..config import settings
from ..logs import logj

router = APIRouter(prefix="/api/cron", tags=["cron"])

JOBS = {   # ruta → (función, candado en segundos, frecuencia recomendada)
    "refresh-live-odds": (tasks.refresh_live_odds, 240, "cada 5 min"),
    "refresh-prematch-odds": (tasks.refresh_prematch_odds, 840, "cada 15 min"),
    "refresh-injuries": (tasks.refresh_injuries, 1800, "cada 2 h"),
    "refresh-weather": (tasks.refresh_weather, 1800, "cada 6 h"),
    "refresh-news": (tasks.refresh_news, 1800, "cada 3 h (opcional)"),
    "regenerate-top5": (lambda: (tasks.regenerate_top5(), tasks.regenerate_combo()), 900, "cada 2 h (opcional; el job diario ya lo hace)"),
    "collect-soccer-shadow": (tasks.collect_soccer_shadow, 1800, "cada 2 h (predicciones SOC shadow sin stakes)"),
    "recalculate-ratings": (tasks.recalculate_ratings_and_top5, 1800, "diario 00:00 UTC"),
    "run-pipeline": (tasks.run_pipeline_job, 1500, "cada 30 min (motor Walters + datos reales)"),
    "bootstrap": (tasks.bootstrap, 3000, "UNA vez tras el despliegue"),
}


def require_cron(request: Request) -> None:
    secret = settings.cron_secret
    if len(secret) < 24:
        raise HTTPException(503, "Cron desactivado: define CRON_SECRET (24+ caracteres) en el entorno")
    h = request.headers.get("authorization", "")
    given = h[7:].strip() if h.lower().startswith("bearer ") else ""
    if not hmac.compare_digest(given.encode(), secret.encode()):
        logj("warn", "cron_unauthorized", endpoint=request.url.path)
        raise HTTPException(401, "No autorizado", headers={"WWW-Authenticate": "Bearer"})


def _run(name: str, owner_token: str, fn):
    try:
        fn()
    finally:
        cache.unlock(name, owner_token)


def _make(name: str):
    fn, ttl, _freq = JOBS[name]

    @router.post("/" + name, status_code=202, dependencies=[Depends(require_cron)], name=name)
    def endpoint(bg: BackgroundTasks):
        cache.set_json("heartbeat:cron", {"at": pipeline.now().isoformat(), "job": name}, 3600)
        owner_token = cache.try_lock(name, ttl)
        if not owner_token:
            return {"status": "already_running", "job": name}
        bg.add_task(_run, name, owner_token, fn)
        return {"status": "started", "job": name}
    return endpoint


for _n in JOBS:
    _make(_n)
