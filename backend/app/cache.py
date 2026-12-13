"""Caché clave-valor. Con REDIS_URL usa Redis; SIN Redis (Render gratuito) usa la tabla kv_cache de PostgreSQL (Neon).
Si el almacenamiento falla, todo degrada a 'sin caché' en vez de romper."""
import datetime as dt
import json
import time
from typing import Any, Optional

from .config import settings
from .logs import logj

_r = None
if settings.redis_url:
    try:
        import redis
        _r = redis.Redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=3)
    except Exception as e:  # noqa: BLE001
        logj("warn", "redis_unavailable", error=str(e))
BACKEND = "redis" if _r is not None else "postgres"


def _now():
    return dt.datetime.now(dt.timezone.utc)


# ---------------------------------------------------------------- Postgres (kv_cache)
def _db_get(key):
    from sqlalchemy import select
    from .db import SessionLocal
    from .models import KvCache
    with SessionLocal() as db:
        row = db.scalar(select(KvCache).where(KvCache.key == key))
        if row is None or (row.expires_at and row.expires_at <= _now()):
            return None
        return row.value


def _db_set(key, value, ttl):
    from .db import SessionLocal
    from .models import KvCache
    with SessionLocal() as db:
        row = db.get(KvCache, key)
        exp = _now() + dt.timedelta(seconds=ttl) if ttl else None
        if row is None:
            db.add(KvCache(key=key, value=value, expires_at=exp))
        else:
            row.value, row.expires_at = value, exp
        db.commit()


def get_json(key: str) -> Optional[Any]:
    try:
        if _r is None:
            return _db_get(key)
        v = _r.get(key)
        return json.loads(v) if v else None
    except Exception as e:  # noqa: BLE001
        logj("warn", "cache_get_failed", key=key, error=str(e))
        return None


def set_json(key: str, value: Any, ttl: int = 3600) -> None:
    try:
        if _r is None:
            _db_set(key, json.loads(json.dumps(value, default=str)), ttl)
        else:
            _r.set(key, json.dumps(value, default=str), ex=ttl)
    except Exception as e:  # noqa: BLE001
        logj("warn", "cache_set_failed", key=key, error=str(e))


def try_lock(name: str, ttl: int = 300) -> bool:
    """Evita que dos ejecuciones de la misma tarea se solapen (cron-job.org reintenta). Devuelve True si se obtuvo el candado."""
    try:
        if _r is not None:
            return bool(_r.set(f"lock:{name}", "1", nx=True, ex=ttl))
        cur = _db_get(f"lock:{name}")
        if cur:
            return False
        _db_set(f"lock:{name}", {"at": _now().isoformat()}, ttl)
        return True
    except Exception:  # noqa: BLE001
        return True      # si no se puede bloquear, mejor ejecutar que no ejecutar nunca


def unlock(name: str) -> None:
    try:
        if _r is not None:
            _r.delete(f"lock:{name}")
        else:
            _db_set(f"lock:{name}", None, 1)
    except Exception:  # noqa: BLE001
        pass


def mark_source(name: str, ok: bool, detail: str = "") -> None:
    set_json(f"source:{name}", {"ok": ok, "detail": detail[:300], "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, 7 * 86400)
    logj("info" if ok else "error", "source_status", source=name, ok=ok, detail=detail[:200])


def sources_status() -> dict:
    out = {}
    try:
        if _r is None:
            from sqlalchemy import select
            from .db import SessionLocal
            from .models import KvCache
            with SessionLocal() as db:
                for row in db.scalars(select(KvCache).where(KvCache.key.like("source:%"))):
                    out[row.key.split(":", 1)[1]] = row.value
        else:
            for k in _r.scan_iter("source:*"):
                out[k.split(":", 1)[1]] = get_json(k)
    except Exception:  # noqa: BLE001
        pass
    return out


def enabled() -> bool:
    """True si hay Redis configurado (en v7 normalmente False: no hace falta)."""
    return _r is not None


def ping() -> bool:
    try:
        if _r is None:
            from sqlalchemy import text
            from .db import engine
            with engine.connect() as c:
                c.execute(text("select 1"))
            return True
        return bool(_r.ping())
    except Exception:  # noqa: BLE001
        return False


def publish(channel: str, message: str) -> None:
    """Pub/sub solo con Redis (alimenta el WebSocket /ws/top5). Sin Redis no hace nada: el frontend consulta por HTTP."""
    if _r is None:
        return
    try:
        _r.publish(channel, message)
    except Exception as e:  # noqa: BLE001
        logj("warn", "cache_publish_failed", channel=channel, error=str(e))
