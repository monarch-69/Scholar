"""Sign up, sign in, sign out and "who am I"."""
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, StringConstraints
from uuid_utils import uuid7

from security import (
    LOCKOUT_FAILURES,
    LOCKOUT_MINUTES,
    SESSION_COOKIE,
    SESSION_DAYS,
    active_users,
    client_ip,
    cookie_secure,
    lookup_session,
    hash_password,
    limiter,
    needs_rehash,
    new_session_token,
    session_expiry,
    token_hash,
    validate_signup,
    verify_password,
)
from utils import logger

router = APIRouter(prefix="/auth", tags=["auth"])

_BAD_LOGIN = "Wrong username, email or password."


class SignupBody(BaseModel):
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


class LoginBody(BaseModel):
    identifier: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=254)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_DAYS * 86400,
        httponly=True,
        secure=cookie_secure(),
        samesite="lax",
        path="/",
    )


async def _open_session(request: Request, response: Response, user_id: str) -> None:
    token, digest = new_session_token()
    async with request.app.state.meta_db.connection() as conn:
        await conn.execute(
            "INSERT INTO app_sessions (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
            (digest, user_id, session_expiry()),
        )
    _set_cookie(response, token)


@router.post("/signup", status_code=201)
async def signup(body: SignupBody, request: Request, response: Response):
    limiter.check("signup_ip", client_ip(request))
    error = validate_signup(body.username, body.email, body.password)
    if error:
        raise HTTPException(status_code=422, detail=error)
    user_id = str(uuid7())
    active_users.admit(user_id)        # a full Scholar can't take new sign-ins either
    try:
        async with request.app.state.meta_db.connection() as conn:
            await conn.execute(
                "INSERT INTO app_users (user_id, username, email, password_hash) VALUES (%s, %s, %s, %s)",
                (user_id, body.username, body.email.lower(), hash_password(body.password)),
            )
    except UniqueViolation:
        active_users.release(user_id)
        raise HTTPException(status_code=409, detail="That username or email is already registered.")
    await _open_session(request, response, user_id)
    return {"user": {"username": body.username, "email": body.email.lower()}}


@router.post("/login")
async def login(body: LoginBody, request: Request, response: Response):
    limiter.check("login_ip", client_ip(request))
    ident = body.identifier.lower()
    async with request.app.state.meta_db.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT user_id, username, email, password_hash, failed_logins, locked_until
                FROM app_users WHERE lower(username) = %s OR lower(email) = %s
                """,
                (ident, ident),
            )
            row = await cur.fetchone()

    now = datetime.now(timezone.utc)
    if row is not None and row[5] is not None and row[5] > now:
        # Same message as a wrong password, so locks don't reveal accounts.
        verify_password(None, body.password)
        raise HTTPException(status_code=401, detail=_BAD_LOGIN)

    ok = verify_password(row[3] if row else None, body.password)
    if row is None or not ok:
        if row is not None:
            failures = (row[4] or 0) + 1
            locked = now + timedelta(minutes=LOCKOUT_MINUTES) if failures >= LOCKOUT_FAILURES else None
            async with request.app.state.meta_db.connection() as conn:
                await conn.execute(
                    "UPDATE app_users SET failed_logins = %s, locked_until = %s WHERE user_id = %s",
                    (0 if locked else failures, locked, row[0]),
                )
            if locked:
                logger.warning("Account locked after %d failed sign-ins", failures)
        raise HTTPException(status_code=401, detail=_BAD_LOGIN)

    user_id = str(row[0])
    active_users.admit(user_id)
    async with request.app.state.meta_db.connection() as conn:
        await conn.execute(
            "UPDATE app_users SET failed_logins = 0, locked_until = NULL WHERE user_id = %s", (user_id,)
        )
        if needs_rehash(row[3]):
            await conn.execute(
                "UPDATE app_users SET password_hash = %s WHERE user_id = %s",
                (hash_password(body.password), user_id),
            )
    await _open_session(request, response, user_id)
    return {"user": {"username": row[1], "email": row[2]}}


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response):
    token = request.cookies.get(SESSION_COOKIE)
    if token and len(token) <= 128:
        async with request.app.state.meta_db.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "DELETE FROM app_sessions WHERE token_hash = %s RETURNING user_id", (token_hash(token),)
                )
                row = await cur.fetchone()
        if row:
            active_users.release(str(row[0]))
    response.delete_cookie(SESSION_COOKIE, path="/", secure=cookie_secure(), httponly=True, samesite="lax")
    response.status_code = 204
    return response


@router.get("/me")
async def me(request: Request):
    """The signed-in user, or {"user": null}. A 200 either way: being signed
    out is a normal answer here, not an error."""
    user = await lookup_session(request)
    if user is None:
        return {"user": None}
    active_users.admit(user.user_id)
    return {"user": {"username": user.username, "email": user.email}}
