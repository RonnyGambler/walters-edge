"""Password policy tests, including bcrypt's 72-byte UTF-8 limit."""
import tests._shims  # noqa: F401

from app.auth.security import password_ok


def test_password_policy_accepts_valid_ascii_and_unicode_within_72_bytes():
    assert password_ok("WolfEdge123")
    assert password_ok("á" * 35 + "1")  # 71 UTF-8 bytes


def test_password_policy_rejects_more_than_72_utf8_bytes():
    assert not password_ok("A" * 72 + "1")
    assert not password_ok("漢" * 24 + "1")  # 73 UTF-8 bytes


def test_password_policy_rejects_short_or_non_alphanumeric_passwords():
    assert not password_ok("abc123")
    assert not password_ok("abcdefghij")
    assert not password_ok("1234567890")
