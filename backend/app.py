from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import OllamaEmbeddings
from psycopg_pool import AsyncConnectionPool
from dotenv import load_dotenv
import asyncio
import logging
import os

from vector_store import create_vector_handle
from utils import Config, SemanticCache, load_config

# Load all the env's
load_dotenv()

logger = logging.getLogger(__name__)

# Set SCHOLAR_ENV=production when deployed: hides the interactive API docs.
IS_PRODUCTION = os.getenv("SCHOLAR_ENV", "").lower() == "production"

# Browsers may call the API only from these origins. Comma-separated; add your
# deployed frontend's URL (e.g. https://scholar.example.com) when you deploy.
CORS_ORIGINS = [
    o.strip()
    for o in (
        os.getenv("CORS_ORIGINS")
        or "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173"
    ).split(",")
    if o.strip()
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    embedding_model: OllamaEmbeddings = OllamaEmbeddings(model="mxbai-embed-large")
    config: Config = load_config()
    if not config.postgres_conn_string:
        logger.warning("POSTGRES_CONNECTION_STRING is not set; falling back to libpq defaults.")
    app.state.config = config
    app.state.vector_store = create_vector_handle(
        embedding_model,
        config.chroma_collection_name,
        config.chroma_persistant_dir
    )
    # Primary model answers first; if Google reports it as overloaded or
    # rate-limited, the fallback model answers instead. Override via .env.
    # Default max_retries=6 with no timeout would retry silently for minutes,
    # so keep both low and let the fallback take over quickly.
    primary_name = os.getenv("GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite")
    fallback_name = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.6-flash")
    model_names = [primary_name]
    if fallback_name and fallback_name != primary_name:
        model_names.append(fallback_name)
    app.state.llms = [
        (name, ChatGoogleGenerativeAI(model=name, max_retries=1, timeout=25))
        for name in model_names
    ]
    app.state.semantic_cache = SemanticCache(embedding_model=embedding_model, threshold=0.92)
    # At most this many PDFs are parsed and embedded at the same time.
    app.state.index_slots = asyncio.Semaphore(int(os.getenv("INDEX_CONCURRENCY") or 2))
    pg_pool: AsyncConnectionPool = AsyncConnectionPool(
        config.postgres_conn_string,
        max_size=20,
        timeout=5,
        open=False
    )
    await pg_pool.open()
    app.state.meta_db = pg_pool

    # Indexing runs inside this process, so anything still marked as in
    # progress at startup was cut off by a restart and will never finish.
    try:
        async with pg_pool.connection() as connection:
            await connection.execute(
                "UPDATE paper_store SET status = 'failed' WHERE status IN ('processing', 'queued')"
            )
    except Exception:
        logger.exception("Could not reset papers left in progress by a previous run")

    yield

    await app.state.meta_db.close()

app: FastAPI = FastAPI(
    lifespan=lifespan,
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None if IS_PRODUCTION else "/redoc",
    openapi_url=None if IS_PRODUCTION else "/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    return response

from routers.research import router as research_router
app.include_router(research_router)

# A test handler, just to test the system
@app.get("/greet")
def greetings():
    return {
        "Content": "Greetings",
        "From": "System"
    }
