"""Account emails (confirm your address, reset your password) over SMTP.

Works with any provider: Gmail (with an app password), Brevo, Resend,
Mailgun, Amazon SES... Settings, all in .env:

    SMTP_HOST, SMTP_PORT (587 = STARTTLS, 465 = TLS), SMTP_USER,
    SMTP_PASSWORD, MAIL_FROM, PUBLIC_URL (the site's address, for links)

Without SMTP_HOST, MAIL_FROM and PUBLIC_URL, email is off: accounts don't
need confirming and password reset is unavailable.
"""
from __future__ import annotations

import asyncio
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

import env  # noqa: F401  (loads .env before the settings below are read)

logger = logging.getLogger(__name__)


def enabled() -> bool:
    return all(os.getenv(k) for k in ("SMTP_HOST", "MAIL_FROM", "PUBLIC_URL"))


def link(path: str, token: str) -> str:
    # From settings, never from the request's Host header: a forged Host
    # would otherwise send reset links to someone else's site.
    return f"{os.getenv('PUBLIC_URL', '').rstrip('/')}{path}?token={token}"


def _send_sync(to: str, subject: str, text: str) -> None:
    msg = EmailMessage()
    msg["From"] = os.environ["MAIL_FROM"]
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    host, port = os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT") or 587)
    user, password = os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD")
    tls = ssl.create_default_context()
    if port == 465:
        server = smtplib.SMTP_SSL(host, port, context=tls, timeout=20)
    else:
        server = smtplib.SMTP(host, port, timeout=20)
        server.starttls(context=tls)        # never send the password in clear
    with server:
        if user:
            server.login(user, password or "")
        server.send_message(msg)


async def send(to: str, subject: str, text: str, user_label: str) -> None:
    """Send one email. Failures are logged, not raised: this runs after the
    response, and the person can ask for a new link."""
    try:
        await asyncio.to_thread(_send_sync, to, subject, text)
        logger.info("Sent %r to %s", subject, user_label)
    except Exception:
        logger.exception("Could not send %r to %s", subject, user_label)
