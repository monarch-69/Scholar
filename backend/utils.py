from dataclasses import dataclass
from typing import Annotated, List, Tuple
from fastapi import FastAPI, Request
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field, StringConstraints
import asyncio
import logging
import numpy as np
import os

from vector_store import build_index, delete_paper

logger = logging.getLogger(__name__)


class Config(BaseModel):
    chroma_collection_name: str
    chroma_persistant_dir: str
    upload_file_limit: int  # MB
    postgres_conn_string: str


# Bounds keep one request from costing unbounded embedding/LLM work.
PaperId = Annotated[str, StringConstraints(min_length=1, max_length=64)]
Question = Annotated[str, StringConstraints(min_length=1, max_length=2000)]


class AskRequest(BaseModel):
    question: Question
    # One paper to answer from, or None to get help finding papers in the library.
    paper_id: PaperId | None = None


class SearchRequest(BaseModel):
    query: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    paper_id: PaperId | None = None
    k: Annotated[int, Field(ge=1, le=20)] = 8


# Cache scope for questions asked without a selected paper.
LIBRARY_SCOPE = frozenset({"__library__"})


# Tables for accounts and sessions, plus columns added to paper_store over
# time. Every statement is idempotent, so this runs safely on each start.
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS paper_store (
    paper_id             UUID PRIMARY KEY,
    paper_title          TEXT,
    paper_summary        TEXT,
    paper_authors        TEXT[],
    paper_size           NUMERIC,
    paper_chunks_created INTEGER,
    indexed              BOOLEAN DEFAULT FALSE,
    status               TEXT,
    error                TEXT
);
ALTER TABLE paper_store ADD COLUMN IF NOT EXISTS error TEXT;
ALTER TABLE paper_store ADD COLUMN IF NOT EXISTS uploaded_by UUID;
ALTER TABLE paper_store ADD COLUMN IF NOT EXISTS content_sha256 TEXT;
CREATE INDEX IF NOT EXISTS paper_store_sha256 ON paper_store (content_sha256);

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
CREATE UNIQUE INDEX IF NOT EXISTS app_users_email_lower ON app_users (lower(email));

CREATE TABLE IF NOT EXISTS app_sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     UUID NOT NULL REFERENCES app_users(user_id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL,
    last_seen   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS app_sessions_user ON app_sessions (user_id);
"""


# ── Semantic cache ─────────────────────────────────────────────────────────────

@dataclass
class _CacheEntry:
    embedding: list
    paper_ids: frozenset
    answer: str
    sources: list


class SemanticCache:
    """In-memory semantic cache keyed on (question embedding, scope).

    The scope is one paper id, or the whole library. Questions with cosine
    similarity >= threshold against a cached question in the same scope
    return the stored answer without touching the agent, tools, or LLM.
    The library is shared by every user, so cached answers hold nothing
    private.
    """

    def __init__(self, embedding_model, threshold: float = 0.92, max_entries: int = 500):
        self._model = embedding_model
        self._threshold = threshold
        self._max_entries = max_entries
        self._entries: List[_CacheEntry] = []

    def _cosine(self, a: list, b: list) -> float:
        va = np.array(a, dtype=np.float32)
        vb = np.array(b, dtype=np.float32)
        denom = float(np.linalg.norm(va) * np.linalg.norm(vb))
        return float(np.dot(va, vb) / denom) if denom else 0.0

    def lookup(self, question: str, paper_ids: frozenset) -> Tuple:
        """Return (answer, sources, embedding).

        On a hit: answer and sources are the cached values.
        On a miss: answer and sources are None; embedding is always returned
        so the caller can pass it to store() without re-embedding.
        """
        emb = self._model.embed_query(question)
        for entry in self._entries:
            if entry.paper_ids != paper_ids:
                continue
            sim = self._cosine(emb, entry.embedding)
            if sim >= self._threshold:
                logger.info("Semantic cache HIT (%.3f)", sim)
                return entry.answer, entry.sources, emb
        return None, None, emb

    def invalidate(self, paper_ids: frozenset) -> None:
        """Forget answers for one scope, e.g. when the library changes."""
        self._entries = [e for e in self._entries if e.paper_ids != paper_ids]

    def store(self, embedding: list, paper_ids: frozenset, answer: str, sources: list) -> None:
        self._entries.append(_CacheEntry(
            embedding=embedding,
            paper_ids=paper_ids,
            answer=answer,
            sources=sources,
        ))
        # Bounded so memory can't grow forever. Rebinding (rather than
        # deleting in place) keeps a lookup iterating in another thread safe.
        if len(self._entries) > self._max_entries:
            self._entries = self._entries[-self._max_entries:]


# ── Config + DB helpers ────────────────────────────────────────────────────────

def load_config() -> Config:
    return Config(
        chroma_collection_name=os.getenv("CHROMA_COLLECTION_NAME") or "research_papers",
        chroma_persistant_dir=os.getenv("CHROMA_PERSISTANT_DIR") or "rag-store/chroma",
        upload_file_limit=int(os.getenv("UPLOAD_FILE_LIMIT") or 10),
        postgres_conn_string=os.getenv("POSTGRES_CONNECTION_STRING") or ""
    )


async def get_meta_db(request: Request):
    """FastAPI dependency: yields a checked-out pool connection."""
    _conn_pool: AsyncConnectionPool = request.app.state.meta_db
    async with _conn_pool.connection() as _connection:
        yield _connection


async def indexer_bg_worker(
    app: FastAPI,
    paper_id: str,
    paper_title: str,
    content: bytes,
) -> None:
    """Background task: index a PDF and update its status in the DB.

    A semaphore caps how many PDFs are parsed and embedded at once, so a burst
    of uploads queues up instead of exhausting CPU and memory.
    """
    try:
        async with app.state.index_slots:
            chunks_created: int = await asyncio.to_thread(
                build_index, app.state.vector_store, paper_id, paper_title, pdf_content=content
            )
        async with app.state.meta_db.connection() as connection:
            await connection.execute(
                "UPDATE paper_store SET status = 'done', paper_chunks_created = %s WHERE paper_id = %s",
                (chunks_created, paper_id),
            )
        # Library answers may now be out of date.
        app.state.semantic_cache.invalidate(LIBRARY_SCOPE)
    except Exception as exc:
        logger.exception("Failed to index paper %s", paper_id)
        # Only our own ValueError messages are written for the user to see;
        # anything else could expose internals.
        reason = str(exc)[:300] if isinstance(exc, ValueError) else "Indexing failed. The PDF may be scanned or damaged."
        try:
            # Drop any chunks a half-finished run left behind.
            await asyncio.to_thread(delete_paper, app.state.vector_store, paper_id)
        except Exception:
            logger.exception("Could not clean up chunks of paper %s", paper_id)
        try:
            async with app.state.meta_db.connection() as connection:
                await connection.execute(
                    "UPDATE paper_store SET status = 'failed', error = %s WHERE paper_id = %s",
                    (reason, paper_id),
                )
        except Exception:
            logger.exception("Could not mark paper %s as failed", paper_id)
