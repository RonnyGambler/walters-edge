"""PostgreSQL integration coverage for the P0 distributed lock and refresh rotation."""
import concurrent.futures
import datetime as dt
import os
import threading
import unittest
import uuid

import pytest

if not os.getenv("DATABASE_URL", "").startswith(("postgresql://", "postgresql+psycopg://")):
    pytest.skip("requires PostgreSQL DATABASE_URL", allow_module_level=True)

import tests._shims  # noqa: F401
from fastapi import HTTPException
from sqlalchemy import select, update

from app import cache
cache._r = None  # force the PostgreSQL path; CI intentionally has no Redis service
from app.auth.jwt_handler import hash_token, new_refresh_token
from app.auth.models import AuthorizedUser, RefreshToken, TaskLock, WsTicket
from app.auth.routes import RefreshIn, UserPatch, logout, patch_user, refresh
from app.auth.dependencies import authenticate_websocket_ticket
from app.db import SessionLocal, init_db


@pytest.fixture(scope="module", autouse=True)
def schema():
    init_db()


def test_postgres_lock_is_atomic_and_owner_safe():
    name = "pytest-" + uuid.uuid4().hex
    first = cache.try_lock(name, ttl=300)
    assert first
    assert cache.try_lock(name, ttl=300) is None
    with SessionLocal() as db:
        db.execute(update(TaskLock).where(TaskLock.name == name).values(expires_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=1)))
        db.commit()
    second = cache.try_lock(name, ttl=300)
    assert second and second != first
    cache.unlock(name, first)
    assert cache.try_lock(name, ttl=300) is None
    cache.unlock(name, second)
    third = cache.try_lock(name, ttl=300)
    assert third
    cache.unlock(name, third)


def test_refresh_token_rotation_allows_only_one_winner():
    user_id = uuid.uuid4()
    family_id = uuid.uuid4()
    raw = new_refresh_token()
    now = dt.datetime.now(dt.timezone.utc)
    with SessionLocal() as db:
        db.add(AuthorizedUser(id=user_id, email=f"{user_id.hex}@example.test", hashed_password="unused", role="user", status="active"))
        db.add(RefreshToken(user_id=user_id, token_hash=hash_token(raw), family_id=family_id, rotation_counter=0, expires_at=now + dt.timedelta(days=1), revoked=False))
        db.commit()

    def attempt():
        with SessionLocal() as db:
            try:
                return refresh(RefreshIn(refresh_token=raw), db)
            except HTTPException as exc:
                return exc.status_code

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: attempt(), range(2)))
        assert sum(isinstance(item, dict) for item in results) == 1
        assert sum(item == 401 for item in results) == 1
    finally:
        with SessionLocal() as db:
            user = db.get(AuthorizedUser, user_id)
            if user:
                db.delete(user)
                db.commit()


def test_websocket_ticket_is_single_use():
    user_id = uuid.uuid4()
    raw = new_refresh_token()
    now = dt.datetime.now(dt.timezone.utc)
    with SessionLocal() as db:
        user = AuthorizedUser(id=user_id, email=f"{user_id.hex}@example.test", hashed_password="unused", role="user", status="active")
        db.add(user)
        db.add(WsTicket(token_hash=hash_token(raw), user_id=user_id, expires_at=now + dt.timedelta(seconds=60)))
        db.commit()

    class Socket:
        query_params = {"ticket": raw}
        headers = {"origin": "https://ronnygambler.github.io"}

    class UntrustedOriginSocket:
        query_params = {"ticket": raw}
        headers = {"origin": "https://evil.example"}

    try:
        # Un origen no autorizado no debe consumir un ticket válido.
        assert authenticate_websocket_ticket(UntrustedOriginSocket()) is None
        authenticated = authenticate_websocket_ticket(Socket())
        replay = authenticate_websocket_ticket(Socket())
        assert authenticated is not None
        assert authenticated.id == user_id
        assert replay is None
    finally:
        with SessionLocal() as db:
            user = db.get(AuthorizedUser, user_id)
            if user:
                db.delete(user)
                db.commit()

def test_websocket_ticket_rejects_expired_ticket_and_suspended_user():
    user_id = uuid.uuid4()
    expired_raw = new_refresh_token()
    suspended_raw = new_refresh_token()
    now = dt.datetime.now(dt.timezone.utc)
    with SessionLocal() as db:
        user = AuthorizedUser(id=user_id, email=f"{user_id.hex}@example.test", hashed_password="unused", role="user", status="suspended")
        db.add(user)
        db.add(WsTicket(token_hash=hash_token(expired_raw), user_id=user_id, expires_at=now - dt.timedelta(seconds=1)))
        db.add(WsTicket(token_hash=hash_token(suspended_raw), user_id=user_id, expires_at=now + dt.timedelta(seconds=60)))
        db.commit()

    class ExpiredSocket:
        query_params = {"ticket": expired_raw}
        headers = {"origin": "https://ronnygambler.github.io"}

    class SuspendedSocket:
        query_params = {"ticket": suspended_raw}
        headers = {"origin": "https://ronnygambler.github.io"}

    try:
        assert authenticate_websocket_ticket(ExpiredSocket()) is None
        assert authenticate_websocket_ticket(SuspendedSocket()) is None
    finally:
        with SessionLocal() as db:
            user = db.get(AuthorizedUser, user_id)
            if user:
                db.delete(user)
                db.commit()



def test_concurrent_admin_reductions_cannot_remove_last_active_admin():
    ids = [uuid.uuid4(), uuid.uuid4()]
    emails = [f"{value.hex}@example.test" for value in ids]
    with SessionLocal() as db:
        for user_id, email in zip(ids, emails):
            db.add(AuthorizedUser(
                id=user_id, email=email, hashed_password="unused",
                role="admin", status="active",
            ))
        db.commit()

    barrier = threading.Barrier(2)

    def reduce_admin(email):
        with SessionLocal() as db:
            barrier.wait(timeout=5)
            try:
                patch_user(
                    email=email,
                    body=UserPatch(status="suspended"),
                    admin=type("Actor", (), {"email": "ci-actor@example.test"})(),
                    db=db,
                )
                return "suspended"
            except HTTPException as exc:
                db.rollback()
                return exc.status_code

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(reduce_admin, emails))
        assert sorted(str(value) for value in results) == ["409", "suspended"]
        with SessionLocal() as db:
            active_admins = db.scalars(
                select(AuthorizedUser).where(
                    AuthorizedUser.role == "admin",
                    AuthorizedUser.status == "active",
                )
            ).all()
            assert len(active_admins) == 1
    finally:
        with SessionLocal() as db:
            for user_id in ids:
                user = db.get(AuthorizedUser, user_id)
                if user:
                    db.delete(user)
            db.commit()


def test_refresh_cannot_issue_a_session_after_account_suspension_wins_the_lock():
    user_id = uuid.uuid4()
    raw = new_refresh_token()
    email = f"{user_id.hex}@example.test"
    now = dt.datetime.now(dt.timezone.utc)
    with SessionLocal() as db:
        db.add(AuthorizedUser(
            id=user_id, email=email, hashed_password="unused",
            role="user", status="active",
        ))
        db.add(RefreshToken(
            user_id=user_id, token_hash=hash_token(raw), family_id=uuid.uuid4(),
            rotation_counter=0, expires_at=now + dt.timedelta(days=1), revoked=False,
        ))
        db.commit()

    started = threading.Event()

    def attempt_refresh():
        started.set()
        with SessionLocal() as db:
            try:
                return refresh(RefreshIn(refresh_token=raw), db)
            except HTTPException as exc:
                return exc.status_code

    try:
        with SessionLocal() as admin_db:
            # Hold the account row so refresh must wait before it can decide
            # whether the account is still active.
            admin_db.scalar(
                select(AuthorizedUser)
                .where(AuthorizedUser.id == user_id)
                .with_for_update()
            )
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(attempt_refresh)
                assert started.wait(timeout=3)
                # Give the worker time to read the old refresh row and block
                # on the locked user row.
                threading.Event().wait(0.2)
                patch_user(
                    email=email,
                    body=UserPatch(status="suspended"),
                    admin=type("Actor", (), {"email": "ci-actor@example.test"})(),
                    db=admin_db,
                )
                result = pending.result(timeout=5)
                assert result == 401

        with SessionLocal() as db:
            user = db.get(AuthorizedUser, user_id)
            tokens = db.scalars(
                select(RefreshToken).where(RefreshToken.user_id == user_id)
            ).all()
            assert user.status == "suspended"
            assert tokens
            assert all(token.revoked for token in tokens)
    finally:
        with SessionLocal() as db:
            user = db.get(AuthorizedUser, user_id)
            if user:
                db.delete(user)
                db.commit()


def test_logout_cannot_be_undone_by_a_concurrent_refresh_rotation():
    user_id = uuid.uuid4()
    raw = new_refresh_token()
    email = f"{user_id.hex}@example.test"
    now = dt.datetime.now(dt.timezone.utc)
    with SessionLocal() as db:
        user = AuthorizedUser(
            id=user_id, email=email, hashed_password="unused",
            role="user", status="active",
        )
        db.add(user)
        db.add(RefreshToken(
            user_id=user_id, token_hash=hash_token(raw), family_id=uuid.uuid4(),
            rotation_counter=0, expires_at=now + dt.timedelta(days=1), revoked=False,
        ))
        db.commit()

    started = threading.Event()

    def attempt_refresh():
        started.set()
        with SessionLocal() as db:
            try:
                return refresh(RefreshIn(refresh_token=raw), db)
            except HTTPException as exc:
                return exc.status_code

    try:
        with SessionLocal() as logout_db:
            locked_user = logout_db.scalar(
                select(AuthorizedUser)
                .where(AuthorizedUser.id == user_id)
                .with_for_update()
            )
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(attempt_refresh)
                assert started.wait(timeout=3)
                threading.Event().wait(0.2)
                logout(RefreshIn(refresh_token=raw), user=locked_user, db=logout_db)
                result = pending.result(timeout=5)
                assert result == 401

        with SessionLocal() as db:
            tokens = db.scalars(
                select(RefreshToken).where(RefreshToken.user_id == user_id)
            ).all()
            assert len(tokens) == 1
            assert all(token.revoked for token in tokens)
    finally:
        with SessionLocal() as db:
            user = db.get(AuthorizedUser, user_id)
            if user:
                db.delete(user)
                db.commit()
