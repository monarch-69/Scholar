"""Papers: upload, list, status, remove, semantic search, and questions.

Every route here needs a signed-in user (see app.py). The library is shared:
everyone sees papers that finished indexing, and only the uploader (or an
admin) can remove one.
"""
from typing import List
from math import ceil
from fastapi import APIRouter, Depends, File, Form, UploadFile, Request, HTTPException
from fastapi.background import BackgroundTasks
from fastapi.responses import Response, StreamingResponse
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.prebuilt import create_react_agent
from uuid_utils import uuid7
import asyncio
import hashlib
import json
import time
import uuid

from agent import (
    TOOL_LABELS,
    PaperInfo,
    PassageRegistry,
    build_sources,
    extract_token,
    make_tools,
    system_prompt,
)
from security import User, current_user, is_admin, limiter
from utils import (
    LIBRARY_SCOPE,
    AskRequest,
    SearchRequest,
    SemanticCache,
    get_meta_db,
    indexer_bg_worker,
    logger,
)
from vector_store import delete_paper, passage_text

router: APIRouter = APIRouter(prefix="/research")

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
}

# Hard ceiling on how long one agent run can take (seconds). Keep this BELOW
# the frontend's 90 s abort in AskPanel.tsx, so the user sees the real server
# error instead of a generic "Request timed out".
_AGENT_TIMEOUT = 35.0  # per model attempt; primary + fallback stay under 90 s

_CATALOG_LIMIT = 500

_BUSY_MSG = "The AI model is busy right now. Please try again in a minute."
_QUOTA_MSG = "The AI service has hit its usage limit. Please try again in a few minutes."
_AUTH_MSG = "The AI service rejected the API key. Check GOOGLE_API_KEY on the server."
_MODEL_GONE_MSG = "The AI model isn't available. Check GEMINI_PRIMARY_MODEL and GEMINI_FALLBACK_MODEL on the server."
_GENERIC_MSG = "Something went wrong while answering. Please try again."
_SEARCH_DOWN_MSG = "The search service is unavailable right now. Please try again in a minute."


def _is_overloaded(exc: BaseException) -> bool:
    """True for errors where trying another model can help: 503 / 429 /
    timeout, and 404 when Google has retired or withdrawn the model."""
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return True
    text = f"{type(exc).__name__} {exc}".lower()
    return any(k in text for k in (
        "503", "unavailable", "high demand", "overloaded",
        "429", "resource_exhausted", "quota", "rate limit", "timed out", "timeout",
        "404", "not_found", "not found", "no longer available",
    ))


def _friendly_error(exc: BaseException) -> str:
    """Map raw Google/LangChain errors to a message that is safe to show."""
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return _BUSY_MSG
    text = f"{type(exc).__name__} {exc}".lower()
    if any(k in text for k in ("503", "unavailable", "high demand", "overloaded", "timed out", "timeout")):
        return _BUSY_MSG
    if any(k in text for k in ("429", "resource_exhausted", "quota", "rate limit")):
        return _QUOTA_MSG
    if any(k in text for k in ("api key", "api_key", "401", "403", "permission_denied", "unauthenticated")):
        return _AUTH_MSG
    if any(k in text for k in ("404", "not_found", "not found", "no longer available")):
        return _MODEL_GONE_MSG
    return _GENERIC_MSG


async def _with_deadline(source, deadline: float):
    """Yield events from `source`, raising TimeoutError once `deadline` passes.

    The old check only ran when an event arrived, so if the LLM call hung
    (Gemini quota / retries / network) no event came and the check never ran.
    """
    it = source.__aiter__()
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise asyncio.TimeoutError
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
        raise HTTPException(status_code=404, detail="Paper not found.")


async def _catalog(connection) -> List[PaperInfo]:
    """Papers that finished indexing, newest first."""
    async with connection.cursor() as cursor:
        await cursor.execute(
            """
            SELECT paper_id, paper_title, paper_authors, paper_summary
            FROM paper_store
            WHERE status = 'done'
            ORDER BY paper_id DESC
            LIMIT %s
            """,
            (_CATALOG_LIMIT,),
        )
        rows = await cursor.fetchall()
    return [
        PaperInfo(
            paper_id=str(r[0]),
            title=r[1] or "Untitled",
            authors=", ".join(r[2]) if r[2] else None,
            summary=r[3],
        )
        for r in rows
    ]


async def _paper_state(connection, paper_id: str):
    async with connection.cursor() as cursor:
        await cursor.execute(
            "SELECT status, paper_chunks_created, error, uploaded_by FROM paper_store WHERE paper_id = %s",
            (paper_id,),
        )
        return await cursor.fetchone()


def _pick_paper(catalog: List[PaperInfo], paper_id: str, state) -> PaperInfo:
    """The selected paper, or a clear error when it can't be used yet."""
    if state is None:
        raise HTTPException(status_code=404, detail="Paper not found.")
    if state[0] != "done":
        raise HTTPException(status_code=409, detail="That paper isn't ready yet. Wait for indexing to finish.")
    for p in catalog:
        if p.paper_id == paper_id:
            return p
    raise HTTPException(status_code=404, detail="Paper not found.")


# ── Which models answer questions ───────────────────────────────────────────

@router.get("/models")
async def list_models(request: Request):
    names = [name for name, _ in request.app.state.llms]
    return {
        "primary": names[0],
        "fallback": names[1] if len(names) > 1 else None,
    }


# ── Upload & index ─────────────────────────────────────────────────────────

@router.post("/index", status_code=202)
async def index_research_paper(
    request: Request,
    bg_worker: BackgroundTasks,
    paper_title: str = Form(..., min_length=1, max_length=300),
    paper_summary: str | None = Form(None, max_length=2000),
    paper_authors: str | None = Form(None, max_length=1000),
    file: UploadFile = File(...),
    connection=Depends(get_meta_db),
    user: User = Depends(current_user),
):
    limiter.check("index", user.user_id)
    limit_mb: int = request.app.state.config.upload_file_limit
    size_bytes: int = file.size or 0

    if size_bytes <= 0 or size_bytes > limit_mb * 1024 * 1024:
        raise HTTPException(
            status_code=422,
            detail=f"The PDF must be larger than 0 and at most {limit_mb} MB.",
        )

    file_content: bytes = await file.read()
    # Check the bytes, not the file name or the browser's content type:
    # every PDF starts with "%PDF-" (allowing a little leading junk).
    if b"%PDF-" not in file_content[:1024]:
        raise HTTPException(status_code=422, detail="That file isn't a PDF.")

    paper_title = paper_title.strip()
    if not paper_title:
        raise HTTPException(status_code=422, detail="paper_title must not be empty.")
    size_in_mb: int = ceil(size_bytes / 1024 / 1024)
    paper_id: str = str(uuid7())
    _paper_authors: List[str] | None = [
        a.strip() for a in (paper_authors or "").split(",") if a.strip()
    ] or None
    paper_summary = (paper_summary or "").strip() or None
    digest = hashlib.sha256(file_content).hexdigest()

    async with connection.cursor() as cursor:
        # The same file twice would only add duplicate passages.
        await cursor.execute(
            "SELECT 1 FROM paper_store WHERE content_sha256 = %s AND status IN ('done', 'processing') LIMIT 1",
            (digest,),
        )
        if await cursor.fetchone():
            raise HTTPException(status_code=409, detail="This PDF is already in the library.")
        try:
            await cursor.execute(
                """
                INSERT INTO paper_store (
                    paper_id, paper_title, paper_summary, paper_authors, paper_size,
                    status, uploaded_by, content_sha256
                )
                VALUES (%s, %s, %s, %s, %s, 'processing', %s, %s)
                """,
                (paper_id, paper_title, paper_summary, _paper_authors, size_in_mb, user.user_id, digest),
            )
            if cursor.rowcount == 0:
                raise HTTPException(status_code=500, detail="Could not save the paper. Please try again.")
        except HTTPException:
            raise
        except Exception:
            # Details go to the server log only; they can reveal schema and
            # connection information.
            logger.exception("Could not record paper %s", paper_id)
            raise HTTPException(status_code=500, detail="Could not save the paper. Please try again.")

    await connection.commit()
    bg_worker.add_task(indexer_bg_worker, request.app, paper_id, paper_title, file_content)
    return {"paper_id": paper_id, "status": "processing"}


# ── List papers ─────────────────────────────────────────────────────────────

@router.get("/papers", status_code=200)
async def list_papers(connection=Depends(get_meta_db), user: User = Depends(current_user)):
    # Everyone sees finished papers; uploads still in progress or failed are
    # shown only to the person who uploaded them.
    admin = is_admin(user)
    async with connection.cursor() as cursor:
        await cursor.execute(
            """
            SELECT paper_id, paper_title, paper_summary, paper_authors, status,
                   paper_chunks_created, error, uploaded_by
            FROM paper_store
            WHERE status = 'done' OR uploaded_by = %s
            ORDER BY paper_id DESC
            LIMIT %s
            """,
            (user.user_id, _CATALOG_LIMIT),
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
        }
        for row in rows
    ]


# ── Per-paper status ────────────────────────────────────────────────────────

@router.get("/{paper_id}/status", status_code=200)
async def get_paper_status(paper_id: str, connection=Depends(get_meta_db), user: User = Depends(current_user)):
    paper_id = _check_uuid(paper_id)
    res = await _paper_state(connection, paper_id)
    # Someone else's unfinished upload is treated as not found.
    if res is None or (res[0] != "done" and (res[3] is None or str(res[3]) != user.user_id)):
        raise HTTPException(status_code=404, detail="Paper not found.")
    return {"paper_id": paper_id, "status": res[0], "chunks": res[1], "error": res[2]}


# ── Remove a paper ──────────────────────────────────────────────────────────

@router.delete("/{paper_id}", status_code=204)
async def remove_paper(
    request: Request,
    paper_id: str,
    connection=Depends(get_meta_db),
    user: User = Depends(current_user),
):
    paper_id = _check_uuid(paper_id)
    res = await _paper_state(connection, paper_id)
    mine = res is not None and res[3] is not None and str(res[3]) == user.user_id
    if res is None or (res[0] != "done" and not mine and not is_admin(user)):
        raise HTTPException(status_code=404, detail="Paper not found.")
    if not (mine or is_admin(user)):
        raise HTTPException(status_code=403, detail="Only the person who uploaded this paper can remove it.")
    if res[0] == "processing":
        # The indexer would add passages back after we delete them.
        raise HTTPException(status_code=409, detail="Wait for indexing to finish, then remove it.")

    try:
        await asyncio.to_thread(delete_paper, request.app.state.vector_store, paper_id)
    except Exception:
        logger.exception("Could not delete passages of paper %s", paper_id)
        raise HTTPException(status_code=503, detail=_SEARCH_DOWN_MSG)
    await connection.execute("DELETE FROM paper_store WHERE paper_id = %s", (paper_id,))
    await connection.commit()

    cache: SemanticCache = request.app.state.semantic_cache
    cache.invalidate(frozenset({paper_id}))
    cache.invalidate(LIBRARY_SCOPE)
    return Response(status_code=204)


# ── Semantic search (no AI model involved) ──────────────────────────────────

@router.post("/search")
async def semantic_search(
    request: Request,
    body: SearchRequest,
    connection=Depends(get_meta_db),
    user: User = Depends(current_user),
):
    limiter.check("search", user.user_id)
    query = body.query.strip()
    if not query:
        raise HTTPException(status_code=422, detail="query must not be empty.")

    catalog = await _catalog(connection)
    known = {p.paper_id for p in catalog}
    search_filter = None
    if body.paper_id is not None:
        pid = _check_uuid(body.paper_id)
        _pick_paper(catalog, pid, await _paper_state(connection, pid))
        search_filter = {"id": pid}

    vector_store = request.app.state.vector_store
    try:
        hits = await asyncio.to_thread(
            vector_store.similarity_search_with_score, query, k=body.k * 2, filter=search_filter
        )
    except Exception:
        logger.exception("Semantic search failed")
        raise HTTPException(status_code=503, detail=_SEARCH_DOWN_MSG)

    results = []
    for doc, distance in hits:
        m = doc.metadata
        if m.get("id") not in known:
            continue                    # removed or unfinished papers
        # Chroma's default distance is squared L2. For unit-length embeddings
        # that equals 2 - 2·cos, so this recovers cosine similarity.
        score = max(0.0, min(1.0, 1.0 - float(distance) / 2.0))
        results.append({
            "paper_id": m.get("id"),
            "paper_name": m.get("name", "Unknown"),
            "section": m.get("section_path") or m.get("section"),
            "page": m.get("page"),
            "excerpt": passage_text(doc),
            "score": round(score, 4),
        })
        if len(results) >= body.k:
            break
    return {"query": query, "results": results}


# ── Ask (ReAct agent + SSE streaming + semantic cache) ──────────────────────

@router.post("/ask")
async def ask_papers(
    request: Request,
    body: AskRequest,
    user: User = Depends(current_user),
):
    if not body.question.strip():
        raise HTTPException(status_code=422, detail="question must not be empty.")
    limiter.check("ask", user.user_id)

    # A short-lived connection: a dependency would hold it for the whole
    # answer stream, and the pool is shared by everyone.
    paper: PaperInfo | None = None
    async with request.app.state.meta_db.connection() as connection:
        catalog = await _catalog(connection)
        if body.paper_id is not None:
            pid = _check_uuid(body.paper_id)
            paper = _pick_paper(catalog, pid, await _paper_state(connection, pid))

    llms           = request.app.state.llms
    vector_store   = request.app.state.vector_store
    cache: SemanticCache = request.app.state.semantic_cache
    scope          = frozenset({paper.paper_id}) if paper else LIBRARY_SCOPE

    # ── Semantic cache check ─────────────────────────────────────────────────
    # This is also the first call to the embedding model, so if Ollama is
    # down, say so plainly instead of failing with a bare 500.
    try:
        cached_answer, cached_sources, question_emb = await asyncio.to_thread(
            cache.lookup, body.question, scope
        )
    except Exception:
        logger.exception("Embedding model unavailable")
        raise HTTPException(status_code=503, detail=_SEARCH_DOWN_MSG)

    if cached_answer is not None:
        async def _cached_stream():
            yield _sse("token", cached_answer)
            yield _sse("done", {"sources": cached_sources, "model": "cache"})

        return StreamingResponse(_cached_stream(), media_type="text/event-stream", headers=_SSE_HEADERS)

    prompt = system_prompt(paper, len(catalog))

    async def _live_stream():
        sources_to_send: list = []
        full_answer = ""
        used_model: str | None = None
        last_exc: BaseException | None = None

        yield _sse("step", {"type": "planning", "text": "Reading the question…"})

        messages = [SystemMessage(content=prompt), HumanMessage(content=body.question)]

        for idx, (model_name, llm) in enumerate(llms):
            # Fresh labels per attempt, so a retry can't cite a passage the
            # failed attempt saw but this one didn't.
            registry = PassageRegistry()
            agent = create_react_agent(llm, make_tools(vector_store, paper, catalog, registry))
            deadline = time.monotonic() + _AGENT_TIMEOUT
            full_answer = ""
            last_exc = None

            try:
                async for event in _with_deadline(
                    agent.astream_events(
                        {"messages": messages},
                        version="v2",
                        config={"recursion_limit": 12},
                    ),
                    deadline,
                ):
                    kind = event["event"]

                    # ── Tool started → show a step in the UI ────────────────
                    if kind == "on_tool_start":
                        tool_name = event.get("name", "")
                        inp = event["data"].get("input", {}) or {}
                        detail = ""
                        if isinstance(inp, dict):
                            detail = str(inp.get("query") or inp.get("section") or inp.get("topic") or "")[:120]
                        label = TOOL_LABELS.get(tool_name, tool_name.replace("_", " ").capitalize())
                        step_text = f"{label}: {detail}" if detail else label
                        yield _sse("step", {"type": "searching", "text": step_text})

                    # ── LLM token from the agent node → stream to client ─────
                    elif kind == "on_chat_model_stream":
                        if event["metadata"].get("langgraph_node") != "agent":
                            continue
                        chunk = event["data"]["chunk"]
                        # Skip chunks that are part of a tool call (JSON arguments)
                        if getattr(chunk, "tool_call_chunks", None):
                            continue
                        token = extract_token(chunk)
                        if token:
                            full_answer += token
                            yield _sse("token", token)

                used_model = model_name
                sources_to_send = build_sources(full_answer, registry)
                break  # success

            except Exception as exc:  # includes asyncio.TimeoutError
                last_exc = exc
                logger.warning("Model %s failed: %s: %s",
                               model_name, type(exc).__name__, str(exc)[:300])
                has_next = idx + 1 < len(llms)
                # Switch models only if nothing was streamed yet, otherwise the
                # user would see half of one answer glued to another.
                if has_next and not full_answer and _is_overloaded(exc):
                    nxt = llms[idx + 1][0]
                    yield _sse("step", {"type": "planning", "text": f"{model_name} is busy, switching to {nxt}…"})
                    continue
                break

        if last_exc is not None:
            yield _sse("error", _friendly_error(last_exc))
        elif full_answer:
            cache.store(question_emb, scope, full_answer, sources_to_send)

        # Always send done so the client clears its busy state
        yield _sse("done", {"sources": sources_to_send, "model": used_model})

    return StreamingResponse(_live_stream(), media_type="text/event-stream", headers=_SSE_HEADERS)
