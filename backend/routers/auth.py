"""Sign up, sign in, sign out, and "who am I"."""
import logging
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, StringConstraints
from uuid_utils import uuid7

import mailer
from security import (
    LOCKOUT_FAILURES,
    LOCKOUT_MINUTES,
    SESSION_COOKIE,
    active_users,
    client_key,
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


class EmailBody(BaseModel):
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)]


class TokenBody(BaseModel):
    token: Annotated[str, StringConstraints(min_length=10, max_length=128)]


class ResetBody(TokenBody):
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


class LoginBody(BaseModel):
    identifier: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=254)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


def _user_json(username: str, email: str, joined: datetime, verified: bool = True) -> dict:
    return {"user": {"username": username, "email": email, "joined": joined.isoformat(),
                     "is_admin": is_admin_name(username), "email_verified": verified or not mailer.enabled()}}


async def _new_link(conn, user_id: str, kind: str, minutes: int) -> str:
    """A one-time token for an emailed link. Only the newest one of each kind
    works; the database keeps just its hash."""
    token, digest = new_session_token()
    await conn.execute("DELETE FROM auth_tokens WHERE user_id = %s AND kind = %s", (user_id, kind))
    await conn.execute(
        "INSERT INTO auth_tokens (token_hash, user_id, kind, expires_at) "
        "VALUES (%s, %s, %s, now() + make_interval(mins => %s))",
        (digest, user_id, kind, minutes),
    )
    return token


def _mail_allowed() -> bool:
    """Under today's cap for all email? Over it, sending is skipped (and logged)."""
    try:
        limiter.check("mail_all", "all")
        return True
    except HTTPException:
        logger.warning("Daily email cap reached: an email was not sent")
        return False


def _confirm_email(tasks: BackgroundTasks, to: str, username: str, token: str) -> None:
    tasks.add_task(
        mailer.send, to, "Confirm your email for Scholar",
        f"Hi {username},\n\nConfirm your email address to start using Scholar:\n\n"
        f"{mailer.link('/verify', token)}\n\nThe link works for 24 hours. "
        "If you didn't sign up, ignore this email.\n",
        username,
    )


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
async def signup(body: SignupBody, request: Request, response: Response, tasks: BackgroundTasks) -> dict:
    limiter.check("signup_ip", client_key(request))
    error = validate_signup(body.username, body.email, body.password)
    if error:
        raise HTTPException(status_code=422, detail=error)
    # An admin name is only listed after its account exists, so a free one
    # here means someone else is trying to take it.
    if is_admin_name(body.username):
        logger.warning("Sign-up refused: %r is an admin name", body.username)
        raise HTTPException(status_code=409, detail="That username or email is already registered.")
    user_id = str(uuid7())
    email = body.email.lower()
    active_users.admit(user_id)        # a full Scholar can't take new sign-ups either
    confirm = mailer.enabled()         # without email there is nothing to confirm with
    try:
        async with request.app.state.meta_db.connection() as conn:
            await conn.execute(
                "INSERT INTO app_users (user_id, username, email, password_hash, email_verified_at) "
                "VALUES (%s, %s, %s, %s, CASE WHEN %s THEN NULL ELSE now() END)",
                (user_id, body.username, email, await hash_password(body.password), confirm),
            )
            if confirm and _mail_allowed():      # over the cap, "Send the link again" works later
                _confirm_email(tasks, email, body.username, await _new_link(conn, user_id, "verify", 24 * 60))
    except UniqueViolation:
        active_users.release(user_id)
        logger.info("Sign-up refused: username or email taken")
        raise HTTPException(status_code=409, detail="That username or email is already registered.") from None
    if confirm:
        active_users.release(user_id)   # no seat until the email is confirmed: fake sign-ups can't fill Scholar
    await _open_session(request, response, user_id)
    request.app.state.metrics.record("signup", user_id=user_id)
    logger.info("Signed up: %s", body.username)
    return _user_json(body.username, email, datetime.now(UTC), not confirm)


@router.post("/login")
async def login(body: LoginBody, request: Request, response: Response) -> dict:
    limiter.check("login_ip", client_key(request))
    ident = body.identifier.lower()
    metrics = request.app.state.metrics
    async with request.app.state.meta_db.connection() as conn, conn.cursor() as cur:
        await cur.execute(
            """
            SELECT user_id, username, email, password_hash, locked_until > now(), created_at,
                   email_verified_at IS NOT NULL
            FROM app_users WHERE lower(username) = %s OR lower(email) = %s
            """,
            (ident, ident),
        )
        row = await cur.fetchone()

    if row is not None and row[4]:
        # Same answer and timing as a wrong password, so a lock doesn't
        # reveal that the account exists.
        await verify_password(None, body.password)
        logger.warning("Sign-in to locked account %s", row[1])
        metrics.record("login_failed")
        raise HTTPException(status_code=401, detail=_BAD_LOGIN)

    if row is None or not await verify_password(row[3], body.password):
        if row is None:
            # Not the typed text: people sometimes type a password there.
            logger.warning("Failed sign-in: no such account")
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
                logger.warning("Account %s locked for %d min after %d wrong passwords",
                               row[1], LOCKOUT_MINUTES, LOCKOUT_FAILURES)
            else:
                logger.warning("Failed sign-in: wrong password for %s", row[1])
        metrics.record("login_failed")
        raise HTTPException(status_code=401, detail=_BAD_LOGIN)

    user_id = str(row[0])
    if row[6] or not mailer.enabled():     # unconfirmed accounts don't take a seat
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
    logger.info("Signed in: %s", row[1])
    return _user_json(row[1], row[2], row[5], row[6])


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
    if user.verified or not mailer.enabled():
        active_users.admit(user.user_id)
    return _user_json(user.username, user.email, user.joined, user.verified)


# Email: confirm the address, reset a forgotten password

@router.post("/verify")
async def verify_email(body: TokenBody, request: Request) -> dict:
    limiter.check("token_ip", client_key(request))
    async with request.app.state.meta_db.connection() as conn:
        cur = await conn.execute(
            "DELETE FROM auth_tokens WHERE token_hash = %s AND kind = 'verify' RETURNING user_id, expires_at > now()",
            (token_hash(body.token),),
        )
        row = await cur.fetchone()
        if row is None or not row[1]:
            raise HTTPException(status_code=400, detail="This link has expired or was already used. Sign in to get a new one.")
        await conn.execute("UPDATE app_users SET email_verified_at = now() WHERE user_id = %s", (row[0],))
    logger.info("Email confirmed for user %s", row[0])
    return {"ok": True}


@router.post("/resend", status_code=204)
async def resend_confirmation(request: Request, tasks: BackgroundTasks) -> Response:
    user = await lookup_session(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    if not user.verified and mailer.enabled():
        limiter.check("mail_user", user.user_id)
        if not _mail_allowed():
            raise HTTPException(status_code=429, detail="Scholar has sent its emails for today. Please try again tomorrow.")
        async with request.app.state.meta_db.connection() as conn:
            _confirm_email(tasks, user.email, user.username, await _new_link(conn, user.user_id, "verify", 24 * 60))
    return Response(status_code=204)


_RESET_SENT = {"ok": True, "detail": "If that email has an account, a reset link is on its way."}


@router.post("/forgot")
async def forgot_password(body: EmailBody, request: Request, tasks: BackgroundTasks) -> dict:
    """Always the same answer, so it can't be used to find out who has an account."""
    if not mailer.enabled():
        raise HTTPException(status_code=503, detail="Password reset isn't available on this server yet.")
    email = body.email.lower()
    limiter.check("forgot_ip", client_key(request))
    limiter.check("forgot_email", token_hash(email)[:16])     # hashed: rate-limit lines are logged
    async with request.app.state.meta_db.connection() as conn, conn.cursor() as cur:
        await cur.execute("SELECT user_id, username FROM app_users WHERE lower(email) = %s", (email,))
        row = await cur.fetchone()
        if row is None:
            logger.info("Password reset asked for an unknown email")
            return _RESET_SENT
        if not _mail_allowed():
            return _RESET_SENT          # same answer, so the cap can't reveal who has an account
        token = await _new_link(conn, str(row[0]), "reset", 30)
    tasks.add_task(
        mailer.send, email, "Reset your Scholar password",
        f"Hi {row[1]},\n\nSomeone asked to reset your Scholar password. If it was you, choose a new one here:\n\n"
        f"{mailer.link('/reset', token)}\n\nThe link works for 30 minutes and only once. "
        "If it wasn't you, ignore this email; your password stays the same.\n",
        row[1],
    )
    return _RESET_SENT


@router.post("/reset", status_code=204)
async def reset_password(body: ResetBody, request: Request) -> Response:
    limiter.check("token_ip", client_key(request))
    digest = token_hash(body.token)
    gone = HTTPException(status_code=400, detail="This link has expired or was already used. Ask for a new one.")
    async with request.app.state.meta_db.connection() as conn, conn.cursor() as cur:
        await cur.execute(
            "SELECT u.user_id, u.username, u.email FROM auth_tokens t JOIN app_users u USING (user_id) "
            "WHERE t.token_hash = %s AND t.kind = 'reset' AND t.expires_at > now()",
            (digest,),
        )
        row = await cur.fetchone()
        if row is None:
            raise gone
        # Checked before the link is used up, so a weak password doesn't cost the link.
        error = validate_signup(row[1], row[2], body.password)
        if error:
            raise HTTPException(status_code=422, detail=error)
        await cur.execute("DELETE FROM auth_tokens WHERE token_hash = %s RETURNING 1", (digest,))
        if await cur.fetchone() is None:
            raise gone                 # used by a parallel request a moment ago
        await cur.execute(
            "UPDATE app_users SET password_hash = %s, failed_logins = 0, locked_until = NULL, "
            "email_verified_at = COALESCE(email_verified_at, now()) WHERE user_id = %s",
            (await hash_password(body.password), row[0]),
        )
        # Sign out everywhere: whoever knew the old password is out too.
        await cur.execute("DELETE FROM app_sessions WHERE user_id = %s", (row[0],))
    active_users.release(str(row[0]))
    logger.info("Password reset for %s; all their sessions ended", row[1])
    return Response(status_code=204)
