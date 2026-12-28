"""Contraseñas con bcrypt (passlib). Fija bcrypt==4.0.1 en requirements (passlib 1.7 falla con bcrypt >= 4.1)."""
from passlib.context import CryptContext

_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")
# hash ficticio válido: se compara siempre aunque el email no exista (evita revelar qué emails existen por tiempo de respuesta)
_DUMMY = _ctx.hash("dummy-password-wolfedge")


def hash_password(pw: str) -> str:
    if len(pw.encode("utf-8")) > 72:
        raise ValueError("bcrypt admite como máximo 72 bytes UTF-8")
    return _ctx.hash(pw)


def verify_password(pw: str, hashed: str | None) -> bool:
    try:
        if len(pw.encode("utf-8")) > 72:
            return False
        return _ctx.verify(pw, hashed or _DUMMY) and hashed is not None
    except Exception:  # noqa: BLE001
        return False


def password_ok(pw: str) -> bool:
    """Política mínima: 10+ caracteres, letras y números; nunca superar el límite bcrypt de 72 bytes UTF-8."""
    try:
        byte_length = len(pw.encode("utf-8"))
    except UnicodeEncodeError:
        return False
    return 10 <= len(pw) <= 72 and byte_length <= 72 and any(c.isalpha() for c in pw) and any(c.isdigit() for c in pw)
