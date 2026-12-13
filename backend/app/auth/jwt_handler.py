"""JWT HS256 con algoritmo FIJADO en la verificación (evita la confusión de algoritmos, CVE-2022-29217),
validación de exp, iss y aud, y utilidades de refresh token (hash SHA-256, decisión de rotación).

Usa PyJWT (mantenido) en lugar de python-jose: misma función, menos historial de CVEs. Es una desviación documentada de la especificación.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from typing import Optional

import jwt

ALGORITHM = "HS256"      # fijo: no se lee del token ni de la configuración al verificar


class TokenError(Exception):
    pass


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def create_access_token(*, secret: str, email: str, role: str, issuer: str, audience: str, minutes: int = 30, now: Optional[dt.datetime] = None) -> str:
    now = now or _now()
    payload = {"sub": email, "role": role, "iss": issuer, "aud": audience, "iat": now, "exp": now + dt.timedelta(minutes=minutes), "typ": "access", "jti": uuid.uuid4().hex}
    return jwt.encode(payload, secret, algorithm=ALGORITHM)


def decode_access_token(token: str, *, secret: str, issuer: str, audience: str) -> dict:
    try:
        data = jwt.decode(token, secret, algorithms=[ALGORITHM], issuer=issuer, audience=audience,
                          options={"require": ["exp", "iat", "iss", "aud", "sub"]})
    except jwt.PyJWTError as e:
        raise TokenError(str(e)) from e
    if data.get("typ") != "access":
        raise TokenError("tipo de token incorrecto")
    return data


# ---------------- refresh tokens (opacos, aleatorios; en BD solo el hash) ----------------
def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class RefreshView:
    """Vista mínima de una fila refresh_tokens (permite probar la decisión sin base de datos)."""
    revoked: bool
    expires_at: dt.datetime
    user_active: bool


def decide_refresh(rec: Optional[RefreshView], now: Optional[dt.datetime] = None) -> str:
    """'invalid' (no existe) | 'reuse' (ya usado/revocado → invalidar TODA la familia) | 'expired' | 'inactive' | 'ok'."""
    now = now or _now()
    if rec is None:
        return "invalid"
    if rec.revoked:
        return "reuse"
    if rec.expires_at <= now:
        return "expired"
    if not rec.user_active:
        return "inactive"
    return "ok"
