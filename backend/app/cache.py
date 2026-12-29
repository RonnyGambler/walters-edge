"""Caché clave-valor. Con REDIS_URL usa Redis; SIN Redis (Render gratuito) usa la tabla kv_cache de PostgreSQL (Neon).
Si el almacenamiento falla, todo degrada a 'sin caché' en vez de romper."""
import datetime as dt
import json
import secrets
import threading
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

_memory_cache = {}
_memory_lock = threading.RLock()


def _now():
    return dt.datetime.now(dt.timezone.utc)


def _memory_get(key):
    with _memory_lock:
        entry = _memory_cache.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if expires_at is not None and expires_at <= time.monotonic():
            del _memory_cache[key]
            return None
        return value


def _memory_set(key, value, ttl=None):
    with _memory_lock:
        if value is None:
            _memory_cache.pop(key, None)
            return
        expires_at = time.monotonic() + ttl if ttl else None
        _memory_cache[key] = (value, expires_at)


def _memory_items(prefix):
    with _memory_lock:
        now = time.monotonic()
        expired = [key for key, (_, expires_at) in _memory_cache.items()
                   if expires_at is not None and expires_at <= now]
        for key in expired:
            del _memory_cache[key]
        return {key: value for key, (value, _) in _memory_cache.items() if key.startswith(prefix)}


def _memory_try_lock(key, ttl, owner_token=None):
    with _memory_lock:
        entry = _memory_cache.get(key)
        if entry is not None:
            _, expires_at = entry
            if expires_at is None or expires_at > time.monotonic():
                return False
        _memory_cache[key] = (owner_token or secrets.token_urlsafe(24), time.monotonic() + ttl)
        return True


# ---------------------------------------------------------------- Postgres (kv_cache)
def _db_get(key):
    from sqlalchemy import select
    from .db import SessionLocal
    from .models import KvCache
    with SessionLocal() as db:
        row = db.scalar(select(KvCache).where(KvCache.key == key))
        if row is None or (row.expires_at and row.expires_at <= _now()):
            _memory_set(key, None)
            return None
        ttl = (row.expires_at - _now()).total_seconds() if row.expires_at else None
        _memory_set(key, row.value, ttl)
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
        if not v:
            _memory_set(key, None)
            return None
        value = json.loads(v)
        _memory_set(key, value)
        return value
    except Exception as e:  # noqa: BLE001
        logj("warn", "cache_get_failed", key=key, error=str(e))
        return _memory_get(key)


def set_json(key: str, value: Any, ttl: int = 3600) -> None:
    try:
        value = json.loads(json.dumps(value, default=str))
    except Exception as e:  # noqa: BLE001
        logj("warn", "cache_set_failed", key=key, error=str(e))
        return
    try:
        if _r is None:
            _db_set(key, value, ttl)
        else:
            _r.set(key, json.dumps(value, default=str), ex=ttl)
    except Exception as e:  # noqa: BLE001
        logj("warn", "cache_set_failed", key=key, error=str(e))
    finally:
        _memory_set(key, value, ttl)



def reserve_daily_budget(key: str, limit: int, ttl: int = 172800) -> Optional[int]:
    """Atomically reserve one unit from a shared daily budget.

    Returns the new usage count, or None when the limit is exhausted.
    Raises on backend failure: a local-memory fallback is unsafe for shared budgets.
    """
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("budget limit must be a positive integer")
    if not isinstance(ttl, int) or isinstance(ttl, bool) or ttl < 1:
        raise ValueError("budget ttl must be a positive integer")

    if _r is not None:
        script = """
        local current = tonumber(redis.call('GET', KEYS[1]) or '0')
        if current >= tonumber(ARGV[1]) then return 0 end
        current = redis.call('INCR', KEYS[1])
        if redis.call('TTL', KEYS[1]) < 0 then
            redis.call('EXPIRE', KEYS[1], tonumber(ARGV[2]))
        end
        return current
        """
        try:
            result = int(_r.eval(script, 1, key, limit, ttl))
            return result if result > 0 else None
        except Exception as exc:
            logj("error", "daily_budget_reservation_failed", key=key, error=str(exc))
            raise

    # PostgreSQL advisory transaction lock serializes the read/modify/write
    # sequence across workers and application instances.
    from sqlalchemy import select, text
    from .db import SessionLocal
    from .models import KvCache

    try:
        with SessionLocal() as db:
            db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:budget_key))"),
                       {"budget_key": key})
            row = db.scalar(select(KvCache).where(KvCache.key == key).with_for_update())
            now = _now()
            current = 0
            if row is not None and (row.expires_at is None or row.expires_at > now):
                if isinstance(row.value, dict):
                    raw_count = row.value.get("count", 0)
                elif isinstance(row.value, int) and not isinstance(row.value, bool):
                    # Backward compatibility: the previous counter stored a bare integer.
                    raw_count = row.value
                else:
                    raise ValueError("stored daily budget counter is invalid")
                if not isinstance(raw_count, int) or isinstance(raw_count, bool) or raw_count < 0:
                    raise ValueError("stored daily budget counter is invalid")
                current = raw_count
            if current >= limit:
                db.commit()
                return None
            next_count = current + 1
            expires_at = now + dt.timedelta(seconds=ttl)
            if row is None:
                db.add(KvCache(key=key, value={"count": next_count}, expires_at=expires_at))
            else:
                row.value = {"count": next_count}
                row.expires_at = expires_at
            db.commit()
            return next_count
    except Exception as exc:
        logj("error", "daily_budget_reservation_failed", key=key, error=str(exc))
        raise


def try_lock(name: str, ttl: int = 300) -> Optional[str]:
    """Acquire a distributed owner-token lock. Fail closed if its shared backend is unavailable."""
    key = f"lock:{name}"
    token = secrets.token_urlsafe(24)
    try:
        if _r is not None:
            acquired = bool(_r.set(key, token, nx=True, ex=ttl))
            if acquired:
                _memory_set(key, token, ttl)
                return token
            return None

        from sqlalchemy.dialects.postgresql import insert as pg_insert
        from .db import SessionLocal
        from .auth.models import TaskLock

        now = _now()
        exp = now + dt.timedelta(seconds=ttl)
        table = TaskLock.__table__
        stmt = pg_insert(table).values(name=name, owner_token=token, expires_at=exp)
        stmt = stmt.on_conflict_do_update(
            index_elements=[table.c.name],
            set_={"owner_token": token, "expires_at": exp},
            where=table.c.expires_at <= now,
        ).returning(table.c.name)
        with SessionLocal() as db:
            acquired_name = db.execute(stmt).scalar_one_or_none()
            db.commit()
        if acquired_name is None:
            return None
        _memory_set(key, token, ttl)
        return token
    except Exception as e:  # noqa: BLE001
        # Never replace a distributed lock with a process-local lock: another worker
        # could acquire the same job concurrently on a different instance.
        logj("error", "cache_lock_failed_closed", name=name, error=str(e))
        return None


def unlock(name: str, owner_token: Optional[str] = None) -> None:
    """Release only the lock still owned by this execution."""
    if not owner_token:
        return
    key = f"lock:{name}"
    try:
        if _r is not None:
            _r.eval(
                "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end",
                1, key, owner_token,
            )
        else:
            from sqlalchemy import delete
            from .db import SessionLocal
            from .auth.models import TaskLock
            with SessionLocal() as db:
                db.execute(delete(TaskLock).where(
                    TaskLock.name == name, TaskLock.owner_token == owner_token
                ))
                db.commit()
    except Exception as e:  # noqa: BLE001
        logj("warn", "cache_unlock_failed", name=name, error=str(e))
    finally:
        with _memory_lock:
            entry = _memory_cache.get(key)
            if entry is not None and entry[0] == owner_token:
                _memory_cache.pop(key, None)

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
                    ttl = (row.expires_at - _now()).total_seconds() if row.expires_at else None
                    _memory_set(row.key, row.value, ttl)
        else:
            for k in _r.scan_iter("source:*"):
                out[k.split(":", 1)[1]] = get_json(k)
    except Exception as e:  # noqa: BLE001
        logj("warn", "cache_sources_failed", error=str(e))
        return {key.split(":", 1)[1]: value for key, value in _memory_items("source:").items()}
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
