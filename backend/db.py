"""Postgres: the connection pool, the tables, and a request dependency.

Works with a local Postgres or a hosted one such as Supabase. For Supabase,
use the pooler connection string. On port 6543 (transaction mode) prepared
statements don't work, so they are switched off automatically.
"""
from __future__ import annotations

import logging
import os

from fastapi import Request
from psycopg.conninfo import conninfo_to_dict
from psycopg_pool import AsyncConnectionPool

logger = logging.getLogger(__name__)

# Every statement can run again safely, so this is applied on each start.
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS paper_store (
    paper_id             UUID PRIMARY KEY,
    paper_title          TEXT,
    paper_summary        TEXT,
    paper_authors        TEXT[],
    paper_size           NUMERIC,
    paper_chunks_created INTEGER,
    status               TEXT,
    error                TEXT
);
ALTER TABLE paper_store ADD COLUMN IF NOT EXISTS error TEXT;
ALTER TABLE paper_store ADD COLUMN IF NOT EXISTS uploaded_by UUID;
ALTER TABLE paper_store ADD COLUMN IF NOT EXISTS content_sha256 TEXT;
CREATE INDEX IF NOT EXISTS paper_store_status ON paper_store (status);
DROP INDEX IF EXISTS paper_store_sha256;

CREATE TABLE IF NOT EXISTS app_users (
    user_id        UUID PRIMARY KEY,
    username       TEXT NOT NULL,
    email          TEXT NOT NULL,
    password_hash  TEXT NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    failed_logins  INTEGER NOT NULL DEFAULT 0,
    locked_until   TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS app_users_username_lower ON app_users (lower(username));
-- When the email was confirmed. Accounts made before this column existed
-- count as confirmed (once, when the column is added).
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                   WHERE table_schema = current_schema() AND table_name = 'app_users'
                     AND column_name = 'email_verified_at') THEN
        ALTER TABLE app_users ADD COLUMN email_verified_at TIMESTAMPTZ;
        UPDATE app_users SET email_verified_at = created_at;
    END IF;
END $$;

-- One-time links sent by email. Only the SHA-256 of the token is kept.
CREATE TABLE IF NOT EXISTS auth_tokens (
    token_hash  TEXT PRIMARY KEY,
    user_id     UUID NOT NULL REFERENCES app_users(user_id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,              -- 'verify' or 'reset'
    expires_at  TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS auth_tokens_user ON auth_tokens (user_id, kind);
CREATE UNIQUE INDEX IF NOT EXISTS app_users_email_lower ON app_users (lower(email));

CREATE TABLE IF NOT EXISTS app_sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     UUID NOT NULL REFERENCES app_users(user_id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL,
    last_seen   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS app_sessions_user ON app_sessions (user_id);
CREATE INDEX IF NOT EXISTS app_sessions_expires ON app_sessions (expires_at);

CREATE TABLE IF NOT EXISTS app_events (
    id       BIGSERIAL PRIMARY KEY,
    at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind     TEXT NOT NULL,
    user_id  UUID,
    path     TEXT,
    value    DOUBLE PRECISION,
    detail   TEXT
);
CREATE INDEX IF NOT EXISTS app_events_at ON app_events (at);
CREATE INDEX IF NOT EXISTS app_events_kind_at ON app_events (kind, at);

-- Visitors used to be counted by a daily hash of their IP. No more: drop
-- the hashes and the salts that could link them back to an IP.
ALTER TABLE app_events DROP COLUMN IF EXISTS visitor;
DROP TABLE IF EXISTS app_metric_salts;

-- One question and its answer. paper_id NULL means library mode.
CREATE TABLE IF NOT EXISTS chat_turns (
    id        BIGSERIAL PRIMARY KEY,
    user_id   UUID NOT NULL REFERENCES app_users(user_id) ON DELETE CASCADE,
    paper_id  UUID REFERENCES paper_store(paper_id) ON DELETE CASCADE,
    at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    question  TEXT NOT NULL,
    answer    TEXT NOT NULL,
    sources   JSONB NOT NULL DEFAULT '[]',
    model     TEXT
);
CREATE INDEX IF NOT EXISTS chat_turns_user_paper ON chat_turns (user_id, paper_id, id);
"""

# The same PDF can't be in the library twice unless the earlier upload
# failed. Kept apart from SCHEMA_SQL: on an old database that already holds
# duplicates it fails, and the app should still start.
_UNIQUE_PDF_SQL = """
DROP INDEX IF EXISTS paper_store_sha256_live;
CREATE UNIQUE INDEX IF NOT EXISTS paper_store_sha256_active
    ON paper_store (content_sha256) WHERE status IN ('done', 'processing', 'review');
"""

# Supabase publishes tables in the public schema through its Data API.
# Turning on row level security with no policies blocks that API (anon and
# signed-in API roles see nothing), while this app keeps full access because
# it connects as the tables' owner. On a plain Postgres it does no harm.
_LOCKDOWN_SQL = """
DO $$
DECLARE
    t text;
    r text;
BEGIN
    FOREACH t IN ARRAY ARRAY['paper_store', 'app_users', 'app_sessions', 'app_events', 'chat_turns', 'auth_tokens'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                EXECUTE format('REVOKE ALL ON %I FROM %I', t, r);
            END IF;
        END LOOP;
    END LOOP;
END $$;
"""


def _transaction_pooler(conninfo: str) -> bool:
    flag = os.getenv("PG_DISABLE_PREPARED")
    if flag is not None:
        return flag.lower() in ("1", "true", "yes")
    try:
        return conninfo_to_dict(conninfo).get("port") == "6543"
    except Exception:
        return False


def create_pool(conninfo: str) -> AsyncConnectionPool:
    kwargs = {"prepare_threshold": None} if _transaction_pooler(conninfo) else {}
    return AsyncConnectionPool(
        conninfo,
        min_size=1,
        max_size=int(os.getenv("PG_POOL_MAX") or 10),
        timeout=10,
        max_idle=300,
        kwargs=kwargs,
        # Hosted poolers close idle connections; check before handing one out.
        check=AsyncConnectionPool.check_connection,
        open=False,
    )


async def migrate(pool: AsyncConnectionPool) -> None:
    """Create or upgrade the tables. A failure here stops startup, because
    nothing works without them. The two extras only log a warning."""
    async with pool.connection() as conn:
        await conn.execute(SCHEMA_SQL)
    for name, sql in (("unique PDF index", _UNIQUE_PDF_SQL), ("row level security", _LOCKDOWN_SQL)):
        try:
            async with pool.connection() as conn:
                await conn.execute(sql)
        except Exception as exc:
            logger.warning("Skipped %s: %s", name, exc)


async def get_meta_db(request: Request):
    """Dependency: a pooled connection for the length of the request."""
    async with request.app.state.meta_db.connection() as connection:
        yield connection
