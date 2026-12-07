import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import security
from security import RateLimiter, _client_ip, client_key, validate_signup


def test_rate_limiter_blocks_then_allows(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(security.time, "monotonic", lambda: now[0])
    limiter = RateLimiter({"ask": [(2, 60)]})
    limiter.check("ask", "u1")
    limiter.check("ask", "u1")
    with pytest.raises(HTTPException) as err:
        limiter.check("ask", "u1")
    assert err.value.status_code == 429
    assert int(err.value.headers["Retry-After"]) == 61
    limiter.check("ask", "u2")          # other users have their own window
    now[0] += 61
    limiter.check("ask", "u1")          # the window has passed


def test_rate_limiter_forgets_idle_keys(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(security.time, "monotonic", lambda: now[0])
    limiter = RateLimiter({"login": [(5, 10)]})
    for i in range(RateLimiter._SWEEP_EVERY - 1):
        limiter.check("login", f"ip{i}")
    now[0] = 100.0
    limiter.check("login", "last")      # this check triggers the sweep
    assert set(limiter._hits) == {("login", "last")}


@pytest.mark.parametrize(("username", "email", "password", "ok"), [
    ("ritesh", "r@example.com", "long-enough-1", True),
    ("ri", "r@example.com", "long-enough-1", False),
    ("ritesh", "not-an-email", "long-enough-1", False),
    ("ritesh", "r@example.com", "short", False),
    ("ritesh", "r@example.com", "aaaaaaaaaaaa", False),
    ("password12", "r@example.com", "password12", False),
])
def test_validate_signup(username, email, password, ok):
    assert (validate_signup(username, email, password) is None) is ok


def _request(peer, headers=None):
    return SimpleNamespace(client=SimpleNamespace(host=peer), headers=headers or {})


def test_proxy_header_only_trusted_from_loopback(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "CF-Connecting-IP")
    assert _client_ip(_request("127.0.0.1", {"CF-Connecting-IP": "203.0.113.9"})) == "203.0.113.9"
    assert _client_ip(_request("198.51.100.4", {"CF-Connecting-IP": "203.0.113.9"})) == "198.51.100.4"
    assert _client_ip(_request("127.0.0.1", {"CF-Connecting-IP": "not an ip"})) == "127.0.0.1"


def test_rate_limit_key_hides_the_ip(monkeypatch):
    monkeypatch.delenv("TRUSTED_PROXY_HEADER", raising=False)
    key = client_key(_request("203.0.113.9", {}))
    assert "203" not in key and len(key) == 16
    assert key == client_key(_request("203.0.113.9", {}))       # same visitor, same key
    assert key != client_key(_request("203.0.113.10", {}))


def test_proxy_header_ignored_when_not_configured(monkeypatch):
    monkeypatch.delenv("TRUSTED_PROXY_HEADER", raising=False)
    assert _client_ip(_request("127.0.0.1", {"CF-Connecting-IP": "203.0.113.9"})) == "127.0.0.1"


def test_passwords():
    stored = asyncio.run(security.hash_password("correct horse 1"))
    assert stored.startswith("$argon2id$")
    assert asyncio.run(security.verify_password(stored, "correct horse 1"))
    assert not asyncio.run(security.verify_password(stored, "wrong horse 1"))
    assert not asyncio.run(security.verify_password(None, "anything at all"))


def test_capacity():
    users = security.ActiveUsers(limit=2, window_seconds=60)
    users.admit("a")
    users.admit("b")
    users.admit("a")                    # already in: still fine
    with pytest.raises(HTTPException) as err:
        users.admit("c")
    assert err.value.status_code == 503
    users.release("a")
    users.admit("c")
