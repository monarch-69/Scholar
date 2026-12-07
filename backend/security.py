"""Accounts, sessions, capacity and rate limits.

- Passwords are hashed with Argon2id and never stored or logged in clear.
- A session is a random 256-bit token in an HttpOnly, SameSite=Lax cookie.
  The database only keeps its SHA-256, so a leaked table can't be used to
  sign in. Sessions slide: each day someone uses Scholar, the expiry moves
  forward again, so regular users stay signed in.
- At most MAX_ACTIVE_USERS people can be active at once ("active" means they
  made a request in the last ACTIVE_WINDOW_MIN minutes).
- Rate limits are sliding windows, per user, and per IP for sign-in/sign-up.

The capacity counter and the rate limiters live in this process's memory, so
the server has to run as a single worker.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import logging
import os
import re
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import HTTPException, Request, Response

import env  # noqa: F401  (loads .env before the settings below are read)
import mailer

SESSION_COOKIE = "scholar_session"
SESSION_DAYS = int(os.getenv("SESSION_DAYS") or 30)
MAX_ACTIVE_USERS = int(os.getenv("MAX_ACTIVE_USERS") or 100)
ACTIVE_WINDOW_MIN = int(os.getenv("ACTIVE_WINDOW_MIN") or 15)
LOCKOUT_FAILURES = 5
LOCKOUT_MINUTES = 15
# How often a session's expiry is pushed forward (and its cookie re-sent).
_RENEW_EVERY = timedelta(days=1)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,63}$")
PASSWORD_MIN, PASSWORD_MAX = 10, 128

logger = logging.getLogger("scholar.security")
_hasher = PasswordHasher()
# A wrong username is checked against this hash, so it takes as long as a
# wrong password and timing doesn't reveal which accounts exist.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def cookie_secure() -> bool:
    flag = os.getenv("COOKIE_SECURE")
    if flag is not None:
        return flag.lower() in ("1", "true", "yes")
    return os.getenv("SCHOLAR_ENV", "").lower() == "production"


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_DAYS * 86400,
        httponly=True,
        secure=cookie_secure(),
        samesite="lax",
        path="/",
    )


# Passwords and tokens

def _verify_sync(stored_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash or _DUMMY_HASH, password) and stored_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


# Argon2 is deliberately slow (tens of milliseconds of CPU). Running it in a
# thread keeps one sign-in from stalling every other request.
async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hasher.hash, password)


async def verify_password(stored_hash: str | None, password: str) -> bool:
    return await asyncio.to_thread(_verify_sync, stored_hash, password)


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
    return datetime.now(UTC) + timedelta(days=SESSION_DAYS)


def validate_signup(username: str, email: str, password: str) -> str | None:
    """An error message, or None when the details are fine."""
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


# Client key: who to rate-limit, without keeping anyone's IP

# Lives only in memory, so after a restart old keys can't be linked to IPs.
_KEY_SECRET = secrets.token_bytes(32)


def client_key(request: Request) -> str:
    """A short keyed hash of the visitor's IP, for per-visitor rate limits.
    The IP itself is never stored or logged.

    Behind Cloudflare Tunnel every request reaches us from 127.0.0.1, so the
    real address comes from a header the proxy sets (TRUSTED_PROXY_HEADER,
    e.g. CF-Connecting-IP). The header is only believed when the connection
    itself is local; from anywhere else it could be forged.
    """
    return hmac.new(_KEY_SECRET, _client_ip(request).encode(), hashlib.sha256).hexdigest()[:16]


def _client_ip(request: Request) -> str:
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


# Rate limiting

class RateLimiter:
    """Sliding-window limits. `rules` maps a bucket name to [(count, seconds)]."""

    _SWEEP_EVERY = 1000         # checks between clean-ups of idle keys

    def __init__(self, rules: dict[str, list[tuple[int, int]]]):
        self.rules = rules
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()
        self._checks = 0

    def check(self, bucket: str, key: str) -> None:
        """Count one request, or raise 429 with Retry-After."""
        limits = self.rules.get(bucket)
        if not limits:
            return
        now = time.monotonic()
        longest = max(seconds for _, seconds in limits)
        with self._lock:
            self._checks += 1
            if self._checks % self._SWEEP_EVERY == 0:
                self._sweep(now)
            hits = self._hits.setdefault((bucket, key), deque())
            while hits and now - hits[0] > longest:
                hits.popleft()
            for count, seconds in limits:
                # hits is in time order, so walk back from the newest entry.
                recent = 0
                oldest = now
                for t in reversed(hits):
                    if now - t > seconds:
                        break
                    recent += 1
                    oldest = t
                if recent >= count:
                    retry = int(seconds - (now - oldest)) + 1
                    logger.warning("Rate limit %s (%d per %ds) hit by %s", bucket, count, seconds, key)
                    raise HTTPException(
                        status_code=429,
                        detail=f"Too many requests. Please try again in {_human(retry)}.",
                        headers={"Retry-After": str(retry)},
                    )
            hits.append(now)

    def _sweep(self, now: float) -> None:
        # Without this, every IP that ever signed in would keep a key forever.
        for (bucket, key), hits in list(self._hits.items()):
            longest = max((s for _, s in self.rules.get(bucket, [(0, 0)])), default=0)
            if not hits or now - hits[-1] > longest:
                del self._hits[(bucket, key)]


def _human(seconds: int) -> str:
    if seconds < 90:
        return f"{seconds} seconds"
    if seconds < 5400:
        return f"{round(seconds / 60)} minutes"
    return f"{round(seconds / 3600)} hours"


def _rule(setting: str, default: str) -> list[tuple[int, int]]:
    """Parse "12/60,300/86400" into [(12, 60), (300, 86400)]."""
    out = []
    for part in (os.getenv(setting) or default).split(","):
        count, seconds = part.strip().split("/")
        out.append((int(count), int(seconds)))
    return out


limiter = RateLimiter({
    "ask": _rule("RATE_ASK", "12/60,300/86400"),
    # Everyone together: caps what a crowd of new accounts can spend on the AI model.
    "ask_all": _rule("RATE_ASK_ALL", "3000/86400"),
    "search": _rule("RATE_SEARCH", "30/60,1000/86400"),
    "index": _rule("RATE_INDEX", "5/3600,20/86400"),
    "login_ip": _rule("RATE_LOGIN_IP", "20/900"),
    "signup_ip": _rule("RATE_SIGNUP_IP", "5/3600"),
    "forgot_ip": _rule("RATE_FORGOT_IP", "5/3600"),
    # Per address and per account, with a daily cap, so nobody can use
    # Scholar to flood someone's inbox.
    "forgot_email": _rule("RATE_FORGOT_EMAIL", "3/3600,6/86400"),
    "mail_user": _rule("RATE_MAIL_USER", "3/3600,6/86400"),
    # All email together: stays under Gmail's ~500 a day.
    "mail_all": _rule("RATE_MAIL_ALL", "400/86400"),
    "token_ip": _rule("RATE_TOKEN_IP", "30/3600"),
    "visit_ip": _rule("RATE_VISIT_IP", "60/60"),
    "library_ip": _rule("RATE_LIBRARY_IP", "60/60"),
})


# Capacity: at most MAX_ACTIVE_USERS people at once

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
                logger.warning("Scholar is full (%d active): turned away user %s", len(self._seen), user_id)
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


# The signed-in user

@dataclass
class User:
    user_id: str
    username: str
    email: str
    joined: datetime | None = None
    verified: bool = True


async def lookup_session(request: Request) -> User | None:
    """The user behind the session cookie, or None.

    At most once a day per session, last_seen is updated and the expiry is
    pushed SESSION_DAYS ahead. The middleware in app.py then sends the cookie
    again, so the browser keeps it as long as the database does.
    """
    token = request.cookies.get(SESSION_COOKIE)
    if not token or len(token) > 128:
        return None
    digest = token_hash(token)
    async with request.app.state.meta_db.connection() as conn, conn.cursor() as cur:
        await cur.execute(
            """
            SELECT u.user_id, u.username, u.email, s.last_seen, u.created_at, u.email_verified_at IS NOT NULL
            FROM app_sessions s JOIN app_users u ON u.user_id = s.user_id
            WHERE s.token_hash = %s AND s.expires_at > now()
            """,
            (digest,),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        if row[3] is None or row[3] < datetime.now(UTC) - _RENEW_EVERY:
            await cur.execute(
                "UPDATE app_sessions SET last_seen = now(), expires_at = %s WHERE token_hash = %s",
                (session_expiry(), digest),
            )
            request.state.renew_session = token
    user = User(str(row[0]), row[1], row[2], row[4], row[5])
    request.state.user = user          # for the request log
    return user


def is_admin_name(username: str) -> bool:
    """Usernames listed in ADMIN_USERS (comma-separated) can see the metrics
    and remove any paper, including ones uploaded before accounts existed."""
    admins = {u.strip().lower() for u in (os.getenv("ADMIN_USERS") or "").split(",") if u.strip()}
    return username.lower() in admins


def is_admin(user: User) -> bool:
    return is_admin_name(user.username)


async def current_user(request: Request) -> User:
    """Dependency: a signed-in user who fits within the capacity limit."""
    user = await lookup_session(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    if not user.verified and mailer.enabled():
        raise HTTPException(status_code=403, detail="Confirm your email address first. We sent you a link.")
    active_users.admit(user.user_id)
    return user


async def admin_user(request: Request) -> User:
    user = await current_user(request)
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Only admins can see this.")
    return user
