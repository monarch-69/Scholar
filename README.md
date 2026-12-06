# Scholar

A web app for uploading research papers (PDFs) and asking questions about their content using an agentic AI loop. The agent retrieves passages from your indexed papers using specialized tools and streams its reasoning and answer to the UI in real time.

## What it does

- **Accounts** - sign up with a username, email and password; sessions are HttpOnly cookies. Everyone signed in shares one library
- **Upload PDFs** - accepted immediately and indexed in the background; the same PDF can't be added twice
- **Section-aware indexing** - each PDF is split at its own headings (Abstract, 3.1 Method, Results, ...), then into passages that never cross a section. The title page stays whole and the reference list is skipped
- **Ask one paper** - pick a paper and ask about it. A LangGraph ReAct agent chooses its tools:
  - `search_paper` - semantic search inside the selected paper
  - `list_sections` / `read_section` - read a whole section, for "explain the method" questions
  - `find_related_papers` - find other papers in this library on a topic
- **Find related papers** - with no paper selected, Scholar helps you find papers in this library for your topic (`find_related_papers`, `list_library`). It never searches the web
- **Numbered citations** - every passage the agent sees gets a label like `[P3]`. The answer cites the labels it used, and only those passages are shown, numbered to match. Greetings cite nothing
- **Semantic search** - search passages by meaning, across the library or in one paper, with no AI model involved
- **Streaming** - tool calls and the answer stream to the browser over SSE
- **Limits** - at most 100 people active at once (`MAX_ACTIVE_USERS`), per-user rate limits on asking, searching and uploading, and lockout after 5 wrong passwords
- **Semantic cache** - a question very close to an earlier one about the same paper (cosine similarity >= 0.92) reuses the earlier answer
- **Evaluation** - `eval/` holds a 71-question test set over 10 recent arXiv papers and a script that scores a running server (see [eval/README.md](eval/README.md))

## Stack

| Layer | Technology |
|---|---|
| Backend | Python · FastAPI · psycopg3 |
| Agent framework | LangGraph (`create_react_agent`) |
| LLM / tool orchestration | LangChain · LangChain Google GenAI |
| Vector store | ChromaDB (persisted to disk) |
| Embeddings | Ollama - `mxbai-embed-large` |
| LLM | Google Gemini: `gemini-3.5-flash-lite` answers, `gemini-3.6-flash` is the automatic fallback (override with `GEMINI_PRIMARY_MODEL` / `GEMINI_FALLBACK_MODEL`) |
| Metadata DB | PostgreSQL |
| Frontend | React · TypeScript · Vite |

## Project structure

```
backend/            FastAPI server: agent.py (prompt, tools, citations), sections.py
                    (PDF headings), security.py (passwords, sessions, limits)
frontend/           React + TypeScript frontend (Vite)
eval/               Test set, evaluation script and dataset card
```

## Prerequisites

- Python 3.11+
- Node.js and npm
- [Ollama](https://ollama.com) running locally with `mxbai-embed-large` pulled
- PostgreSQL running locally
- A Google AI API key from [aistudio.google.com](https://aistudio.google.com)

## Setup

### 1 - PostgreSQL

Create an empty database:

```sql
CREATE DATABASE research_rag;
```

The backend creates and upgrades its tables (`paper_store`, `app_users`,
`app_sessions`) on startup. The connection string is read from
`POSTGRES_CONNECTION_STRING` in `backend/.env` (see step 3).

### 2 - Ollama

```bash
ollama pull mxbai-embed-large
```

Ollama must be running (`ollama serve`) before the backend starts.

### 3 - Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Create `backend/.env`:

```env
GOOGLE_API_KEY=your_key_here
POSTGRES_CONNECTION_STRING=postgresql://<user>:<password>@localhost/research_rag

# Optional (defaults shown)
CHROMA_COLLECTION_NAME=research_papers
CHROMA_PERSISTANT_DIR=rag-store/chroma
UPLOAD_FILE_LIMIT=10            # MB, keep in step with the frontend's 10 MB check
MAX_PDF_PAGES=500               # longer PDFs are rejected
INDEX_CONCURRENCY=2             # PDFs indexed at the same time
GEMINI_PRIMARY_MODEL=gemini-3.5-flash-lite
GEMINI_FALLBACK_MODEL=gemini-3.6-flash
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
SCHOLAR_ENV=                    # set to "production" when deployed (hides /docs, Secure cookies)

# Accounts and limits (defaults shown)
MAX_ACTIVE_USERS=100            # people active in the last ACTIVE_WINDOW_MIN minutes
ACTIVE_WINDOW_MIN=15
SESSION_DAYS=7
COOKIE_SECURE=                  # true/false; defaults to true when SCHOLAR_ENV=production
TRUSTED_PROXY_HEADER=           # e.g. CF-Connecting-IP behind Cloudflare Tunnel; only trusted from 127.0.0.1
ADMIN_USERS=                    # comma-separated usernames that may remove any paper
RATE_ASK=12/60,300/86400        # count/seconds, per user
RATE_SEARCH=30/60,1000/86400
RATE_INDEX=5/3600,20/86400
RATE_LOGIN_IP=20/900            # per IP
RATE_SIGNUP_IP=5/3600
```

Run **one** server process (`--workers 1`). Rate limits, the 100-person
counter and the answer cache live in that process's memory.

**Upgrading from the old version:** papers indexed before section-aware
indexing still work, but have no section information. Remove and re-upload
them to get section citations and `read_section`. Old papers have no owner, so
only a user listed in `ADMIN_USERS` can remove them.

For tests, install the dev requirements and run pytest (needs Ollama running;
the test indexes into a temporary store, never your real one):

```bash
pip install -r requirements-dev.txt
python -m pytest
```

Start the server:

```bash
./start.sh          # development, auto-reload
./start-prod.sh     # production: one worker, bound to 127.0.0.1:8000
```

API runs at `http://localhost:8000`.

### 4 - Frontend

```bash
cd frontend
npm install
npm run dev
```

App opens at `http://localhost:5173`.

If your backend is on a different port, copy `.env.example` to `.env` and set `VITE_API_BASE`.

## Security notes

- Passwords are hashed with Argon2id. Session tokens are random; only their SHA-256 is stored.
- The session cookie is HttpOnly and SameSite=Lax (Secure in production). State-changing requests from an unknown `Origin` are rejected.
- Sign-in errors don't reveal whether an account exists. Five wrong passwords lock the account for 15 minutes.
- Uploads are checked by their bytes, size and page count. Text from papers is treated as data by the agent prompt, not as instructions.
- Questions and the passages used to answer them are sent to Google Gemini; the sign-in card says so.

## Known limitations

- The semantic cache, rate limits and capacity counter are in-memory and reset on restart.
- Grounding is enforced through prompting and citation checks; the LLM may still occasionally draw on its own knowledge.
- Heading detection uses font size, bold text and numbering. Papers with unusual layouts fall back to a single "Full text" section.
- There is no memory across questions - each question starts fresh.
