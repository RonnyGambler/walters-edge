"""Solo para ejecutar los tests donde no hay paquetes de red/BD instalados (p. ej. sandbox sin pip).
En Docker/CI con requirements.txt instalados NO se usa nada de esto."""
import sys
import types


def _missing(name):
    try:
        __import__(name)
        return False
    except ImportError:
        return True


if _missing("pydantic_settings"):
    from pydantic.fields import FieldInfo
    m = types.ModuleType("pydantic_settings")

    class BaseSettings:
        def __init__(self):
            for k in dir(type(self)):
                v = getattr(type(self), k)
                if isinstance(v, FieldInfo):
                    setattr(self, k, v.default)

    m.BaseSettings, m.SettingsConfigDict = BaseSettings, dict
    sys.modules["pydantic_settings"] = m
if _missing("httpx"):
    sys.modules["httpx"] = types.ModuleType("httpx")
if _missing("redis"):
    r = types.ModuleType("redis")

    class Redis:
        @classmethod
        def from_url(cls, *a, **k):
            return cls()

        def __getattr__(self, n):
            def f(*a, **k):
                raise ConnectionError("sin redis (shim)")
            return f

    r.Redis = Redis
    sys.modules["redis"] = r
