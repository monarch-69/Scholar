"""Usage metrics that don't track people.

What is stored, in app_events:
- page views, with the page ("home", "ask", "signin") and the referring
  site's host
- product events: sign-ups, sign-ins, questions (with answer time and
  model), searches, uploads, and indexing results

No IPs, cookies or visitor ids: page views are counted, visitors are not
told apart.

Browsers that send "Do Not Track" or "Global Privacy Control" are not
counted at all. Events are written in batches every few seconds, and rows
older than METRICS_RETENTION_DAYS (default 180) are deleted.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from fastapi import Request
from psycopg_pool import AsyncConnectionPool

import env  # noqa: F401  (loads .env before the settings below are read)

logger = logging.getLogger(__name__)

RETENTION_DAYS = int(os.getenv("METRICS_RETENTION_DAYS") or 180)
_FLUSH_SECONDS = 5.0
_MAX_QUEUE = 10_000             # if the database is down, don't grow forever
_BOT_UA = re.compile(r"bot|crawl|spider|slurp|headless|preview|curl|wget|python|httpx|go-http|java/", re.I)



@dataclass(slots=True)
class Event:
    kind: str
    at: datetime
    user_id: str | None = None
    path: str | None = None
    value: float | None = None
    detail: str | None = None


def opted_out(request: Request) -> bool:
    return request.headers.get("dnt") == "1" or request.headers.get("sec-gpc") == "1"


def is_bot(request: Request) -> bool:
    ua = request.headers.get("user-agent", "")
    return not ua or bool(_BOT_UA.search(ua))


def referrer_host(referrer: str | None, own_host: str | None) -> str | None:
    """Just the other site's host name, never the full URL (it can hold
    search terms or tokens). Visits from our own pages count as direct."""
    if not referrer:
        return None
    try:
        host = (urlsplit(referrer).hostname or "").lower()
    except ValueError:
        return None
    if not host or (own_host and host == own_host.split(":")[0].lower()):
        return None
    return host[:100]


class Metrics:
    def __init__(self, pool: AsyncConnectionPool):
        self._pool = pool
        self._queue: list[Event] = []
        self._task: asyncio.Task | None = None

    # Recording

    def record(self, kind: str, *, user_id: str | None = None,
               path: str | None = None, value: float | None = None, detail: str | None = None) -> None:
        if len(self._queue) >= _MAX_QUEUE:
            return
        self._queue.append(Event(kind, datetime.now(UTC), user_id, path, value,
                                 detail[:120] if detail else None))

    # Background writing

    async def start(self) -> None:
        await self.prune()
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        await self.flush()

    async def _loop(self) -> None:
        last_prune = datetime.now(UTC)
        while True:
            await asyncio.sleep(_FLUSH_SECONDS)
            await self.flush()
            if datetime.now(UTC) - last_prune > timedelta(hours=12):
                await self.prune()
                last_prune = datetime.now(UTC)

    async def flush(self) -> None:
        if not self._queue:
            return
        batch, self._queue = self._queue, []
        try:
            async with self._pool.connection() as conn, conn.cursor() as cur:
                await cur.executemany(
                    "INSERT INTO app_events (at, kind, user_id, path, value, detail) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    [(e.at, e.kind, e.user_id, e.path, e.value, e.detail) for e in batch],
                )
        except Exception:
            logger.exception("Could not write %d metric events", len(batch))
            # Put them back for the next try, within the queue limit.
            self._queue = (batch + self._queue)[:_MAX_QUEUE]

    async def prune(self) -> None:
        try:
            async with self._pool.connection() as conn:
                await conn.execute(
                    "DELETE FROM app_events WHERE at < now() - make_interval(days => %s)", (RETENTION_DAYS,)
                )
        except Exception:
            logger.exception("Could not delete old metric events")

    # Reading (admin only)

    async def summary(self, days: int) -> dict:
        await self.flush()          # include events from the last few seconds
        since = datetime.now(UTC) - timedelta(days=days)
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                """
                SELECT date_trunc('day', at AT TIME ZONE 'UTC')::date AS day,
                       count(*) FILTER (WHERE kind = 'page_view'),
                       count(*) FILTER (WHERE kind = 'ask'),
                       count(*) FILTER (WHERE kind = 'signup'),
                       count(DISTINCT user_id)
                FROM app_events WHERE at >= %s
                GROUP BY 1 ORDER BY 1
                """,
                (since,),
            )
            daily = [
                {"day": r[0].isoformat(), "page_views": r[1],
                 "questions": r[2], "signups": r[3], "active_users": r[4]}
                for r in await cur.fetchall()
            ]
            await cur.execute(
                "SELECT kind, count(*) FROM app_events WHERE at >= %s GROUP BY kind", (since,)
            )
            counts = {k: n for k, n in await cur.fetchall()}
            await cur.execute(
                """
                SELECT count(*) FILTER (WHERE detail = 'error'),
                       count(*) FILTER (WHERE detail = 'cache'),
                       percentile_cont(0.5) WITHIN GROUP (ORDER BY value)
                           FILTER (WHERE detail NOT IN ('error', 'cache')),
                       percentile_cont(0.95) WITHIN GROUP (ORDER BY value)
                           FILTER (WHERE detail NOT IN ('error', 'cache'))
                FROM app_events WHERE kind = 'ask' AND at >= %s
                """,
                (since,),
            )
            ask_errors, ask_cached, p50, p95 = await cur.fetchone()
            await cur.execute(
                """
                SELECT detail, count(*) FROM app_events
                WHERE kind = 'ask' AND at >= %s AND detail NOT IN ('error', 'cache')
                GROUP BY detail ORDER BY 2 DESC LIMIT 5
                """,
                (since,),
            )
            models = [{"model": m, "count": n} for m, n in await cur.fetchall()]
            await cur.execute(
                """
                SELECT detail, count(*) FROM app_events
                WHERE kind = 'page_view' AND at >= %s AND detail IS NOT NULL
                GROUP BY detail ORDER BY 2 DESC LIMIT 8
                """,
                (since,),
            )
            referrers = [{"host": h, "views": n} for h, n in await cur.fetchall()]
            await cur.execute("SELECT count(*) FROM app_users")
            total_users = (await cur.fetchone())[0]
            await cur.execute("SELECT count(*) FROM paper_store WHERE status = 'done'")
            total_papers = (await cur.fetchone())[0]

        return {
            "days": days,
            "daily": daily,
            "totals": {
                "page_views": counts.get("page_view", 0),
                "signups": counts.get("signup", 0),
                "sign_ins": counts.get("login", 0),
                "failed_sign_ins": counts.get("login_failed", 0),
                "questions": counts.get("ask", 0),
                "searches": counts.get("search", 0),
                "uploads": counts.get("upload", 0),
                "indexing_failed": counts.get("index_failed", 0),
                "users": total_users,
                "papers": total_papers,
            },
            "answers": {
                "errors": ask_errors or 0,
                "cached": ask_cached or 0,
                "p50_seconds": round(p50, 2) if p50 is not None else None,
                "p95_seconds": round(p95, 2) if p95 is not None else None,
                "models": models,
            },
            "referrers": referrers,
        }
