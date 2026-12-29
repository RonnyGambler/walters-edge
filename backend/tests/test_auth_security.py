"""Password policy tests, including bcrypt's 72-byte UTF-8 limit."""
import tests._shims  # noqa: F401
from types import SimpleNamespace

from app.auth.security import client_ip, hash_password, password_ok, verify_password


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


def test_bcrypt_hash_and_verify_reject_inputs_over_72_utf8_bytes():
    valid = "A" * 71 + "1"
    hashed = hash_password(valid)
    assert verify_password(valid, hashed)
    assert not verify_password(valid + "x", hashed)
    try:
        hash_password(valid + "x")
    except ValueError:
        pass
    else:
        raise AssertionError("hash_password must reject more than 72 UTF-8 bytes")


def test_client_ip_uses_cloudflare_header_only_from_configured_trusted_proxy(monkeypatch):
    monkeypatch.setattr("app.auth.security.settings.trusted_proxy_ips", "10.0.0.0/8")
    request = SimpleNamespace(
        headers={"cf-connecting-ip": "203.0.113.9", "cf-ray": "abc123", "x-forwarded-for": "198.51.100.77"},
        client=SimpleNamespace(host="10.0.0.2"),
    )
    assert client_ip(request) == "203.0.113.9"


def test_client_ip_ignores_spoofed_cloudflare_headers_from_untrusted_peer(monkeypatch):
    monkeypatch.setattr("app.auth.security.settings.trusted_proxy_ips", "192.0.2.0/24")
    request = SimpleNamespace(
        headers={"cf-connecting-ip": "203.0.113.9", "cf-ray": "forged", "x-forwarded-for": "198.51.100.77"},
        client=SimpleNamespace(host="10.0.0.2"),
    )
    assert client_ip(request) == "10.0.0.2"


def test_client_ip_ignores_untrusted_forwarded_for():
    request = SimpleNamespace(
        headers={"x-forwarded-for": "198.51.100.77"},
        client=SimpleNamespace(host="10.0.0.2"),
    )
    assert client_ip(request) == "10.0.0.2"


def test_client_ip_rejects_invalid_cloudflare_value_from_trusted_proxy(monkeypatch):
    monkeypatch.setattr("app.auth.security.settings.trusted_proxy_ips", "10.0.0.0/8")
    request = SimpleNamespace(
        headers={"cf-connecting-ip": "not-an-ip", "cf-ray": "abc123"},
        client=SimpleNamespace(host="10.0.0.2"),
    )
    assert client_ip(request) == "10.0.0.2"
