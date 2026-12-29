"""Crea el admin inicial con ADMIN_EMAIL / ADMIN_PASSWORD del .env. Ejecutar una vez:  python -m app.auth.seed_admin"""
import sys

from sqlalchemy import select

from ..config import settings
from ..db import init_db, session_scope
from .models import AuditLog, AuthorizedUser
from .security import hash_password, password_ok


def ensure_admin() -> str:
    """Crea el admin inicial si ADMIN_EMAIL/ADMIN_PASSWORD están definidos y NO existe ningún admin. Idempotente.
    En Render gratuito no hay shell, así que el arranque llama a esto. Después de ver 'creado', borra ADMIN_PASSWORD del entorno."""
    email, pw = settings.admin_email.strip().lower(), settings.admin_password
    if not email or not pw:
        return "sin ADMIN_EMAIL/ADMIN_PASSWORD: no se crea admin"
    if not password_ok(pw):
        return "ADMIN_PASSWORD no cumple la política (10+ caracteres, máximo 72 bytes UTF-8, letras y números)"
    with session_scope() as db:
        if db.scalar(select(AuthorizedUser).where(AuthorizedUser.role == "admin")):
            return "ya existe un admin"
        db.add(AuthorizedUser(email=email, hashed_password=hash_password(pw), role="admin", notes="admin inicial"))
        db.add(AuditLog(admin_email="seed_admin", action="add", target_email=email, extra={"role": "admin"}))
    return f"admin {email} creado"


def main() -> int:
    email, pw = settings.admin_email.strip().lower(), settings.admin_password
    if not email or not pw:
        print("Define ADMIN_EMAIL y ADMIN_PASSWORD en .env"); return 1
    if not password_ok(pw):
        print("ADMIN_PASSWORD debe tener 10+ caracteres, máximo 72 bytes UTF-8, letras y números"); return 1
    init_db()
    with session_scope() as db:
        if db.scalar(select(AuthorizedUser).where(AuthorizedUser.email == email)):
            print(f"El admin {email} ya existe: no se hace nada."); return 0
        db.add(AuthorizedUser(email=email, hashed_password=hash_password(pw), role="admin", notes="admin inicial"))
        db.add(AuditLog(admin_email="seed_admin", action="add", target_email=email, extra={"role": "admin"}))
    print(f"Admin {email} creado. Ahora borra ADMIN_PASSWORD del .env.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
