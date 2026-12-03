from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.requests import Request
from fastapi.middleware.cors import CORSMiddleware
from langchain_chroma import Chroma
from langchain_core.vectorstores import VectorStore
from langchain_core.embeddings import Embeddings
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import OllamaEmbeddings
from psycopg_pool import AsyncConnectionPool
from dotenv import load_dotenv
import os

from vector_store import create_vector_handle
from utils import Config, SemanticCache, load_config

# Load all the env's
load_dotenv()

@asynccontextmanager
async def lifespan(app: FastAPI):
    embedding_model: OllamaEmbeddings = OllamaEmbeddings(model="mxbai-embed-large")
    config: Config = load_config()
    app.state.config = config
    app.state.embedding_model = embedding_model
    app.state.vector_store = create_vector_handle(
        embedding_model,
        config.chroma_collection_name,
        config.chroma_persistant_dir
    )
    # Primary model answers first; if Google reports it as overloaded or
    # rate-limited, the fallback model answers instead. Override via .env.
    # Default max_retries=6 with no timeout would retry silently for minutes,
    # so keep both low and let the fallback take over quickly.
    primary_name = os.getenv("GEMINI_PRIMARY_MODEL", "gemini-2.5-flash")
    fallback_name = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.6-flash")
    model_names = [primary_name]
    if fallback_name and fallback_name != primary_name:
        model_names.append(fallback_name)
    app.state.llms = [
        (name, ChatGoogleGenerativeAI(model=name, max_retries=1, timeout=25))
        for name in model_names
    ]
    app.state.llm = app.state.llms[0][1]
    app.state.semantic_cache = SemanticCache(embedding_model=embedding_model, threshold=0.92)
    pg_pool: AsyncConnectionPool = AsyncConnectionPool(
        config.postgres_conn_string,
        max_size=20,
        timeout=5,
        open=False
    )
    await pg_pool.open()
    app.state.meta_db = pg_pool

    yield

    await app.state.meta_db.close()

app: FastAPI = FastAPI(lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

from routers.research import router as research_router
app.include_router(research_router)

# A test handler, just to test the system
@app.get("/")
def greetings():
    return {
        "Content": "Greetings",
        "From": "System"
    }
