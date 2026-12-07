# Scholar

A web app for uploading research papers (PDFs) and asking questions about their content using an agentic AI loop. The agent retrieves passages from your indexed papers using specialized tools and streams its reasoning and answer to the UI in real time.

## What it does

- **Public library** - anyone can browse the papers as cards (title, authors, summary). Asking needs an account: clicking a paper sends visitors to the sign-in page and back to that paper afterwards
- **Accounts** - sign up with a username, email and password on `/signin`; sessions are HttpOnly cookies. Everyone signed in shares one library
- **Dashboard** - once signed in, a floating sidebar (collapsible to icons) replaces the landing page: Library (browse, find papers for a topic, semantic search), Ask, Your papers (upload, plus everything you uploaded) and, for admins, Metrics
- **Saved conversations** - each person's questions and answers are kept per paper (and for library mode), so they are there when you come back. Only the owner can see or clear them; the newest 50 per paper are kept, and they go when the paper or the account is removed
- **Upload PDFs** - accepted immediately and indexed in the background; the same PDF can't be added twice
- **Suggested summaries** - upload without a summary and Scholar writes one from the abstract. You check it, edit it if needed and accept it; only then does the paper join the library
- **Section-aware indexing** - each PDF is split at its own headings (Abstract, 3.1 Method, Results, ...), then into passages that never cross a section. The title page stays whole and the reference list is skipped
- **Ask one paper** - pick a paper and ask about it. A LangGraph ReAct agent chooses its tools:
  - `search_paper` - semantic search inside the selected paper
  - `list_sections` / `read_section` - read a whole section, for "explain the method" questions
  - `find_related_papers` - find other papers in this library on a topic
- **Find related papers** - with no paper selected, Scholar helps you find papers in this library for your topic (`find_related_papers`, `list_library`). It never searches the web
- **Numbered citations** - every passage the agent sees gets a label like `[P3]`. The answer cites the labels it used, and only those passages are shown, numbered to match. Passages from the same section of a paper (3.1 and 3.2 both count as section 3) are shown together as one reference. Greetings cite nothing
- **Semantic search** - search passages by meaning, across the library or in one paper, with no AI model involved
- **Streaming** - tool calls and the answer stream to the browser over SSE
- **Limits** - at most 100 people active at once (`MAX_ACTIVE_USERS`), per-user rate limits on asking, searching and uploading, and lockout after 5 wrong passwords
- **Usage metrics** - page views, sign-ups, questions, answer times and errors, on a page only admins see. No IP addresses, cookies or visitor ids (see below)
- **Email** - new accounts confirm their address, and a forgotten password can be reset by email. Works with any SMTP provider; off until set up (see "Email")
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
| Metadata DB | PostgreSQL (local, or hosted on Supabase) |
| Frontend | React · TypeScript · Vite |

## Project structure

```
backend/            FastAPI server: agent.py (prompt, tools, citations), sections.py
                    (PDF headings), security.py (passwords, sessions, limits),
                    metrics.py (usage numbers), db.py (pool and tables)
frontend/           React + TypeScript frontend (Vite)
eval/               Test set, evaluation script and dataset card
```

## Prerequisites

- Python 3.11+
- Node.js and npm
- [Ollama](https://ollama.com) running locally with `mxbai-embed-large` pulled
- PostgreSQL, running locally or on Supabase
- A Google AI API key from [aistudio.google.com](https://aistudio.google.com)

## Setup

### 1 - PostgreSQL

Create an empty database:

```sql
CREATE DATABASE research_rag;
```

The backend creates and upgrades its tables on startup. The connection string
is read from `POSTGRES_CONNECTION_STRING` in `backend/.env` (see step 3).

#### Using Supabase instead

Supabase gives you a hosted Postgres, and the free plan is enough to start.
Know its limits: free projects pause after a week with no activity, the
database is capped at 500 MB, and there are no automatic backups. Take your own
backups (`pg_dump`) if the data matters, or move to the Pro plan for a site
with real users.

1. Create a project, open **Connect**, and copy the **Session pooler**
   connection string (port 5432). It works over IPv4; the direct connection
   needs IPv6 on the free plan.
2. Put it in `backend/.env`, with `sslmode=require`:

   ```env
   POSTGRES_CONNECTION_STRING=postgresql://postgres.<project>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require
   PG_POOL_MAX=10
   ```

   The transaction pooler (port 6543) also works. Prepared statements are
   switched off for it automatically.
3. Start the backend. It creates the tables and turns on row level security
   for them, which keeps Supabase's public Data API from reading them (the
   app itself connects as their owner, so it isn't affected). Scholar has its
   own sign-in, so it doesn't use Supabase Auth, and you can turn the Data
   API off under **Project settings → Data API**.

Never put the database password, or Supabase's `service_role` key, in the
frontend or in git.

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

Copy `backend/.env.example` to `backend/.env` and fill it in. All the settings:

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
SCHOLAR_ENV=                    # "production" when deployed: hides /docs, Secure cookies, HSTS/CSP, serves the frontend
LOG_LEVEL=INFO
PG_POOL_MAX=10                  # database connections
PG_DISABLE_PREPARED=            # true behind a transaction-mode pooler (port 6543 is detected automatically)

# Accounts and limits (defaults shown)
MAX_ACTIVE_USERS=100            # people active in the last ACTIVE_WINDOW_MIN minutes
ACTIVE_WINDOW_MIN=15
SESSION_DAYS=30                 # sliding: each day you use Scholar, the 30 days start again
COOKIE_SECURE=                  # true/false; defaults to true when SCHOLAR_ENV=production
TRUSTED_PROXY_HEADER=           # e.g. CF-Connecting-IP behind Cloudflare Tunnel; only trusted from 127.0.0.1, only used (hashed) for rate limits
ADMIN_USERS=                    # comma-separated usernames that see the metrics and may remove any paper
RATE_ASK=12/60,300/86400        # count/seconds, per user
RATE_SEARCH=30/60,1000/86400
RATE_INDEX=5/3600,20/86400
RATE_LOGIN_IP=20/900            # per IP
RATE_SIGNUP_IP=5/3600
RATE_VISIT_IP=60/60
METRICS_RETENTION_DAYS=180      # usage events older than this are deleted
```

Run **one** server process (`--workers 1`). Rate limits, the 100-person
counter and the answer cache live in that process's memory.

**Upgrading from the old version:** papers indexed before section-aware
indexing still work, but have no section information. Remove and re-upload
them to get section citations and `read_section`. Old papers have no owner, so
only a user listed in `ADMIN_USERS` can remove them.

For tests and linting, install the dev requirements. The tests need no
database; one optional test also needs Ollama and indexes into a temporary
store, never your real one:

```bash
pip install -r requirements-dev.txt
ruff check .
python -m pytest
```

GitHub Actions runs the same checks, plus the frontend lint and build, on
every push (`.github/workflows/ci.yml`).

Start the server:

```bash
./start.sh          # development, auto-reload
./start-prod.sh     # production: API and site together on 127.0.0.1:8000
```

API runs at `http://localhost:8000`.

### 4 - Frontend

```bash
cd frontend
npm install
npm run dev
```

App opens at `http://localhost:5173`.

If your backend is on a different port, set `VITE_API_BASE` in `frontend/.env`.

Which address to open: with `start.sh` (development) use the Vite page,
`http://localhost:5173`. With `start-prod.sh` the backend serves the built
site itself, so open `http://127.0.0.1:8000` after `npm run build`; the Vite
page is a different origin and production doesn't allow it (sign-in fails
with "Can't reach the Scholar server") unless you add it to `CORS_ORIGINS`.

Check your changes with `npm run lint` and `npm run build`.

## Deploying

1. Build the frontend: `cd frontend && npm ci && npm run build`. In production
   the backend serves `frontend/dist` itself, so the site and the API share one
   address and one set of security headers.
2. In `backend/.env` set `SCHOLAR_ENV=production`, `CORS_ORIGINS=https://your.domain`
   and, behind Cloudflare Tunnel, `TRUSTED_PROXY_HEADER=CF-Connecting-IP`.
   Sign up your own account, then add `ADMIN_USERS=<your username>` and restart.
   Names in `ADMIN_USERS` can't be signed up, so nobody can claim one first.
3. Run `backend/start-prod.sh` and point the tunnel at `http://127.0.0.1:8000`.
4. Logs go to the terminal and to `backend/logs/scholar.log` (10 files of 10 MB,
   oldest dropped; set `LOG_FILE` to move it). Every request has one line with
   its status, time and user (never an IP); sign-ins, lockouts, rate limits, uploads,
   removals, answers, emails sent and crashes have their own. Passwords, session
   and email-link tokens, email addresses and question text are never logged. A PDF still indexing after a minute is
   reported every minute, so a stuck one is easy to spot.

## Changing a paper's details in Postgres

To rename a paper (or fix its authors or summary) directly in the database:

```sql
-- find it
SELECT paper_id, paper_title FROM paper_store WHERE paper_title ILIKE '%assistant%';

-- change it (use the paper_id from above)
UPDATE paper_store SET paper_title = 'AI Assistant for the Disabled'
WHERE paper_id = '01a24c62-14bd-7011-bd45-e40c8dbfc488';
```

Run it with `psql "$POSTGRES_CONNECTION_STRING"`, or in Supabase's SQL editor.
The site shows the new title within a minute (the paper list is cached for
60 seconds), including in answers' reference cards. Passages were embedded
with the old title, so search quality is slightly better after a re-upload,
but that isn't needed.

## Usage metrics

Admins (users in `ADMIN_USERS`) get a **Metrics** page in the sidebar:
people active now, page views, sign-ups, questions, answer times, failed
answers, searches, uploads, referring sites, and which model answered.

Scholar never stores or logs IP addresses, and sets no tracking cookie, so it
counts page views, not unique visitors. Browsers that send Do Not Track or
Global Privacy Control, and known bots, aren't counted. Events older than
`METRICS_RETENTION_DAYS` are deleted. The only use of an IP is the sign-in and
sign-up rate limits: it is turned at once into a keyed hash whose key lives in
memory only, and that hash is all the limiter keeps.

## Email

Set these in `backend/.env` and restart:

```
SMTP_HOST=smtp.gmail.com        # or your provider's (Brevo, Resend, Mailgun, SES...)
SMTP_PORT=587                   # 587 = STARTTLS, 465 = TLS
SMTP_USER=you@gmail.com
SMTP_PASSWORD=...               # for Gmail, an app password (Google account > Security > App passwords)
MAIL_FROM=Scholar <you@gmail.com>
PUBLIC_URL=https://your.domain  # links in emails point here
```

Then new accounts get a link to confirm their email and can't use Scholar
until they do (accounts made before email was set up count as confirmed), and
"Forgot password?" on the sign-in page sends a reset link. Links are single
use: confirm links last 24 hours, reset links 30 minutes, and only their hash
is stored. A reset signs the account out everywhere. Without these settings
email is off: no confirmation, no reset.

## Security notes

- Passwords are hashed with Argon2id. Session tokens are random; only their SHA-256 is stored.
- The session cookie is HttpOnly and SameSite=Lax (Secure in production). State-changing requests from an unknown `Origin` are rejected.
- Sign-in errors don't reveal whether an account exists. Five wrong passwords lock the account for 15 minutes; the counter is updated atomically, so parallel guesses can't skip it.
- Password hashing runs off the event loop, so a burst of sign-ins can't stall the server.
- Request bodies are capped while they arrive (64 KB for JSON, `UPLOAD_FILE_LIMIT` for PDFs).
- In production every response carries HSTS and a strict Content-Security-Policy, and the site can't be framed.
- On Supabase, row level security is turned on for every table so the public Data API can't read them.
- Uploads are checked by their bytes, size and page count. Text from papers is treated as data by the agent prompt, not as instructions.
- Questions and the passages used to answer them are sent to Google Gemini; the sign-in card says so.

## Known limitations

- The semantic cache, rate limits and capacity counter are in-memory and reset on restart.
- Grounding is enforced through prompting and citation checks; the LLM may still occasionally draw on its own knowledge.
- Heading detection uses font size, bold text and numbering. Papers with unusual layouts fall back to a single "Full text" section.
- There is no memory across questions - each question starts fresh.
