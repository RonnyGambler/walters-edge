"""Tareas de ingesta (funciones planas, SIN Celery). Las llaman:
  · v7 (Render + cron-job.org): app/api/cron.py  → POST /api/cron/*  (protegido con CRON_SECRET)
  · Oracle/VM con Celery:       app/scheduler.py → envoltorios @celery.task
Frecuencias recomendadas (spec v2/v7):

  cada 5 min   : refresh_live_odds        (partidos que empiezan en < 2 h)
  cada 15 min  : refresh_prematch_odds    (próximas 48 h + fixtures + xG + decisión)
  cada 2 h     : refresh_injuries, regenerate_top5
  cada 3 h     : refresh_news
  cada 6 h     : refresh_weather
  00:00 UTC    : recalculate_ratings_and_top5
  una vez      : bootstrap -> `celery -A app.scheduler.celery call app.scheduler.bootstrap`
"""
import time

from . import cache, pipeline
from .api import top5
from .config import settings
from .db import init_db, session_scope
from .logs import logj


def _guard(name):
    """Un fallo no tumba el worker: se registra y el siguiente ciclo reintenta."""
    def deco(fn):
        def run(*a, **k):
            try:
                init_db()
                return fn(*a, **k)
            except Exception as e:  # noqa: BLE001
                cache.mark_source(f"task:{name}", False, str(e))
                logj("error", "task_failed", task=name, error=str(e))
        run.__name__ = fn.__name__
        return run
    return deco


def _decide(db):
    from .engine.pipeline import run_all
    run_all(db)


def run_pipeline_job():
    from .engine.pipeline import run_all
    with session_scope() as db:
        n = run_all(db)
    logj("info", "run_pipeline_done", predictions=n)


@_guard("live_odds")
def refresh_live_odds():
    """Cada 5 min: reutiliza el snapshot común de 72 h; el proveedor se refresca como máximo cada 12 h."""
    with session_scope() as db:
        n = pipeline.ingest_odds(db, hours=72, commit=False)
        _decide(db)
    cache.mark_source("task:live_odds", True, f"{n} eventos")
    cache.set_json("last_odds_refresh", {"at": pipeline.now().isoformat(), "events": n}, 86400)


@_guard("prematch_odds")
def refresh_prematch_odds():
    """Cada 15 min: reutiliza el mismo snapshot de cuotas (72 h) + fixtures + xG + decisión."""
    with session_scope() as db:
        n = pipeline.ingest_odds(db, hours=72, commit=False)
        pipeline.attach_fixtures(db, commit=False)
        ms = pipeline.upcoming_matches(db, 48)
        pipeline.refresh_team_stats(db, ms, commit=False)
        _decide(db)
    cache.mark_source("task:prematch_odds", True, f"{n} eventos")
    cache.set_json("last_odds_refresh", {"at": pipeline.now().isoformat(), "events": n}, 86400)
    cache.set_json("last_cycle", {"at": pipeline.now().isoformat(), "events": n}, 86400)


@_guard("injuries")
def refresh_injuries():
    with session_scope() as db:
        pipeline.refresh_injuries(db, commit=False)
        _decide(db)
    cache.mark_source("task:injuries", True)


@_guard("news")
def refresh_news():
    with session_scope() as db:
        pipeline.refresh_news(db, pipeline.upcoming_matches(db), commit=False)
        _decide(db)
    cache.mark_source("task:news", True)


@_guard("weather")
def refresh_weather():
    with session_scope() as db:
        pipeline.refresh_weather(db, pipeline.upcoming_matches(db, 7 * 24), commit=False)
        _decide(db)
    cache.mark_source("task:weather", True)


@_guard("soc_shadow")
def collect_soccer_shadow():
    """Cada 2 h: registra predicciones SOC shadow con datos verificados disponibles antes del cálculo."""
    from .engine.shadow_collection import collect_soccer_shadow_predictions
    with session_scope() as db:
        report = collect_soccer_shadow_predictions(db)
    cache.mark_source(
        "task:soc_shadow", True,
        f"considered={report.considered}, recorded={report.recorded}, "
        f"existing={report.already_recorded}, insufficient={report.insufficient_history}, "
        f"invalid={report.invalid}",
    )
    logj(
        "info", "soc_shadow_collection_done",
        considered=report.considered, recorded=report.recorded,
        already_recorded=report.already_recorded,
        insufficient_history=report.insufficient_history, invalid=report.invalid,
        engine_version=report.engine_version,
    )


@_guard("top5")
def regenerate_top5():
    """Cada 2 h: regenera el Top 5 (hoy y mañana), guarda versión en top5_history y avisa por Redis -> WebSocket."""
    with session_scope() as db:
        r = top5.generate_and_store(db, commit=False)
    top5.publish_top5_updates(r)
    cache.mark_source("task:top5", True, f"{sum(len(x['picks']) for x in r)} picks")


@_guard("ratings_top5")
def recalculate_ratings_and_top5():
    """00:00 UTC: 1) resultados del día anterior 2) power ratings 3) Top 5 hoy/mañana 4) historial 5) evento WS 6) logs."""
    t0 = time.monotonic()
    with session_scope() as db:
        pipeline.ingest_results(db, commit=False)
        pipeline.settle_predictions(db, commit=False)
        from .engine.shadow_settlement import settle_soccer_shadow_predictions
        shadow_settled = settle_soccer_shadow_predictions(db)
        hfa_by_sport = pipeline.recompute_ratings(db, commit=False)
        from .engine.pipeline import run_all
        run_all(db)
        r = top5.generate_and_store(db, commit=False)
    pipeline.publish_rating_hfa(hfa_by_sport)
    top5.publish_top5_updates(r)
    logj("info", "ratings_top5_done", seconds=round(time.monotonic() - t0, 2), picks=[len(x["picks"]) for x in r], shadow_settled=shadow_settled)


@_guard("bootstrap")
def bootstrap():
    with session_scope() as db:
        pipeline.ingest_results(db, bootstrap=True, commit=False)
        hfa_by_sport = pipeline.recompute_ratings(db, commit=False)
    pipeline.publish_rating_hfa(hfa_by_sport)
    refresh_prematch_odds()
    refresh_injuries()
    regenerate_top5()


@_guard("combo")
def regenerate_combo():
    import datetime as dt
    from .api import combo
    with session_scope() as db:
        combo.store_combo(db, dt.datetime.now(dt.timezone.utc).date().isoformat(), commit=False)
    cache.mark_source("task:combo", True)
