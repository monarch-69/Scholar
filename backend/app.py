"""Scholar's API server."""
import asyncio
import logging
import logging.handlers
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import OllamaEmbeddings
from starlette.exceptions import HTTPException as StarletteHTTPException

import env  # noqa: F401  (loads .env first)
import mailer
from db import create_pool, migrate
from metrics import Metrics
from routers.auth import router as auth_router
from routers.library import router as library_router
from routers.metrics import router as metrics_router
from routers.research import router as research_router
from security import current_user, set_session_cookie
from utils import CatalogCache, SemanticCache, load_config
from vector_store import create_vector_handle

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# Also to a file, so nothing is lost when the terminal closes: 10 files of 10 MB.
_LOG_FILE = Path(os.getenv("LOG_FILE") or Path(__file__).resolve().parent / "logs" / "scholar.log")
_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
_file_log = logging.handlers.RotatingFileHandler(_LOG_FILE, maxBytes=10 * 1024 * 1024, backupCount=10, encoding="utf-8")
_file_log.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
logging.getLogger().addHandler(_file_log)
logging.getLogger("uvicorn.error").addHandler(_file_log)    # server start/stop and bad HTTP requests
logger = logging.getLogger("scholar")
access_log = logging.getLogger("scholar.access")
# These log every HTTP call (each embedding request to Ollama, for one).
for noisy in ("httpx", "httpcore", "chromadb"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

IS_PRODUCTION = os.getenv("SCHOLAR_ENV", "").lower() == "production"

# Origins (besides this server itself) whose pages may call the API with the
# session cookie. Comma-separated.
# The local dev servers are allowed only outside production.
_DEV_ORIGINS = "" if IS_PRODUCTION else "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173"
CORS_ORIGINS = [o.strip() for o in (os.getenv("CORS_ORIGINS") or _DEV_ORIGINS).split(",") if o.strip()]

# The built frontend. In production the API serves it too, so the site and
# the API share one origin and one set of security headers.
FRONTEND_DIST = Path(os.getenv("FRONTEND_DIST") or Path(__file__).resolve().parent.parent / "frontend" / "dist")


def _warn_about_setup(config) -> None:
    if not config.postgres_conn_string:
        logger.warning("POSTGRES_CONNECTION_STRING is not set; using libpq defaults.")
    if IS_PRODUCTION and not os.getenv("TRUSTED_PROXY_HEADER"):
        logger.warning(
            "TRUSTED_PROXY_HEADER is not set. Behind a proxy or tunnel every visitor looks the same, "
            "so they share sign-in rate limits. Set it to CF-Connecting-IP for Cloudflare Tunnel."
        )
    if IS_PRODUCTION and not mailer.enabled():
        logger.warning("Email is off (set SMTP_HOST, MAIL_FROM, PUBLIC_URL): no password reset, no email confirmation.")
    if IS_PRODUCTION and not os.getenv("ADMIN_USERS"):
        logger.warning("ADMIN_USERS is not set, so nobody can see the metrics page.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    config = load_config()
    _warn_about_setup(config)
    app.state.config = config

    embedding_model = OllamaEmbeddings(model="mxbai-embed-large")
    app.state.vector_store = create_vector_handle(
        embedding_model, config.chroma_collection_name, config.chroma_persistant_dir
    )
    # The primary model answers first. If Google says it is busy or over its
    # limit, the fallback answers instead. Retries are kept low and calls get
    # a timeout, because the defaults retry quietly for minutes.
    primary = os.getenv("GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite")
    fallback = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.6-flash")
    names = [primary] + ([fallback] if fallback and fallback != primary else [])
    app.state.llms = [(n, ChatGoogleGenerativeAI(model=n, max_retries=1, timeout=25)) for n in names]
    app.state.semantic_cache = SemanticCache(embedding_model=embedding_model, threshold=0.92)
    app.state.catalog = CatalogCache()
    # How many PDFs may be parsed and embedded at the same time.
    app.state.index_slots = asyncio.Semaphore(int(os.getenv("INDEX_CONCURRENCY") or 2))

    pool = create_pool(config.postgres_conn_string)
    await pool.open()
    app.state.meta_db = pool
    await migrate(pool)

    # Indexing runs inside this process, so a paper still marked as indexing
    # at startup was cut off by a restart and will never finish.
    try:
        async with pool.connection() as connection:
            await connection.execute(
                "UPDATE paper_store SET status = 'failed', "
                "error = 'Indexing was interrupted by a server restart. Upload it again.' "
                "WHERE status IN ('processing', 'queued')"
            )
            await connection.execute("DELETE FROM app_sessions WHERE expires_at < now()")
    except Exception:
        logger.exception("Could not tidy up after the previous run")

    app.state.metrics = Metrics(pool)
    await app.state.metrics.start()

    yield

    await app.state.metrics.stop()
    await pool.close()


app = FastAPI(
    lifespan=lifespan,
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None,
    openapi_url=None if IS_PRODUCTION else "/openapi.json",
)

_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_JSON_BODY_LIMIT = 64 * 1024
_UPLOAD_PATH = "/research/index"

# The site's content security policy. Everything comes from this server; the
# only outside link is the GitHub feedback page, opened in a new tab.
_PAGE_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
_API_CSP = "default-src 'none'; frame-ancestors 'none'"


def _upload_limit() -> int:
    return int(os.getenv("UPLOAD_FILE_LIMIT") or 10) * 1024 * 1024 + 64 * 1024


class _TooLarge(Exception):
    pass


class BodySizeLimit:
    """Refuses request bodies over the limit while they are still arriving.

    FastAPI reads the whole upload before any route code runs, so without
    this anyone could make the server store a body of any size.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = _upload_limit() if scope["path"] == _UPLOAD_PATH else _JSON_BODY_LIMIT
        declared = dict(scope["headers"]).get(b"content-length")
        if declared is not None and declared.isdigit() and int(declared) > limit:
            logger.warning("Refused a %s-byte body for %s", declared.decode(), scope["path"])
            return await self._reject(send)

        received = 0
        started = False

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _TooLarge
            return message

        async def tracking_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _TooLarge:
            logger.warning("Cut off a body over %d bytes for %s", limit, scope["path"])
            if not started:
                await self._reject(send)

    @staticmethod
    async def _reject(send):
        response = JSONResponse({"detail": "The request is too large."}, status_code=413)
        await response({"type": "http"}, None, send)


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    # The session is a cookie, so a page on another site could try to send
    # requests with it (CSRF). SameSite=Lax stops most of that; this also
    # refuses any state-changing request whose Origin isn't one we know.
    if request.method in _UNSAFE_METHODS:
        origin = request.headers.get("origin")
        same_site = origin is not None and urlsplit(origin).netloc == request.headers.get("host")
        if origin is not None and origin not in CORS_ORIGINS and not same_site:
            logger.warning("Blocked %s %r from origin %r", request.method, request.url.path, origin)
            return JSONResponse({"detail": "Request blocked: unknown origin."}, status_code=403)

    started = time.monotonic()
    try:
        response = await call_next(request)
    except _TooLarge:
        raise                   # BodySizeLimit logs and answers it
    except Exception:
        logger.exception("%s %r crashed", request.method, request.url.path)
        raise
    # One line per request, with no IP. Paths are repr()'d so a crafted URL can't fake log lines.
    user = getattr(request.state, "user", None)
    level = logging.ERROR if response.status_code >= 500 else logging.WARNING if response.status_code >= 400 else logging.INFO
    access_log.log(level, "%s %r %d %dms user=%s", request.method, request.url.path, response.status_code,
                   (time.monotonic() - started) * 1000, user.username if user else "-")

    renew = getattr(request.state, "renew_session", None)
    if renew:
        set_session_cookie(response, renew)
    # A 304 has no content type; the browser merges its headers into the
    # cached page, so the API's CSP here would blank the page on reload.
    if response.status_code == 304:
        return response

    is_api = not response.headers.get("content-type", "").startswith("text/html")
    h = response.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    if is_api:
        h.setdefault("Cache-Control", "no-store")
    if IS_PRODUCTION:
        h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        h.setdefault("Content-Security-Policy", _API_CSP if is_api else _PAGE_CSP)
    return response


# Order matters: the last one added runs first. CORS answers preflight
# requests before anything else, then the size limit, then the middleware above.
app.add_middleware(BodySizeLimit)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
)

app.include_router(auth_router)
app.include_router(library_router)
app.include_router(metrics_router)
app.include_router(research_router, dependencies=[Depends(current_user)])


@app.get("/greet")
def greetings() -> dict:
    """A quick check that the server is up."""
    return {"Content": "Greetings", "From": "System"}


# Pages of the single-page app; they have no file of their own.
_PAGES = {"signin", "ask", "papers", "metrics", "reset", "verify"}


class SiteFiles(StaticFiles):
    """The built site. /signin and /ask get index.html and the app shows
    the right page; any other missing path is a 404."""

    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404 or path.strip("/") not in _PAGES:
                raise
            return await super().get_response("index.html", scope)


if IS_PRODUCTION and (FRONTEND_DIST / "index.html").is_file():
    app.mount("/", SiteFiles(directory=FRONTEND_DIST, html=True), name="frontend")
elif IS_PRODUCTION:
    logger.warning("No built frontend at %s; serving the API only.", FRONTEND_DIST)
