"""require_auth / require_admin. El usuario se recarga de la BD en cada petición: suspender o borrar corta el acceso al instante."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from .jwt_handler import TokenError, decode_access_token
from .models import AuthorizedUser


def _bearer(request: Request) -> str:
    h = request.headers.get("authorization", "")
    if not h.lower().startswith("bearer ") or len(h) < 20:
        raise HTTPException(401, "Falta el token de acceso", headers={"WWW-Authenticate": "Bearer"})
    return h[7:].strip()


def require_auth(request: Request, db: Session = Depends(get_db)) -> AuthorizedUser:
    try:
        claims = decode_access_token(_bearer(request), secret=settings.jwt_secret, issuer=settings.jwt_issuer, audience=settings.jwt_audience)
    except TokenError:
        raise HTTPException(401, "Token inválido o expirado", headers={"WWW-Authenticate": "Bearer"})
    user = db.scalar(select(AuthorizedUser).where(AuthorizedUser.email == claims["sub"]))
    if not user or user.status != "active":
        raise HTTPException(401, "Usuario no autorizado")
    return user


def require_admin(user: AuthorizedUser = Depends(require_auth)) -> AuthorizedUser:
    if user.role != "admin":
        raise HTTPException(403, "Se requiere rol admin")
    return user
