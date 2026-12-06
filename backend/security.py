"""Accounts, sessions, capacity and rate limits.

- Passwords: Argon2id (argon2-cffi defaults), never stored or logged in clear.
- Sessions: a random 256-bit token in an HttpOnly, SameSite=Lax cookie. Only
  its SHA-256 is stored, so a database leak doesn't hand out live sessions.
- Capacity: at most MAX_ACTIVE_USERS people may be active at once (active =
  made a request in the last ACTIVE_WINDOW_MIN minutes).
- Rate limits: sliding windows per user (and per IP for login/sign-up).

The capacity tracker and rate limiters live in memory, so run ONE worker
(the app already requires it: the cache and indexing queue are in-process).
"""
from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import HTTPException, Request

SESSION_COOKIE = "scholar_session"
SESSION_DAYS = int(os.getenv("SESSION_DAYS") or 7)
MAX_ACTIVE_USERS = int(os.getenv("MAX_ACTIVE_USERS") or 100)
ACTIVE_WINDOW_MIN = int(os.getenv("ACTIVE_WINDOW_MIN") or 15)
LOCKOUT_FAILURES = 5
LOCKOUT_MINUTES = 15

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,63}$")
PASSWORD_MIN, PASSWORD_MAX = 10, 128

_hasher = PasswordHasher()
# Verified against when the account doesn't exist, so a wrong username takes
# as long as a wrong password and doesn't reveal which accounts exist.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def cookie_secure() -> bool:
    flag = os.getenv("COOKIE_SECURE")
    if flag is not None:
        return flag.lower() in ("1", "true", "yes")
    return os.getenv("SCHOLAR_ENV", "").lower() == "production"


# ── Passwords and tokens ──────────────────────────────────────────────────────

def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash or _DUMMY_HASH, password) and stored_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(stored_hash)
    except InvalidHashError:
        return False


def new_session_token() -> tuple[str, str]:
    """(token for the cookie, hash for the database)."""
    token = secrets.token_urlsafe(32)
    return token, token_hash(token)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def session_expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)


def validate_signup(username: str, email: str, password: str) -> str | None:
    """Return an error message, or None when the details are acceptable."""
    if not USERNAME_RE.match(username):
        return "Usernames are 3 to 32 characters: letters, digits, dot, dash or underscore."
    if not EMAIL_RE.match(email) or len(email) > 254:
        return "Enter a valid email address."
    if not (PASSWORD_MIN <= len(password) <= PASSWORD_MAX):
        return f"Passwords must be {PASSWORD_MIN} to {PASSWORD_MAX} characters."
    if password.lower() in (username.lower(), email.lower()):
        return "Your password can't be your username or email."
    if len(set(password)) < 4:
        return "That password is too easy to guess."
    return None


# ── Client IP ──────────────────────────────────────────────────────────────────

def client_ip(request: Request) -> str:
    """The visitor's IP. Behind Cloudflare Tunnel every request arrives from
    127.0.0.1, so a header set by the proxy is trusted, but only when the
    connection itself comes from this machine (set TRUSTED_PROXY_HEADER,
    e.g. CF-Connecting-IP)."""
    peer = request.client.host if request.client else "unknown"
    header = os.getenv("TRUSTED_PROXY_HEADER")
    if header:
        try:
            local = ipaddress.ip_address(peer).is_loopback
        except ValueError:
            local = False
        forwarded = request.headers.get(header, "").split(",")[0].strip()
        if local and forwarded:
            try:
                return str(ipaddress.ip_address(forwarded))
            except ValueError:
                pass
    return peer


# ── Rate limiting ──────────────────────────────────────────────────────────────

class RateLimiter:
    """Sliding-window limits: `rules` maps a bucket name to (count, seconds)."""

    def __init__(self, rules: dict[str, list[tuple[int, int]]]):
        self.rules = rules
        self._hits: dict[tuple[str, str], deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, bucket: str, key: str) -> None:
        """Record one hit or raise 429 with Retry-After."""
        limits = self.rules.get(bucket, [])
        if not limits:
            return
        now = time.monotonic()
        longest = max(seconds for _, seconds in limits)
        with self._lock:
            hits = self._hits[(bucket, key)]
            while hits and now - hits[0] > longest:
                hits.popleft()
            for count, seconds in limits:
                recent = [t for t in hits if now - t <= seconds]
                if len(recent) >= count:
                    retry = int(seconds - (now - recent[0])) + 1
                    raise HTTPException(
                        status_code=429,
                        detail=f"Too many requests. Please try again in {_human(retry)}.",
                        headers={"Retry-After": str(retry)},
                    )
            hits.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def _human(seconds: int) -> str:
    if seconds < 90:
        return f"{seconds} seconds"
    if seconds < 5400:
        return f"{round(seconds / 60)} minutes"
    return f"{round(seconds / 3600)} hours"


def _rule(env: str, default: str) -> list[tuple[int, int]]:
    """Parse "12/60,300/86400" into [(12, 60), (300, 86400)]."""
    out = []
    for part in (os.getenv(env) or default).split(","):
        count, seconds = part.strip().split("/")
        out.append((int(count), int(seconds)))
    return out


limiter = RateLimiter({
    "ask": _rule("RATE_ASK", "12/60,300/86400"),
    "search": _rule("RATE_SEARCH", "30/60,1000/86400"),
    "index": _rule("RATE_INDEX", "5/3600,20/86400"),
    "login_ip": _rule("RATE_LOGIN_IP", "20/900"),
    "signup_ip": _rule("RATE_SIGNUP_IP", "5/3600"),
})


# ── Capacity: at most MAX_ACTIVE_USERS people at once ──────────────────────────

class ActiveUsers:
    def __init__(self, limit: int, window_seconds: int):
        self.limit = limit
        self.window = window_seconds
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def _prune(self, now: float) -> None:
        stale = [u for u, t in self._seen.items() if now - t > self.window]
        for u in stale:
            del self._seen[u]

    def admit(self, user_id: str) -> None:
        """Mark a user active, or raise 503 when Scholar is full."""
        now = time.monotonic()
        with self._lock:
            self._prune(now)
            if user_id not in self._seen and len(self._seen) >= self.limit:
                raise HTTPException(
                    status_code=503,
                    detail=f"Scholar is full right now ({self.limit} people are using it). Please try again in a few minutes.",
                    headers={"Retry-After": "120"},
                )
            self._seen[user_id] = now

    def release(self, user_id: str) -> None:
        with self._lock:
            self._seen.pop(user_id, None)

    def count(self) -> int:
        with self._lock:
            self._prune(time.monotonic())
            return len(self._seen)


active_users = ActiveUsers(MAX_ACTIVE_USERS, ACTIVE_WINDOW_MIN * 60)


# ── The signed-in user, as a FastAPI dependency ────────────────────────────────

@dataclass
class User:
    user_id: str
    username: str
    email: str


async def lookup_session(request: Request) -> User | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or len(token) > 128:
        return None
    async with request.app.state.meta_db.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT u.user_id, u.username, u.email, s.last_seen
                FROM app_sessions s JOIN app_users u ON u.user_id = s.user_id
                WHERE s.token_hash = %s AND s.expires_at > now()
                """,
                (token_hash(token),),
            )
            row = await cur.fetchone()
            if row is None:
                return None
            # Touch last_seen at most every 5 minutes, not on every request.
            if row[3] is None or row[3] < datetime.now(timezone.utc) - timedelta(minutes=5):
                await cur.execute(
                    "UPDATE app_sessions SET last_seen = now() WHERE token_hash = %s",
                    (token_hash(token),),
                )
    return User(str(row[0]), row[1], row[2])


def is_admin(user: User) -> bool:
    """Usernames in ADMIN_USERS (comma-separated) may remove any paper,
    including ones uploaded before accounts existed."""
    admins = {u.strip().lower() for u in (os.getenv("ADMIN_USERS") or "").split(",") if u.strip()}
    return user.username.lower() in admins


async def current_user(request: Request) -> User:
    """Require a signed-in user who fits within the capacity limit."""
    user = await lookup_session(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    active_users.admit(user.user_id)
    request.state.user = user
    return user
