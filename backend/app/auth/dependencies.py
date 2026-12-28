"""require_auth / require_admin. El usuario se recarga de la BD en cada petición: suspender o borrar corta el acceso al instante."""
from __future__ import annotations

import datetime as dt

from fastapi import Depends, HTTPException, Request, WebSocket
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal, get_db
from .jwt_handler import TokenError, decode_access_token, hash_token
from .models import AuthorizedUser, WsTicket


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


def authenticate_websocket_ticket(ws: WebSocket):
    """Consume one short-lived ticket atomically; enforce browser Origin and never accept a long-lived JWT in a URL."""
    origin = ws.headers.get("origin", "").rstrip("/")
    allowed_origins = {
        item.strip().rstrip("/")
        for item in settings.cors_origins.split(",")
        if item.strip()
    }
    if not origin or origin not in allowed_origins:
        return None

    raw = ws.query_params.get("ticket", "")
    if len(raw) < 32:
        return None
    with SessionLocal() as db:
        now = dt.datetime.now(dt.timezone.utc)
        user_id = db.execute(
            delete(WsTicket)
            .where(WsTicket.token_hash == hash_token(raw), WsTicket.expires_at > now)
            .returning(WsTicket.user_id)
        ).scalar_one_or_none()
        if user_id is None:
            db.rollback()
            return None
        user = db.get(AuthorizedUser, user_id)
        if not user or user.status != "active":
            db.commit()
            return None
        db.commit()
        return user
