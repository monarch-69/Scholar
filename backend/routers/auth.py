"""Sign up, sign in, sign out, and "who am I"."""
import logging
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, StringConstraints
from uuid_utils import uuid7

from security import (
    LOCKOUT_FAILURES,
    LOCKOUT_MINUTES,
    SESSION_COOKIE,
    active_users,
    client_ip,
    cookie_secure,
    hash_password,
    is_admin_name,
    limiter,
    lookup_session,
    needs_rehash,
    new_session_token,
    session_expiry,
    set_session_cookie,
    token_hash,
    validate_signup,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])
logger = logging.getLogger("scholar.auth")

_BAD_LOGIN = "Wrong username, email or password."


class SignupBody(BaseModel):
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


class LoginBody(BaseModel):
    identifier: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=254)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


def _user_json(username: str, email: str, joined: datetime) -> dict:
    return {"user": {"username": username, "email": email, "joined": joined.isoformat(),
                     "is_admin": is_admin_name(username)}}


async def _open_session(request: Request, response: Response, user_id: str) -> None:
    """Start a new session, and end the one this browser had before (if any),
    so an old token can't outlive a fresh sign-in."""
    token, digest = new_session_token()
    old = request.cookies.get(SESSION_COOKIE)
    async with request.app.state.meta_db.connection() as conn:
        if old and len(old) <= 128:
            await conn.execute("DELETE FROM app_sessions WHERE token_hash = %s", (token_hash(old),))
        await conn.execute(
            "INSERT INTO app_sessions (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
            (digest, user_id, session_expiry()),
        )
    set_session_cookie(response, token)


@router.post("/signup", status_code=201)
async def signup(body: SignupBody, request: Request, response: Response) -> dict:
    limiter.check("signup_ip", client_ip(request))
    error = validate_signup(body.username, body.email, body.password)
    if error:
        raise HTTPException(status_code=422, detail=error)
    # An admin name is only listed after its account exists, so a free one
    # here means someone else is trying to take it.
    if is_admin_name(body.username):
        logger.warning("Sign-up refused: %r is an admin name (ip %s)", body.username, client_ip(request))
        raise HTTPException(status_code=409, detail="That username or email is already registered.")
    user_id = str(uuid7())
    email = body.email.lower()
    active_users.admit(user_id)        # a full Scholar can't take new sign-ups either
    try:
        async with request.app.state.meta_db.connection() as conn:
            await conn.execute(
                "INSERT INTO app_users (user_id, username, email, password_hash) VALUES (%s, %s, %s, %s)",
                (user_id, body.username, email, await hash_password(body.password)),
            )
    except UniqueViolation:
        active_users.release(user_id)
        logger.info("Sign-up refused: username or email taken (ip %s)", client_ip(request))
        raise HTTPException(status_code=409, detail="That username or email is already registered.") from None
    await _open_session(request, response, user_id)
    request.app.state.metrics.record("signup", user_id=user_id)
    logger.info("Signed up: %s (ip %s)", body.username, client_ip(request))
    return _user_json(body.username, email, datetime.now(UTC))


@router.post("/login")
async def login(body: LoginBody, request: Request, response: Response) -> dict:
    limiter.check("login_ip", client_ip(request))
    ident = body.identifier.lower()
    metrics = request.app.state.metrics
    async with request.app.state.meta_db.connection() as conn, conn.cursor() as cur:
        await cur.execute(
            """
            SELECT user_id, username, email, password_hash, locked_until > now(), created_at
            FROM app_users WHERE lower(username) = %s OR lower(email) = %s
            """,
            (ident, ident),
        )
        row = await cur.fetchone()

    ip = client_ip(request)
    if row is not None and row[4]:
        # Same answer and timing as a wrong password, so a lock doesn't
        # reveal that the account exists.
        await verify_password(None, body.password)
        logger.warning("Sign-in to locked account %s (ip %s)", row[1], ip)
        metrics.record("login_failed")
        raise HTTPException(status_code=401, detail=_BAD_LOGIN)

    if row is None or not await verify_password(row[3], body.password):
        if row is None:
            # Not the typed text: people sometimes type a password there.
            logger.warning("Failed sign-in: no such account (ip %s)", ip)
        else:
            # One atomic UPDATE, so parallel guesses can't slip past the lock.
            async with request.app.state.meta_db.connection() as conn:
                cur = await conn.execute(
                    """
                    UPDATE app_users SET
                        locked_until = CASE WHEN failed_logins + 1 >= %s
                                            THEN now() + make_interval(mins => %s) ELSE locked_until END,
                        failed_logins = CASE WHEN failed_logins + 1 >= %s THEN 0 ELSE failed_logins + 1 END
                    WHERE user_id = %s
                    RETURNING locked_until > now()
                    """,
                    (LOCKOUT_FAILURES, LOCKOUT_MINUTES, LOCKOUT_FAILURES, row[0]),
                )
                locked = (await cur.fetchone() or (False,))[0]
            if locked:
                logger.warning("Account %s locked for %d min after %d wrong passwords (last from ip %s)",
                               row[1], LOCKOUT_MINUTES, LOCKOUT_FAILURES, ip)
            else:
                logger.warning("Failed sign-in: wrong password for %s (ip %s)", row[1], ip)
        metrics.record("login_failed")
        raise HTTPException(status_code=401, detail=_BAD_LOGIN)

    user_id = str(row[0])
    active_users.admit(user_id)
    new_hash = await hash_password(body.password) if needs_rehash(row[3]) else None
    async with request.app.state.meta_db.connection() as conn:
        await conn.execute(
            "UPDATE app_users SET failed_logins = 0, locked_until = NULL, "
            "password_hash = COALESCE(%s, password_hash) WHERE user_id = %s",
            (new_hash, user_id),
        )
    await _open_session(request, response, user_id)
    metrics.record("login", user_id=user_id)
    logger.info("Signed in: %s (ip %s)", row[1], ip)
    return _user_json(row[1], row[2], row[5])


@router.post("/logout", status_code=204)
async def logout(request: Request) -> Response:
    token = request.cookies.get(SESSION_COOKIE)
    if token and len(token) <= 128:
        async with request.app.state.meta_db.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                "DELETE FROM app_sessions WHERE token_hash = %s RETURNING user_id", (token_hash(token),)
            )
            row = await cur.fetchone()
        if row:
            active_users.release(str(row[0]))
            logger.info("Signed out: user %s", row[0])
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, path="/", secure=cookie_secure(), httponly=True, samesite="lax")
    return response


@router.get("/me")
async def me(request: Request) -> dict:
    """The signed-in user, or {"user": null}. Always a 200: being signed out
    is a normal answer here, not an error."""
    user = await lookup_session(request)
    if user is None:
        return {"user": None}
    active_users.admit(user.user_id)
    return _user_json(user.username, user.email, user.joined)
