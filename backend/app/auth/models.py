"""Tablas: authorized_users, refresh_tokens, audit_log (ver alembic 0002)."""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Optional

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


def _now():
    return dt.datetime.now(dt.timezone.utc)


class AuthorizedUser(Base):
    __tablename__ = "authorized_users"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(10), default="user")          # admin | user
    status: Mapped[str] = mapped_column(String(10), default="active")      # active | suspended | deleted
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_login: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("authorized_users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), index=True)         # SHA-256 del token (nunca el token)
    family_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    rotation_counter: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    admin_email: Mapped[str] = mapped_column(String(254))
    action: Mapped[str] = mapped_column(String(32))     # add | suspend | delete | reactivate | login | login_failed | self_ping_failed ...
    target_email: Mapped[Optional[str]] = mapped_column(String(254), nullable=True)
    timestamp: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    extra: Mapped[Optional[dict]] = mapped_column("metadata", JSON, nullable=True)


class WsTicket(Base):
    """Ticket efímero y de un solo uso para autenticar WebSockets desde navegadores."""
    __tablename__ = "ws_tickets"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("authorized_users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), index=True)


class TaskLock(Base):
    """Atomic distributed task lock with an owner token and expiry."""
    __tablename__ = "task_locks"
    name: Mapped[str] = mapped_column(String(200), primary_key=True)
    owner_token: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), index=True)
