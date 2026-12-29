from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

def _normalize(url: str) -> str:
    """Neon/Render entregan 'postgres://' o 'postgresql://': SQLAlchemy + psycopg3 necesita 'postgresql+psycopg://'."""
    for old in ("postgres://", "postgresql://"):
        if url.startswith(old):
            return "postgresql+psycopg://" + url[len(old):]
    return url


_url = _normalize(settings.database_url)
_args = {"prepare_threshold": None} if "-pooler" in _url else {}      # el pooler de Neon (pgbouncer) no admite prepared statements
# pool pequeño y reciclado: Neon suspende el cómputo tras inactividad y cierra conexiones; Render free tiene solo 512 MB
engine = create_engine(_url, pool_pre_ping=True, pool_size=3, max_overflow=2, pool_recycle=240, connect_args=_args) if _url.startswith("postgresql") else create_engine(_url, pool_pre_ping=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def init_db():
    from . import models  # noqa: F401  (registra las tablas)
    from .auth.models import AuthorizedUser, RefreshToken, AuditLog, WsTicket, TaskLock  # noqa: F401
    Base.metadata.create_all(engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope():
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
