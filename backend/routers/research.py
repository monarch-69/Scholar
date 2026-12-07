"""Papers: upload, list, status, remove, semantic search, and questions.

Every route here needs a signed-in user (see app.py). The library is shared:
everyone sees papers that finished indexing, and only the uploader (or an
admin) can remove one.
"""
import asyncio
import hashlib
import json
import logging
import time
import uuid
from math import ceil
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.prebuilt import create_react_agent
from psycopg import AsyncConnection
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from uuid_utils import uuid7

from agent import TOOL_LABELS, PaperInfo, PassageRegistry, build_sources, extract_token, make_tools, system_prompt
from db import get_meta_db
from security import User, current_user, is_admin, limiter
from summaries import SUMMARY_MAX
from utils import (
    LIBRARY_SCOPE,
    AskRequest,
    SearchRequest,
    SemanticCache,
    SummaryBody,
    indexer_bg_worker,
    library_changed,
    logger,
)
from vector_store import delete_paper, passage_text

router = APIRouter(prefix="/research")

CurrentUser = Annotated[User, Depends(current_user)]
Connection = Annotated[AsyncConnection, Depends(get_meta_db)]

_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

# Longest one model attempt may take, in seconds. The primary and fallback
# together stay under the 90 s the browser waits (AskPanel.tsx), so people see
# the server's own error message rather than a generic timeout.
_AGENT_TIMEOUT = 35.0

_BUSY_MSG = "The AI model is busy right now. Please try again in a minute."
_QUOTA_MSG = "The AI service has hit its usage limit. Please try again in a few minutes."
_AUTH_MSG = "The AI service rejected the API key. Check GOOGLE_API_KEY on the server."
_MODEL_GONE_MSG = "The AI model isn't available. Check GEMINI_PRIMARY_MODEL and GEMINI_FALLBACK_MODEL on the server."
_GENERIC_MSG = "Something went wrong while answering. Please try again."
_SEARCH_DOWN_MSG = "The search service is unavailable right now. Please try again in a minute."

# Saved turns per person per paper (or library mode); older ones are dropped.
HISTORY_KEEP = 50

_BUSY_WORDS = ("503", "unavailable", "high demand", "overloaded", "timed out", "timeout")
_QUOTA_WORDS = ("429", "resource_exhausted", "quota", "rate limit")
_AUTH_WORDS = ("api key", "api_key", "401", "403", "permission_denied", "unauthenticated")
_GONE_WORDS = ("404", "not_found", "not found", "no longer available")


def _error_text(exc: BaseException) -> str:
    return f"{type(exc).__name__} {exc}".lower()


def _worth_retrying(exc: BaseException) -> bool:
    """Errors another model might not have: busy, rate-limited, timed out,
    or a model Google has retired."""
    if isinstance(exc, TimeoutError):
        return True
    text = _error_text(exc)
    return any(k in text for k in _BUSY_WORDS + _QUOTA_WORDS + _GONE_WORDS)


def _friendly_error(exc: BaseException) -> str:
    """A safe message for the user in place of a raw Google/LangChain error."""
    if isinstance(exc, TimeoutError):
        return _BUSY_MSG
    text = _error_text(exc)
    for words, message in ((_BUSY_WORDS, _BUSY_MSG), (_QUOTA_WORDS, _QUOTA_MSG),
                           (_AUTH_WORDS, _AUTH_MSG), (_GONE_WORDS, _MODEL_GONE_MSG)):
        if any(k in text for k in words):
            return message
    return _GENERIC_MSG


async def _with_deadline(source, deadline: float):
    """Pass events through from `source`, raising TimeoutError at `deadline`.

    The wait itself is timed, so a model call that hangs without sending
    anything still ends on time.
    """
    it = source.__aiter__()
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            try:
                event = await asyncio.wait_for(it.__anext__(), timeout=remaining)
            except StopAsyncIteration:
                return
            yield event
    finally:
        aclose = getattr(it, "aclose", None)
        if aclose:
            await aclose()


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _check_uuid(paper_id: str) -> str:
    # paper_id is a UUID column; anything else would make Postgres raise.
    try:
        return str(uuid.UUID(paper_id))
    except ValueError:
        raise HTTPException(status_code=404, detail="Paper not found.") from None


async def _paper_state(connection: AsyncConnection, paper_id: str):
    """(status, chunks, error, uploaded_by, summary), or None."""
    async with connection.cursor() as cursor:
        await cursor.execute(
            "SELECT status, paper_chunks_created, error, uploaded_by, paper_summary FROM paper_store WHERE paper_id = %s",
            (paper_id,),
        )
        return await cursor.fetchone()


async def _ready_paper(request: Request, catalog: list[PaperInfo], paper_id: str) -> PaperInfo:
    """The selected paper, or a clear error when it can't be used (yet)."""
    paper_id = _check_uuid(paper_id)
    for p in catalog:
        if p.paper_id == paper_id:
            return p
    # Not in the list of finished papers: say why.
    async with request.app.state.meta_db.connection() as conn:
        state = await _paper_state(conn, paper_id)
    if state is not None and state[0] == "processing":
        raise HTTPException(status_code=409, detail="That paper isn't ready yet. Wait for indexing to finish.")
    raise HTTPException(status_code=404, detail="Paper not found.")


def _owner(state, user: User) -> bool:
    return state is not None and state[3] is not None and str(state[3]) == user.user_id


async def _save_turn(app, user_id: str, paper_id: str | None, question: str, answer: str,
                     sources: list, model: str | None) -> None:
    """Keep the turn for its owner. A failure only loses the history entry."""
    try:
        async with app.state.meta_db.connection() as conn:
            await conn.execute(
                "INSERT INTO chat_turns (user_id, paper_id, question, answer, sources, model) VALUES (%s, %s, %s, %s, %s, %s)",
                (user_id, paper_id, question, answer, Jsonb(sources), model),
            )
            await conn.execute(
                """
                DELETE FROM chat_turns WHERE user_id = %s AND paper_id IS NOT DISTINCT FROM %s::uuid
                  AND id NOT IN (SELECT id FROM chat_turns WHERE user_id = %s AND paper_id IS NOT DISTINCT FROM %s::uuid
                                 ORDER BY id DESC LIMIT %s)
                """,
                (user_id, paper_id, user_id, paper_id, HISTORY_KEEP),
            )
    except Exception:
        logger.exception("Could not save a chat turn")


# Models

@router.get("/models")
async def list_models(request: Request) -> dict:
    names = [name for name, _ in request.app.state.llms]
    return {"primary": names[0], "fallback": names[1] if len(names) > 1 else None}


# Upload and index

@router.post("/index", status_code=202)
async def index_research_paper(
    request: Request,
    bg_worker: BackgroundTasks,
    connection: Connection,
    user: CurrentUser,
    file: Annotated[UploadFile, File()],
    paper_title: Annotated[str, Form(min_length=1, max_length=300)],
    paper_summary: Annotated[str | None, Form(max_length=2000)] = None,
    paper_authors: Annotated[str | None, Form(max_length=1000)] = None,
) -> dict:
    limiter.check("index", user.user_id)
    limit_mb: int = request.app.state.config.upload_file_limit
    size_bytes = file.size or 0
    if size_bytes <= 0 or size_bytes > limit_mb * 1024 * 1024:
        raise HTTPException(status_code=422, detail=f"The PDF must be larger than 0 and at most {limit_mb} MB.")

    file_content = await file.read()
    # Trust the bytes, not the file name or the browser's content type:
    # every PDF starts with "%PDF-" (some have a little junk before it).
    if b"%PDF-" not in file_content[:1024]:
        logger.warning("Upload by %s refused: not a PDF (%d bytes)", user.username, size_bytes)
        raise HTTPException(status_code=422, detail="That file isn't a PDF.")

    paper_title = paper_title.strip()
    if not paper_title:
        raise HTTPException(status_code=422, detail="paper_title must not be empty.")
    authors = [a.strip() for a in (paper_authors or "").split(",") if a.strip()] or None
    summary = (paper_summary or "").strip() or None
    paper_id = str(uuid7())
    digest = hashlib.sha256(file_content).hexdigest()

    try:
        async with connection.cursor() as cursor:
            # The same file twice would only add duplicate passages.
            await cursor.execute(
                "SELECT 1 FROM paper_store WHERE content_sha256 = %s AND status IN ('done', 'processing', 'review') LIMIT 1",
                (digest,),
            )
            if await cursor.fetchone():
                raise HTTPException(status_code=409, detail="This PDF is already in the library.")
            await cursor.execute(
                """
                INSERT INTO paper_store (
                    paper_id, paper_title, paper_summary, paper_authors, paper_size,
                    status, uploaded_by, content_sha256
                ) VALUES (%s, %s, %s, %s, %s, 'processing', %s, %s)
                """,
                (paper_id, paper_title, summary, authors, ceil(size_bytes / 1024 / 1024), user.user_id, digest),
            )
        await connection.commit()
    except HTTPException:
        raise
    except UniqueViolation:
        # Two uploads of the same file at the same moment.
        raise HTTPException(status_code=409, detail="This PDF is already in the library.") from None
    except Exception:
        # The details stay in the server log; they can describe the schema
        # or the connection.
        logger.exception("Could not record paper %s", paper_id)
        raise HTTPException(status_code=500, detail="Could not save the paper. Please try again.") from None

    bg_worker.add_task(indexer_bg_worker, request.app, paper_id, paper_title, file_content, summary is None)
    request.app.state.metrics.record("upload", user_id=user.user_id, value=size_bytes)
    logger.info("Upload %s by %s: %r, %d KB", paper_id, user.username, paper_title, size_bytes // 1024)
    return {"paper_id": paper_id, "status": "processing"}


# List papers

@router.get("/papers")
async def list_papers(connection: Connection, user: CurrentUser) -> list[dict]:
    # Finished papers are for everyone. Uploads still indexing, or failed,
    # are shown only to the person who uploaded them.
    admin = is_admin(user)
    async with connection.cursor() as cursor:
        await cursor.execute(
            """
            SELECT paper_id, paper_title, paper_summary, paper_authors, status,
                   paper_chunks_created, error, uploaded_by
            FROM paper_store
            WHERE status = 'done' OR uploaded_by = %s
            ORDER BY paper_id DESC
            LIMIT 500
            """,
            (user.user_id,),
        )
        rows = await cursor.fetchall()
    return [
        {
            "paper_id": str(row[0]),
            "paper_title": row[1],
            "paper_summary": row[2],
            "paper_authors": ", ".join(row[3]) if row[3] else None,
            "status": row[4],
            "chunks": row[5],
            "error": row[6],
            "can_remove": admin or (row[7] is not None and str(row[7]) == user.user_id),
            "mine": row[7] is not None and str(row[7]) == user.user_id,
        }
        for row in rows
    ]


# Conversation history. Defined before "/{paper_id}" so "history" isn't
# read as a paper id. Each person only ever sees their own turns.

@router.get("/history")
async def get_history(connection: Connection, user: CurrentUser, paper_id: str | None = None) -> dict:
    pid = _check_uuid(paper_id) if paper_id else None
    async with connection.cursor() as cursor:
        await cursor.execute(
            """
            SELECT question, answer, sources, model, at FROM chat_turns
            WHERE user_id = %s AND paper_id IS NOT DISTINCT FROM %s::uuid
            ORDER BY id DESC LIMIT %s
            """,
            (user.user_id, pid, HISTORY_KEEP),
        )
        rows = await cursor.fetchall()
    turns = [
        {"question": r[0], "answer": r[1], "sources": r[2], "model": r[3], "at": r[4].isoformat()}
        for r in reversed(rows)
    ]
    return {"paper_id": pid, "turns": turns}


@router.delete("/history", status_code=204)
async def clear_history(connection: Connection, user: CurrentUser, paper_id: str | None = None) -> Response:
    pid = _check_uuid(paper_id) if paper_id else None
    await connection.execute(
        "DELETE FROM chat_turns WHERE user_id = %s AND paper_id IS NOT DISTINCT FROM %s::uuid",
        (user.user_id, pid),
    )
    await connection.commit()
    logger.info("Chat history cleared by %s for %s", user.username, pid or "library mode")
    return Response(status_code=204)


# One paper's status

@router.get("/{paper_id}/status")
async def get_paper_status(paper_id: str, connection: Connection, user: CurrentUser) -> dict:
    paper_id = _check_uuid(paper_id)
    state = await _paper_state(connection, paper_id)
    # Someone else's unfinished upload looks the same as a missing one.
    if state is None or (state[0] != "done" and not _owner(state, user)):
        raise HTTPException(status_code=404, detail="Paper not found.")
    return {"paper_id": paper_id, "status": state[0], "chunks": state[1], "error": state[2], "summary": state[4]}


# Accept (or edit) a paper's summary

@router.post("/{paper_id}/summary")
async def save_summary(
    request: Request, paper_id: str, body: SummaryBody, connection: Connection, user: CurrentUser
) -> dict:
    """The uploader accepts the suggested summary, edited or not. A paper in
    'review' joins the library at this point."""
    paper_id = _check_uuid(paper_id)
    state = await _paper_state(connection, paper_id)
    allowed = _owner(state, user) or is_admin(user)
    if state is None or (state[0] != "done" and not allowed):
        raise HTTPException(status_code=404, detail="Paper not found.")
    if not allowed:
        raise HTTPException(status_code=403, detail="Only the person who uploaded this paper can change it.")
    if state[0] not in ("review", "done"):
        raise HTTPException(status_code=409, detail="The paper isn't ready for that yet.")
    summary = " ".join(body.summary.split())[:SUMMARY_MAX]
    if not summary:
        raise HTTPException(status_code=422, detail="The summary can't be empty.")
    await connection.execute(
        "UPDATE paper_store SET paper_summary = %s, status = 'done' WHERE paper_id = %s",
        (summary, paper_id),
    )
    await connection.commit()
    library_changed(request.app, paper_id)
    logger.info("Summary of %s accepted by %s%s", paper_id, user.username, "" if _owner(state, user) else " (admin)")
    return {"paper_id": paper_id, "status": "done", "summary": summary}


# Remove a paper

@router.delete("/{paper_id}", status_code=204)
async def remove_paper(request: Request, paper_id: str, connection: Connection, user: CurrentUser) -> Response:
    paper_id = _check_uuid(paper_id)
    state = await _paper_state(connection, paper_id)
    allowed = _owner(state, user) or is_admin(user)
    if state is None or (state[0] != "done" and not allowed):
        raise HTTPException(status_code=404, detail="Paper not found.")
    if not allowed:
        raise HTTPException(status_code=403, detail="Only the person who uploaded this paper can remove it.")
    if state[0] == "processing":
        # The indexer would add the passages back after we delete them.
        raise HTTPException(status_code=409, detail="Wait for indexing to finish, then remove it.")

    try:
        await asyncio.to_thread(delete_paper, request.app.state.vector_store, paper_id)
    except Exception:
        logger.exception("Could not delete passages of paper %s", paper_id)
        raise HTTPException(status_code=503, detail=_SEARCH_DOWN_MSG) from None
    await connection.execute("DELETE FROM paper_store WHERE paper_id = %s", (paper_id,))
    await connection.commit()
    library_changed(request.app, paper_id)
    logger.info("Paper %s removed by %s%s", paper_id, user.username, "" if _owner(state, user) else " (admin)")
    return Response(status_code=204)


# Semantic search (no AI model involved)

@router.post("/search")
async def semantic_search(request: Request, body: SearchRequest, user: CurrentUser) -> dict:
    limiter.check("search", user.user_id)
    query = body.query.strip()
    if not query:
        raise HTTPException(status_code=422, detail="query must not be empty.")

    catalog = await request.app.state.catalog.get(request.app.state.meta_db)
    titles = {p.paper_id: p.title for p in catalog}
    search_filter = None
    if body.paper_id is not None:
        paper = await _ready_paper(request, catalog, body.paper_id)
        search_filter = {"id": paper.paper_id}

    try:
        hits = await asyncio.to_thread(
            request.app.state.vector_store.similarity_search_with_score, query, k=body.k * 2, filter=search_filter
        )
    except Exception:
        logger.exception("Semantic search failed")
        raise HTTPException(status_code=503, detail=_SEARCH_DOWN_MSG) from None

    results = []
    for doc, distance in hits:
        m = doc.metadata
        if m.get("id") not in titles:
            continue                    # removed, or still indexing
        # Chroma's default distance is squared L2. For unit-length embeddings
        # that is 2 - 2·cos, so this gives back the cosine similarity.
        score = max(0.0, min(1.0, 1.0 - float(distance) / 2.0))
        results.append({
            "paper_id": m.get("id"),
            "paper_name": titles[m["id"]],
            "section": m.get("section_path") or m.get("section"),
            "page": m.get("page"),
            "excerpt": passage_text(doc),
            "score": round(score, 4),
        })
        if len(results) >= body.k:
            break
    request.app.state.metrics.record("search", user_id=user.user_id, value=len(results))
    logger.info("Search by %s: %d results", user.username, len(results))
    return {"query": query, "results": results}


# Ask: ReAct agent, streamed over SSE, with a semantic cache in front

@router.post("/ask")
async def ask_papers(request: Request, body: AskRequest, user: CurrentUser) -> StreamingResponse:
    if not body.question.strip():
        raise HTTPException(status_code=422, detail="question must not be empty.")
    limiter.check("ask", user.user_id)
    limiter.check("ask_all", "all")
    started = time.monotonic()
    app = request.app
    metrics = app.state.metrics

    catalog = await app.state.catalog.get(app.state.meta_db)
    paper = await _ready_paper(request, catalog, body.paper_id) if body.paper_id is not None else None
    cache: SemanticCache = app.state.semantic_cache
    scope = frozenset({paper.paper_id}) if paper else LIBRARY_SCOPE
    paper_id = paper.paper_id if paper else None

    # This is also the first call to the embedding model, so if Ollama is
    # down the user gets a clear 503 instead of a bare 500.
    try:
        cached_answer, cached_sources, question_vec = await asyncio.to_thread(cache.lookup, body.question, scope)
    except Exception:
        logger.exception("Embedding model unavailable")
        raise HTTPException(status_code=503, detail=_SEARCH_DOWN_MSG) from None

    if cached_answer is not None:
        metrics.record("ask", user_id=user.user_id, value=time.monotonic() - started, detail="cache")
        logger.info("Answer for %s on %s: from the cache", user.username, paper_id or "library")

        async def cached_stream():
            yield _sse("token", cached_answer)
            await _save_turn(app, user.user_id, paper_id, body.question, cached_answer, cached_sources, "cache")
            yield _sse("done", {"sources": cached_sources, "model": "cache"})

        return StreamingResponse(cached_stream(), media_type="text/event-stream", headers=_SSE_HEADERS)

    llms = app.state.llms
    vector_store = app.state.vector_store
    messages = [SystemMessage(content=system_prompt(paper, len(catalog))), HumanMessage(content=body.question)]

    async def live_stream():
        sources: list = []
        answer = ""
        used_model: str | None = None
        last_exc: BaseException | None = None

        yield _sse("step", {"type": "planning", "text": "Reading the question…"})

        for idx, (model_name, llm) in enumerate(llms):
            # New labels for each attempt, so a retry can't cite a passage
            # that only the failed attempt saw.
            registry = PassageRegistry(titles={p.paper_id: p.title for p in catalog})
            agent = create_react_agent(llm, make_tools(vector_store, paper, catalog, registry))
            answer = ""
            last_exc = None
            try:
                async for event in _with_deadline(
                    agent.astream_events({"messages": messages}, version="v2", config={"recursion_limit": 12}),
                    time.monotonic() + _AGENT_TIMEOUT,
                ):
                    kind = event["event"]
                    if kind == "on_tool_start":
                        tool_name = event.get("name", "")
                        inp = event["data"].get("input") or {}
                        detail = ""
                        if isinstance(inp, dict):
                            detail = str(inp.get("query") or inp.get("section") or inp.get("topic") or "")[:120]
                        label = TOOL_LABELS.get(tool_name, tool_name.replace("_", " ").capitalize())
                        yield _sse("step", {"type": "searching", "text": f"{label}: {detail}" if detail else label})
                    elif kind == "on_chat_model_stream" and event["metadata"].get("langgraph_node") == "agent":
                        chunk = event["data"]["chunk"]
                        if getattr(chunk, "tool_call_chunks", None):
                            continue        # the arguments of a tool call, not answer text
                        token = extract_token(chunk)
                        if token:
                            answer += token
                            yield _sse("token", token)
                used_model = model_name
                sources = build_sources(answer, registry)
                break
            except Exception as exc:        # includes TimeoutError
                last_exc = exc
                logger.warning("Model %s failed: %s: %s", model_name, type(exc).__name__, str(exc)[:300])
                # Switch models only if nothing was streamed yet; otherwise the
                # user would see half of one answer joined to another.
                if idx + 1 < len(llms) and not answer and _worth_retrying(exc):
                    nxt = llms[idx + 1][0]
                    yield _sse("step", {"type": "planning", "text": f"{model_name} is busy, switching to {nxt}…"})
                    continue
                break

        if last_exc is not None:
            yield _sse("error", _friendly_error(last_exc))
        elif answer:
            cache.store(question_vec, scope, answer, sources)
            await _save_turn(app, user.user_id, paper_id, body.question, answer, sources, used_model)
        logger.log(logging.WARNING if last_exc else logging.INFO, "Answer for %s on %s: %s, %d sources, %.1fs",
                   user.username, paper_id or "library",
                   f"failed ({type(last_exc).__name__})" if last_exc else used_model, len(sources), time.monotonic() - started)
        metrics.record("ask", user_id=user.user_id, value=time.monotonic() - started,
                       detail=used_model if last_exc is None else "error")
        # Always end with "done", so the browser leaves its busy state.
        yield _sse("done", {"sources": sources, "model": used_model})

    return StreamingResponse(live_stream(), media_type="text/event-stream", headers=_SSE_HEADERS)
