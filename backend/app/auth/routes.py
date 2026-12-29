"""Rutas /api/auth/* y /api/admin/*. Ver README (sección Usuarios)."""
from __future__ import annotations

import datetime as dt
import re
import uuid
import secrets
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from slowapi import Limiter
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..logs import logj
from .dependencies import require_admin, require_auth
from .jwt_handler import RefreshView, create_access_token, decide_refresh, hash_token, new_refresh_token
from .models import AuditLog, AuthorizedUser, RefreshToken, WsTicket
from .security import client_ip, hash_password, password_ok, verify_password

# 5 intentos por IP cada 15 min. Redis configurado = límite compartido; si falla, no degradar silenciosamente a memoria.
# Sin REDIS_URL se usa memoria local (válido para una sola instancia; no escalar horizontalmente así).
limiter = Limiter(key_func=client_ip, storage_uri=settings.redis_url or "memory://", swallow_errors=False, in_memory_fallback_enabled=False)
router = APIRouter()
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _now():
    return dt.datetime.now(dt.timezone.utc)


def audit(db: Session, admin_email: str, action: str, target: Optional[str] = None, **meta):
    db.add(AuditLog(admin_email=admin_email, action=action, target_email=target, extra=meta or None))


def _issue(db: Session, user: AuthorizedUser, family: Optional[uuid.UUID] = None, counter: int = 0) -> dict:
    access = create_access_token(secret=settings.jwt_secret, email=user.email, role=user.role, issuer=settings.jwt_issuer,
                                 audience=settings.jwt_audience, minutes=settings.access_token_expire_minutes)
    refresh = new_refresh_token()
    exp = _now() + dt.timedelta(days=settings.refresh_token_expire_days)
    db.add(RefreshToken(user_id=user.id, token_hash=hash_token(refresh), family_id=family or uuid.uuid4(), rotation_counter=counter, expires_at=exp))
    return {"access_token": access, "refresh_token": refresh, "token_type": "bearer",
            "expires_in": settings.access_token_expire_minutes * 60, "refresh_expires_at": exp.isoformat(),
            "user": {"email": user.email, "role": user.role}}


def _revoke_user_tokens(db: Session, user_id):
    db.execute(update(RefreshToken).where(RefreshToken.user_id == user_id).values(revoked=True))


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=200)


@router.post("/api/auth/login")
@limiter.limit(settings.login_rate_limit)
def login(request: Request, body: LoginIn, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    user = db.scalar(select(AuthorizedUser).where(AuthorizedUser.email == email))
    ok = verify_password(body.password, user.hashed_password if user else None)
    # rechaza si no está en authorized_users con status='active', aunque las credenciales sean válidas
    if not (user and ok and user.status == "active"):
        audit(db, email[:254], "login_failed", ip=client_ip(request), reason="credenciales" if not ok else "estado:" + (user.status if user else "?"))
        db.commit()
        raise HTTPException(401, "Credenciales inválidas o usuario no autorizado")
    user.last_login = _now()
    out = _issue(db, user)
    audit(db, user.email, "login", user.email, ip=client_ip(request))
    db.commit()
    return out


@router.post("/api/auth/ws-ticket")
def create_ws_ticket(user: AuthorizedUser = Depends(require_auth), db: Session = Depends(get_db)):
    """Emite un ticket aleatorio de un solo uso; vence en 60 segundos."""
    token = secrets.token_urlsafe(32)
    expires = _now() + dt.timedelta(seconds=60)
    db.execute(delete(WsTicket).where(WsTicket.expires_at <= _now()))
    db.add(WsTicket(token_hash=hash_token(token), user_id=user.id, expires_at=expires))
    db.commit()
    return {"ticket": token, "expires_at": expires.isoformat()}

@router.post("/api/auth/refresh")
def refresh(body: RefreshIn, db: Session = Depends(get_db)):
    rec = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(body.refresh_token)))
    # Serialize refresh issuance with account suspension/deletion. The admin
    # path locks this same user row before revoking the family's tokens.
    user = (
        db.scalar(select(AuthorizedUser).where(AuthorizedUser.id == rec.user_id).with_for_update())
        if rec else None
    )
    verdict = decide_refresh(RefreshView(rec.revoked, rec.expires_at if rec.expires_at.tzinfo else rec.expires_at.replace(tzinfo=dt.timezone.utc), bool(user and user.status == "active")) if rec else None)
    if verdict == "reuse":    # token ya usado: alguien lo copió → se invalida TODA la familia
        db.execute(update(RefreshToken).where(RefreshToken.family_id == rec.family_id).values(revoked=True))
        audit(db, user.email if user else "?", "refresh_reuse_detected", user.email if user else None, family=str(rec.family_id))
        db.commit()
        logj("warn", "refresh_reuse", family=str(rec.family_id))
        raise HTTPException(401, "Sesión invalidada por seguridad. Inicia sesión de nuevo.")
    if verdict != "ok":
        raise HTTPException(401, "Refresh token inválido o expirado")
    # Revocación condicional atómica: solo una solicitud concurrente puede rotar este token.
    consumed = db.execute(
        update(RefreshToken)
        .where(RefreshToken.id == rec.id, RefreshToken.revoked.is_(False), RefreshToken.expires_at > _now())
        .values(revoked=True)
        .returning(RefreshToken.id)
    ).scalar_one_or_none()
    if consumed is None:
        # Otra petición ganó la carrera después de que esta leyera el token activo.
        # No revocar la nueva sesión: una repetición posterior verá revoked=True y activará reuse.
        db.rollback()
        raise HTTPException(401, "Refresh token ya utilizado")
    out = _issue(db, user, rec.family_id, rec.rotation_counter + 1)
    db.commit()
    return out


@router.post("/api/auth/logout")
def logout(body: RefreshIn, user: AuthorizedUser = Depends(require_auth), db: Session = Depends(get_db)):
    # Use the same account-row lock as refresh/suspension so a concurrent
    # rotation cannot insert a fresh family token after logout has revoked it.
    locked_user = db.scalar(
        select(AuthorizedUser).where(AuthorizedUser.id == user.id).with_for_update()
    )
    if locked_user is None:
        return {"ok": True}
    rec = db.scalar(select(RefreshToken).where(
        RefreshToken.token_hash == hash_token(body.refresh_token),
        RefreshToken.user_id == locked_user.id,
    ))
    if rec:
        db.execute(update(RefreshToken).where(RefreshToken.family_id == rec.family_id).values(revoked=True))
        db.commit()
    else:
        db.rollback()
    return {"ok": True}


@router.get("/api/auth/me")
def me(user: AuthorizedUser = Depends(require_auth)):
    return {"email": user.email, "role": user.role, "status": user.status, "last_login": user.last_login.isoformat() if user.last_login else None}


# ------------------------------------------------------------------ administración
class UserIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    role: str = "user"
    notes: Optional[str] = Field(None, max_length=500)


class UserPatch(BaseModel):
    role: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = Field(None, max_length=500)


def _row(u: AuthorizedUser) -> dict:
    return {"email": u.email, "role": u.role, "status": u.status, "notes": u.notes,
            "created_at": u.created_at.isoformat() if u.created_at else None, "last_login": u.last_login.isoformat() if u.last_login else None}


def _lock_active_admins(db: Session) -> list[AuthorizedUser]:
    """Serialize admin privilege reductions against the complete active-admin set."""
    return db.scalars(
        select(AuthorizedUser)
        .where(AuthorizedUser.role == "admin", AuthorizedUser.status == "active")
        .order_by(AuthorizedUser.email)
        .with_for_update()
    ).all()


def _admins_left(db: Session, excluding: str) -> int:
    return len(db.scalars(select(AuthorizedUser).where(AuthorizedUser.role == "admin", AuthorizedUser.status == "active", AuthorizedUser.email != excluding)).all())


@router.get("/api/admin/users")
def list_users(admin: AuthorizedUser = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(AuthorizedUser).order_by(AuthorizedUser.created_at)).all()
    return {"users": [_row(u) for u in rows]}


@router.get("/api/admin/audit")
def audit_list(limit: int = 100, admin: AuthorizedUser = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.timestamp.desc()).limit(min(max(limit, 1), 500))).all()
    return {"audit": [{"admin": r.admin_email, "action": r.action, "target": r.target_email, "at": r.timestamp.isoformat(), "meta": r.extra} for r in rows]}


@router.post("/api/admin/users", status_code=201)
def add_user(body: UserIn, admin: AuthorizedUser = Depends(require_admin), db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Email inválido")
    if body.role not in ("admin", "user"):
        raise HTTPException(422, "role debe ser admin o user")
    if not password_ok(body.password):
        raise HTTPException(422, "La contraseña debe tener al menos 10 caracteres y máximo 72 bytes UTF-8, con letras y números")
    if db.scalar(select(AuthorizedUser).where(AuthorizedUser.email == email)):
        raise HTTPException(409, "Ese email ya existe")
    u = AuthorizedUser(email=email, hashed_password=hash_password(body.password), role=body.role, notes=body.notes)
    db.add(u)
    audit(db, admin.email, "add", email, role=body.role)
    db.commit()
    return _row(u)


@router.patch("/api/admin/users/{email}")
def patch_user(email: str, body: UserPatch, admin: AuthorizedUser = Depends(require_admin), db: Session = Depends(get_db)):
    email = email.strip().lower()
    u = db.scalar(select(AuthorizedUser).where(AuthorizedUser.email == email))
    if not u:
        raise HTTPException(404, "Usuario no encontrado")
    if body.status is not None and body.status not in ("active", "suspended"):
        raise HTTPException(422, "status debe ser active o suspended (para borrar usa DELETE)")
    if body.role is not None and body.role not in ("admin", "user"):
        raise HTTPException(422, "role debe ser admin o user")
    lowering = (body.status == "suspended") or (body.role == "user" and u.role == "admin")
    if lowering and u.role == "admin":
        # Lock every active admin in a deterministic order before counting. A
        # plain COUNT permits two concurrent requests to suspend each other's
        # last-admin protection and leave the system without an administrator.
        _lock_active_admins(db)
        u = db.scalar(select(AuthorizedUser).where(AuthorizedUser.email == email).with_for_update())
        if u is None:
            raise HTTPException(404, "Usuario no encontrado")
        lowering = (body.status == "suspended") or (body.role == "user" and u.role == "admin")
        if lowering and u.role == "admin" and _admins_left(db, email) == 0:
            raise HTTPException(409, "No puedes dejar el sistema sin ningún admin activo")
    else:
        # Refresh issuance locks the same user row; suspension and token
        # revocation therefore commit before or after, never in between them.
        u = db.scalar(select(AuthorizedUser).where(AuthorizedUser.email == email).with_for_update())
        if u is None:
            raise HTTPException(404, "Usuario no encontrado")
    if body.status and body.status != u.status:
        audit(db, admin.email, "suspend" if body.status == "suspended" else "reactivate", email)
        if body.status == "suspended":
            _revoke_user_tokens(db, u.id)
        u.status = body.status
    if body.role and body.role != u.role:
        audit(db, admin.email, "role_change", email, old=u.role, new=body.role)
        u.role = body.role
    if body.notes is not None:
        u.notes = body.notes
    db.commit()
    return _row(u)


@router.delete("/api/admin/users/{email}")
def delete_user(email: str, admin: AuthorizedUser = Depends(require_admin), db: Session = Depends(get_db)):
    email = email.strip().lower()
    u = db.scalar(select(AuthorizedUser).where(AuthorizedUser.email == email))
    if not u:
        raise HTTPException(404, "Usuario no encontrado")
    if u.role == "admin" and u.status == "active":
        _lock_active_admins(db)
        u = db.scalar(select(AuthorizedUser).where(AuthorizedUser.email == email).with_for_update())
        if u is None:
            raise HTTPException(404, "Usuario no encontrado")
        if u.role == "admin" and u.status == "active" and _admins_left(db, email) == 0:
            raise HTTPException(409, "No puedes borrar al último admin activo")
    else:
        u = db.scalar(select(AuthorizedUser).where(AuthorizedUser.email == email).with_for_update())
        if u is None:
            raise HTTPException(404, "Usuario no encontrado")
    u.status = "deleted"          # soft delete
    _revoke_user_tokens(db, u.id)
    audit(db, admin.email, "delete", email)
    db.commit()
    return {"ok": True, "email": email, "status": "deleted"}
