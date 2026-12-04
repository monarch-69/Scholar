from typing import List
from math import ceil
from fastapi import APIRouter, Depends, File, Form, UploadFile, Request, HTTPException
from fastapi.background import BackgroundTasks
from fastapi.responses import StreamingResponse
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.prebuilt import create_react_agent
from uuid_utils import uuid7
import asyncio
import json
import time
import uuid

from utils import (
    SemanticCache,
    make_agent_tools,
    logger,
    get_meta_db,
    indexer_bg_worker,
    AskRequest,
    _ASK_SYSTEM,
    _TOOL_LABELS,
    _extract_token,
)

router: APIRouter = APIRouter(prefix="/research")

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
}

# Hard ceiling on how long one agent run can take (seconds). Keep this BELOW
# the frontend's 90 s abort in AskPanel.tsx, so the user sees the real server
# error instead of a generic "Request timed out".
_AGENT_TIMEOUT = 35.0  # per model attempt; primary + fallback stay under 90 s

_BUSY_MSG = "The AI model is busy right now. Please try again in a minute."
_QUOTA_MSG = "The AI service has hit its usage limit. Please try again in a few minutes."
_AUTH_MSG = "The AI service rejected the API key. Check GOOGLE_API_KEY on the server."
_MODEL_GONE_MSG = "The AI model isn't available. Check GEMINI_PRIMARY_MODEL and GEMINI_FALLBACK_MODEL on the server."
_GENERIC_MSG = "Something went wrong while answering. Please try again."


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
):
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

    async with connection.cursor() as cursor:
        try:
            await cursor.execute(
                """
                INSERT INTO paper_store (
                    paper_id, paper_title, paper_summary, paper_authors, paper_size, status
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (paper_id, paper_title, paper_summary, _paper_authors, size_in_mb, "processing"),
            )
            if cursor.rowcount == 0:
                raise HTTPException(status_code=500, detail="DB insert returned 0 rows.")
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


# ── List all papers ─────────────────────────────────────────────────────────

@router.get("/papers", status_code=200)
async def list_papers(connection=Depends(get_meta_db)):
    async with connection.cursor() as cursor:
        await cursor.execute(
            """
            SELECT paper_id, paper_title, paper_summary, paper_authors, status, paper_chunks_created
            FROM paper_store
            ORDER BY paper_id DESC
            """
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
        }
        for row in rows
    ]


# ── Per-paper status ────────────────────────────────────────────────────────

@router.get("/{paper_id}/status", status_code=200)
async def get_paper_status(paper_id: str, connection=Depends(get_meta_db)):
    # paper_id is a UUID column; anything else would make Postgres raise.
    try:
        uuid.UUID(paper_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Paper not found.")

    async with connection.cursor() as cursor:
        await cursor.execute(
            "SELECT status, paper_chunks_created FROM paper_store WHERE paper_id = %s",
            (paper_id,),
        )
        res = await cursor.fetchone()

    if res is None:
        raise HTTPException(status_code=404, detail="Paper not found.")

    return {"paper_id": paper_id, "status": res[0], "chunks": res[1], "error": None}


# ── Ask (ReAct agent + SSE streaming + semantic cache) ──────────────────────

@router.post("/ask")
async def ask_papers(request: Request, body: AskRequest):
    if not body.question.strip():
        raise HTTPException(status_code=422, detail="question must not be empty.")

    llms           = request.app.state.llms
    vector_store   = request.app.state.vector_store
    cache: SemanticCache = request.app.state.semantic_cache
    paper_ids_set  = frozenset(body.paper_ids)

    # ── Semantic cache check ─────────────────────────────────────────────────
    # This is also the first call to the embedding model, so if Ollama is
    # down, say so plainly instead of failing with a bare 500.
    try:
        cached_answer, cached_sources, question_emb = await asyncio.to_thread(
            cache.lookup, body.question, paper_ids_set
        )
    except Exception:
        logger.exception("Embedding model unavailable")
        raise HTTPException(
            status_code=503,
            detail="The search service is unavailable right now. Please try again in a minute.",
        )

    if cached_answer is not None:
        async def _cached_stream():
            yield f"event: token\ndata: {json.dumps(cached_answer)}\n\n"
            yield f"event: done\ndata: {json.dumps({'sources': cached_sources})}\n\n"

        return StreamingResponse(_cached_stream(), media_type="text/event-stream", headers=_SSE_HEADERS)

    # ── Build per-request tools + agent ─────────────────────────────────────
    tools, retrieved_docs = make_agent_tools(vector_store, body.paper_ids)

    async def _live_stream():
        sources_to_send: list = []
        full_answer = ""
        used_model: str | None = None
        last_exc: BaseException | None = None

        yield f"event: step\ndata: {json.dumps({'type': 'planning', 'text': 'Analyzing question…'})}\n\n"

        messages = [
            SystemMessage(content=_ASK_SYSTEM),
            HumanMessage(content=body.question),
        ]

        for idx, (model_name, llm) in enumerate(llms):
            agent = create_react_agent(llm, tools)
            deadline = time.monotonic() + _AGENT_TIMEOUT
            full_answer = ""
            retrieved_docs.clear()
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
                        tool_name  = event.get("name", "")
                        inp        = event["data"].get("input", {})
                        query_text = (
                            inp.get("query") or inp.get("aspect") or
                            inp.get("field") or inp.get("topic") or ""
                        )
                        label = _TOOL_LABELS.get(tool_name, tool_name.replace("_", " ").title())
                        step_text = f"{label}: {query_text}" if query_text else label
                        yield f"event: step\ndata: {json.dumps({'type': 'searching', 'text': step_text})}\n\n"

                    # ── LLM token from the agent node → stream to client ─────
                    elif kind == "on_chat_model_stream":
                        if event["metadata"].get("langgraph_node") != "agent":
                            continue
                        chunk = event["data"]["chunk"]
                        # Skip chunks that are part of a tool call (JSON arguments)
                        if getattr(chunk, "tool_call_chunks", None):
                            continue
                        token = _extract_token(chunk)
                        if token:
                            full_answer += token
                            yield f"event: token\ndata: {json.dumps(token)}\n\n"

                used_model = model_name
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
                    yield f"event: step\ndata: {json.dumps({'type': 'planning', 'text': f'{model_name} is busy, switching to {nxt}…'})}\n\n"
                    continue
                break

        if last_exc is not None:
            yield f"event: error\ndata: {json.dumps(_friendly_error(last_exc))}\n\n"
        else:
            # ── Build sources: one entry per unique paper retrieved ─────────
            seen_papers: dict = {}
            for doc in retrieved_docs:
                pid = doc.metadata.get("id", "")
                if pid and pid not in seen_papers:
                    seen_papers[pid] = {
                        "paper_id": pid,
                        "paper_name": doc.metadata.get("name", "Unknown"),
                        "excerpt": doc.page_content[:500],
                        "section": None,
                    }
            sources_to_send = list(seen_papers.values())
            if full_answer:
                cache.store(question_emb, paper_ids_set, full_answer, sources_to_send)

        # Always send done so the client clears its busy state
        yield f"event: done\ndata: {json.dumps({'sources': sources_to_send, 'model': used_model})}\n\n"

    return StreamingResponse(_live_stream(), media_type="text/event-stream", headers=_SSE_HEADERS)
