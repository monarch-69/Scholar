"""Settings, request bodies, in-memory caches and the indexing job."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass
from typing import Annotated

import numpy as np
from fastapi import FastAPI
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field, StringConstraints

from agent import PaperInfo
from sections import IndexingError
from summaries import suggest_summary
from vector_store import build_index, delete_paper

logger = logging.getLogger(__name__)


class Config(BaseModel):
    chroma_collection_name: str
    chroma_persistant_dir: str
    upload_file_limit: int  # MB
    postgres_conn_string: str


def load_config() -> Config:
    return Config(
        chroma_collection_name=os.getenv("CHROMA_COLLECTION_NAME") or "research_papers",
        chroma_persistant_dir=os.getenv("CHROMA_PERSISTANT_DIR") or "rag-store/chroma",
        upload_file_limit=int(os.getenv("UPLOAD_FILE_LIMIT") or 10),
        postgres_conn_string=os.getenv("POSTGRES_CONNECTION_STRING") or "",
    )


# Request bodies. The length limits keep one request from costing an
# unbounded amount of embedding or model work.

PaperId = Annotated[str, StringConstraints(min_length=1, max_length=64)]
Question = Annotated[str, StringConstraints(min_length=1, max_length=2000)]


class AskRequest(BaseModel):
    question: Question
    # The paper to answer from. None means "help me find papers in the library".
    paper_id: PaperId | None = None


class SummaryBody(BaseModel):
    summary: Annotated[str, StringConstraints(min_length=1, max_length=2000)]


class SearchRequest(BaseModel):
    query: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    paper_id: PaperId | None = None
    k: Annotated[int, Field(ge=1, le=20)] = 8


# Semantic cache

# Cache scope for questions asked without a selected paper.
LIBRARY_SCOPE = frozenset({"__library__"})


@dataclass(slots=True)
class _CacheEntry:
    vector: np.ndarray          # unit length, so a dot product is the cosine
    scope: frozenset
    answer: str
    sources: list


class SemanticCache:
    """Reuses an answer when a new question is nearly the same as an earlier
    one in the same scope (one paper, or the whole library).

    The library is shared by everyone, so cached answers hold nothing private.
    """

    def __init__(self, embedding_model, threshold: float = 0.92, max_entries: int = 500):
        self._model = embedding_model
        self._threshold = threshold
        self._max_entries = max_entries
        self._entries: list[_CacheEntry] = []

    @staticmethod
    def _unit(embedding: list[float]) -> np.ndarray:
        v = np.asarray(embedding, dtype=np.float32)
        norm = float(np.linalg.norm(v))
        return v / norm if norm else v

    def lookup(self, question: str, scope: frozenset) -> tuple[str | None, list | None, np.ndarray]:
        """(answer, sources, vector). On a miss the first two are None; the
        vector comes back either way so store() needn't embed again."""
        vector = self._unit(self._model.embed_query(question))
        entries = self._entries         # one snapshot; store() rebinds the list
        best, best_sim = None, self._threshold
        for entry in entries:
            if entry.scope != scope:
                continue
            sim = float(entry.vector @ vector)
            if sim >= best_sim:
                best, best_sim = entry, sim
        if best is not None:
            logger.info("Semantic cache hit (%.3f)", best_sim)
            return best.answer, best.sources, vector
        return None, None, vector

    def invalidate(self, scope: frozenset) -> None:
        """Forget answers for one scope, e.g. when the library changes."""
        self._entries = [e for e in self._entries if e.scope != scope]

    def store(self, vector: np.ndarray, scope: frozenset, answer: str, sources: list) -> None:
        # Rebuilt rather than changed in place, so a lookup running in another
        # thread always sees a complete list.
        entries = [*self._entries, _CacheEntry(vector, scope, answer, sources)]
        self._entries = entries[-self._max_entries:]


# Catalog cache

class CatalogCache:
    """Papers that finished indexing, newest first. Every question and search
    needs this list, so it is kept for a short while instead of being read
    from Postgres each time. Indexing and removal clear it straight away."""

    LIMIT = 500

    def __init__(self, ttl_seconds: float = 60.0):
        self._ttl = ttl_seconds
        self._papers: list[PaperInfo] | None = None
        self._loaded_at = 0.0
        self._lock = asyncio.Lock()

    def invalidate(self) -> None:
        self._papers = None

    async def get(self, pool: AsyncConnectionPool) -> list[PaperInfo]:
        papers = self._papers
        if papers is not None and time.monotonic() - self._loaded_at < self._ttl:
            return papers
        async with self._lock:
            if self._papers is not None and time.monotonic() - self._loaded_at < self._ttl:
                return self._papers
            async with pool.connection() as conn, conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT paper_id, paper_title, paper_authors, paper_summary
                    FROM paper_store WHERE status = 'done'
                    ORDER BY paper_id DESC LIMIT %s
                    """,
                    (self.LIMIT,),
                )
                rows = await cur.fetchall()
            self._papers = [
                PaperInfo(
                    paper_id=str(r[0]),
                    title=r[1] or "Untitled",
                    authors=", ".join(r[2]) if r[2] else None,
                    summary=r[3],
                )
                for r in rows
            ]
            self._loaded_at = time.monotonic()
            return self._papers


def library_changed(app: FastAPI, paper_id: str | None = None) -> None:
    """Drop everything that depends on which papers are in the library."""
    app.state.catalog.invalidate()
    app.state.semantic_cache.invalidate(LIBRARY_SCOPE)
    if paper_id:
        app.state.semantic_cache.invalidate(frozenset({paper_id}))


# Indexing job

# Seconds between "still indexing" warnings for a slow or stuck PDF.
WATCH_EVERY = 60

async def indexer_bg_worker(
    app: FastAPI, paper_id: str, paper_title: str, content: bytes, needs_summary: bool = False
) -> None:
    """Index one PDF in the background and record how it went.

    A semaphore limits how many PDFs are parsed and embedded at once, so a
    burst of uploads waits its turn instead of using up CPU and memory.

    When the uploader gave no summary, one is suggested and the paper waits
    in 'review' until they accept it. Only then does it join the library.
    """
    started = time.monotonic()
    try:
        async with app.state.index_slots:
            logger.info("Indexing %s (%r, %d KB)", paper_id, paper_title, len(content) // 1024)
            job = asyncio.ensure_future(asyncio.to_thread(
                build_index, app.state.vector_store, paper_id, paper_title, pdf_content=content
            ))
            # shortcut: a hung PDF parser can't be stopped from here, only reported; parse in a
            # subprocess with a timeout if this shows up in the logs.
            while not job.done():
                await asyncio.wait({job}, timeout=WATCH_EVERY)
                if not job.done():
                    logger.warning("Paper %s still indexing after %ds; the PDF may be stuck",
                                   paper_id, time.monotonic() - started)
            result = job.result()
        summary = await suggest_summary(app.state.llms, paper_title, result.lead_text) if needs_summary else None
        async with app.state.meta_db.connection() as connection:
            if needs_summary:
                await connection.execute(
                    "UPDATE paper_store SET status = 'review', paper_summary = %s, paper_chunks_created = %s "
                    "WHERE paper_id = %s",
                    (summary or None, result.chunks, paper_id),
                )
            else:
                await connection.execute(
                    "UPDATE paper_store SET status = 'done', paper_chunks_created = %s WHERE paper_id = %s",
                    (result.chunks, paper_id),
                )
        if not needs_summary:
            library_changed(app)
        app.state.metrics.record("index_done", value=result.chunks)
        logger.info("Indexed %s: %d passages in %.1fs", paper_id, result.chunks, time.monotonic() - started)
    except Exception as exc:
        # Only messages we wrote ourselves are shown to the user; anything
        # else could leak details about the server.
        if isinstance(exc, IndexingError):
            logger.warning("Paper %s was not indexed: %s", paper_id, exc)
            reason = str(exc)[:300]
        else:
            logger.exception("Failed to index paper %s", paper_id)
            reason = "Indexing failed. The PDF may be scanned or damaged."
        try:
            # Remove any passages a half-finished run left behind.
            await asyncio.to_thread(delete_paper, app.state.vector_store, paper_id)
        except Exception:
            logger.exception("Could not clean up passages of paper %s", paper_id)
        try:
            async with app.state.meta_db.connection() as connection:
                await connection.execute(
                    "UPDATE paper_store SET status = 'failed', error = %s WHERE paper_id = %s",
                    (reason, paper_id),
                )
        except Exception:
            logger.exception("Could not mark paper %s as failed", paper_id)
        app.state.metrics.record("index_failed", detail=type(exc).__name__)
