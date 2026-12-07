import type {
  AdminMetrics,
  IndexAccepted,
  IndexFormValues,
  IndexStatusResponse,
  Paper,
  ModelInfo,
  SearchHit,
  Source,
  Step,
  Turn,
  User,
} from "./types";

// In development the API runs on its own port. A production build is served
// by the API itself, so it calls the same origin.
const API_BASE: string =
  import.meta.env.VITE_API_BASE ?? (import.meta.env.DEV ? "http://localhost:8000" : "");

/** Every backend route, kept in one place. */
const ROUTES = {
  /** POST, multipart. Responds 202 with { paper_id, status }. */
  index: `${API_BASE}/research/index`,

  /** GET. Finished papers, plus your own uploads in any state. */
  papers: `${API_BASE}/research/papers`,

  /** GET. Polled with the paper_id returned by the 202 above. */
  status: (paperId: string) =>
    `${API_BASE}/research/${encodeURIComponent(paperId)}/status`,

  /** GET. { primary, fallback } model names used to answer questions. */
  models: `${API_BASE}/research/models`,

  /** POST, JSON { question, paper_id? }. No paper_id = library mode. */
  ask: `${API_BASE}/research/ask`,

  /** POST, JSON { query, paper_id?, k? }. Passages only, no AI model. */
  search: `${API_BASE}/research/search`,

  /** DELETE. Uploader (or admin) only. */
  paper: (paperId: string) => `${API_BASE}/research/${encodeURIComponent(paperId)}`,

  signup: `${API_BASE}/auth/signup`,
  login: `${API_BASE}/auth/login`,
  /** POST { email } / { token, password } / { token } / nothing. */
  forgot: `${API_BASE}/auth/forgot`,
  reset: `${API_BASE}/auth/reset`,
  verify: `${API_BASE}/auth/verify`,
  resend: `${API_BASE}/auth/resend`,
  logout: `${API_BASE}/auth/logout`,
  me: `${API_BASE}/auth/me`,

  /** POST { view, referrer }. Counts a page view. */
  visit: `${API_BASE}/metrics/visit`,
  /** GET. Finished papers, for anyone (no sign-in). */
  library: `${API_BASE}/library`,
  /** POST { summary }. The uploader accepts a paper's summary. */
  summary: (paperId: string) => `${API_BASE}/research/${encodeURIComponent(paperId)}/summary`,

  /** GET (?paper_id=) your saved turns; DELETE clears them. No id = library mode. */
  history: (paperId: string | null) =>
    `${API_BASE}/research/history${paperId ? `?paper_id=${encodeURIComponent(paperId)}` : ""}`,

  /** GET ?days=N. Admins only. */
  adminMetrics: (days: number) => `${API_BASE}/admin/metrics?days=${days}`,
} as const;

/** The session is an HttpOnly cookie: every request must send it. */
const WITH_COOKIE: RequestInit = { credentials: "include" };

/** Called when any request comes back 401, so the app can show sign-in. */
let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(fn: (() => void) | null): void {
  onUnauthorized = fn;
}

export const MAX_BYTES = 10 * 1024 * 1024;

/** An HTTP error that keeps its status code, so callers can handle a 404 differently. */
export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

interface ValidationIssue {
  loc?: (string | number)[];
  msg?: string;
}

/**
 * FastAPI sends `detail` as a string for HTTPException, but as an array
 * of issues for 422 validation errors. Handle both, so a 422 says which
 * field failed instead of just "Server returned 422".
 */
function describeError(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((issue: ValidationIssue) => {
          const field = issue.loc?.[issue.loc.length - 1] ?? "field";
          return `${field}: ${issue.msg ?? "invalid"}`;
        })
        .join("; ");
    }
  }
  return `Server returned ${status}`;
}

async function readError(res: Response): Promise<ApiError> {
  if (res.status === 401) onUnauthorized?.();
  try {
    return new ApiError(describeError(await res.json(), res.status), res.status);
  } catch {
    return new ApiError(`Server returned ${res.status}`, res.status);
  }
}

/**
 * Sends the PDF and metadata. The server replies 202 as soon as it has
 * the file and indexes it in the background — so resolving here means
 * "accepted", not "indexed". Poll getIndexStatus() for the rest.
 *
 * Uses XMLHttpRequest because fetch has no upload-progress events.
 */
export function indexPaper(
  values: IndexFormValues,
  file: File,
  onProgress?: (percent: number) => void,
  signal?: AbortSignal,
): Promise<IndexAccepted> {
  const form = new FormData();
  form.append("paper_title", values.paper_title);
  form.append("paper_authors", values.paper_authors);
  form.append("paper_summary", values.paper_summary);
  form.append("file", file);

  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new ApiError("Upload cancelled.", 0));
      return;
    }

    const xhr = new XMLHttpRequest();
    xhr.open("POST", ROUTES.index);
    xhr.withCredentials = true;

    const onAbort = () => xhr.abort();
    signal?.addEventListener("abort", onAbort, { once: true });
    const cleanup = () => signal?.removeEventListener("abort", onAbort);

    xhr.upload.addEventListener("progress", (e) => {
      if (e.lengthComputable && onProgress) {
        onProgress(Math.round((e.loaded / e.total) * 100));
      }
    });

    xhr.addEventListener("load", () => {
      cleanup();

      let body: unknown = null;
      try {
        body = xhr.responseText ? JSON.parse(xhr.responseText) : null;
      } catch {
        body = null;
      }

      if (xhr.status >= 200 && xhr.status < 300) {
        if (body && typeof body === "object" && "paper_id" in body) {
          resolve(body as IndexAccepted);
        } else {
          reject(
            new ApiError(
              "The server accepted the upload but didn't return a paper id.",
              xhr.status,
            ),
          );
        }
        return;
      }

      if (xhr.status === 401) onUnauthorized?.();
      reject(new ApiError(describeError(body, xhr.status), xhr.status));
    });

    xhr.addEventListener("error", () => {
      cleanup();
      reject(new ApiError("Couldn't reach the server. Is it running?", 0));
    });

    xhr.addEventListener("abort", () => {
      cleanup();
      reject(new ApiError("Upload cancelled.", 0));
    });

    // FormData sets multipart/form-data *and* its boundary. Setting
    // Content-Type by hand would drop the boundary and break parsing.
    xhr.send(form);
  });
}

export async function getIndexStatus(
  paperId: string,
  signal?: AbortSignal,
): Promise<IndexStatusResponse> {
  const res = await fetch(ROUTES.status(paperId), { ...WITH_COOKIE, signal });
  if (!res.ok) throw await readError(res);
  return res.json() as Promise<IndexStatusResponse>;
}

/** Shape of each element in the GET /research/papers response. */
interface ServerPaper {
  paper_id: string;
  paper_title: string;
  paper_authors?: string | null;
  paper_summary?: string | null;
  status: Paper["status"];
  chunks?: number | null;
  error?: string | null;
  can_remove?: boolean;
  mine?: boolean;
}

/** The library as the signed-in user sees it, loaded once after sign-in. */
export async function getAllPapers(signal?: AbortSignal): Promise<Paper[]> {
  const res = await fetch(ROUTES.papers, { ...WITH_COOKIE, signal });
  if (!res.ok) throw await readError(res);
  const list = (await res.json()) as ServerPaper[];
  return list.map((p) => ({
    paper_id: p.paper_id,
    paper_title: p.paper_title,
    paper_authors: p.paper_authors ?? undefined,
    paper_summary: p.paper_summary ?? undefined,
    status: p.status,
    chunks: p.chunks ?? undefined,
    error: p.error ?? undefined,
    can_remove: p.can_remove ?? false,
    mine: p.mine ?? false,
    // The server fails papers that a restart cut off, so anything still
    // indexing here really is in progress. Give it the full polling window.
    submitted_at: Date.now(),
  }));
}

/** What's in the library, for visitors who haven't signed in. */
export async function getPublicLibrary(signal?: AbortSignal): Promise<Paper[]> {
  const res = await fetch(ROUTES.library, { ...WITH_COOKIE, signal });
  if (!res.ok) throw await readError(res);
  const list = (await res.json()) as Omit<ServerPaper, "status" | "chunks" | "error" | "can_remove" | "mine">[];
  return list.map((p) => ({
    paper_id: p.paper_id,
    paper_title: p.paper_title,
    paper_authors: p.paper_authors ?? undefined,
    paper_summary: p.paper_summary ?? undefined,
    status: "done",
    submitted_at: Date.now(),
  }));
}

/** Saves the summary the uploader accepted; the paper then joins the library. */
export async function acceptSummary(paperId: string, summary: string): Promise<string> {
  const res = await fetch(ROUTES.summary(paperId), {
    ...WITH_COOKIE,
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ summary }),
  });
  if (!res.ok) throw await readError(res);
  return ((await res.json()) as { summary: string }).summary;
}

/**
 * Streams an answer over server-sent events. The server sends:
 *   step   { type, text }        what the agent is doing
 *   token  "text"                the next piece of the answer
 *   done   { sources, model }    always last
 *   error  "message"
 * The promise resolves when the stream closes and rejects on network errors.
 */
export async function streamAskQuestion(
  question: string,
  paperId: string | null,
  onToken: (text: string) => void,
  onDone: (sources: Source[], model: string | null) => void,
  onError: (message: string) => void,
  onStep: (step: Step) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(ROUTES.ask, {
    ...WITH_COOKIE,
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(paperId ? { question, paper_id: paperId } : { question }),
    signal,
  });
  if (!res.ok) throw await readError(res);
  if (!res.body) throw new ApiError("No response body.", 0);

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });

      // SSE events are delimited by blank lines (\n\n).
      const events = buffer.split("\n\n");
      buffer = events.pop() ?? ""; // Keep any incomplete trailing chunk.

      for (const raw of events) {
        if (!raw.trim()) continue;
        let eventType = "message";
        let data = "";
        for (const line of raw.split("\n")) {
          if (line.startsWith("event: ")) eventType = line.slice(7).trim();
          else if (line.startsWith("data: ")) data = line.slice(6);
        }
        if (!data) continue;

        let payload: unknown;
        try {
          payload = JSON.parse(data);
        } catch {
          continue; // one malformed event shouldn't end the whole answer
        }
        if (eventType === "step") onStep(payload as Step);
        else if (eventType === "token") onToken(payload as string);
        else if (eventType === "done")
          onDone(
            (payload as { sources?: Source[] }).sources ?? [],
            (payload as { model?: string | null }).model ?? null,
          );
        else if (eventType === "error") onError(payload as string);
      }
    }
  } finally {
    reader.releaseLock();
  }
}

export async function getModels(signal?: AbortSignal): Promise<ModelInfo> {
  const res = await fetch(ROUTES.models, { ...WITH_COOKIE, signal });
  if (!res.ok) throw await readError(res);
  return (await res.json()) as ModelInfo;
}

/** Semantic search over the library, or within one paper. */
export async function searchPassages(
  query: string,
  paperId: string | null,
  k = 8,
  signal?: AbortSignal,
): Promise<SearchHit[]> {
  const res = await fetch(ROUTES.search, {
    ...WITH_COOKIE,
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(paperId ? { query, paper_id: paperId, k } : { query, k }),
    signal,
  });
  if (!res.ok) throw await readError(res);
  return ((await res.json()) as { results: SearchHit[] }).results;
}

/** Your earlier questions and answers about one paper (or library mode). */
export async function getHistory(paperId: string | null, signal?: AbortSignal): Promise<Turn[]> {
  const res = await fetch(ROUTES.history(paperId), { ...WITH_COOKIE, signal });
  if (!res.ok) throw await readError(res);
  const data = (await res.json()) as { turns: { question: string; answer: string; sources: Source[]; model: string | null; at: string }[] };
  return data.turns.map((t, i) => ({
    id: `h-${t.at}-${i}`,
    question: t.question,
    paperId,
    steps: [],
    answer: t.answer,
    sources: t.sources,
    model: t.model,
    error: null,
  }));
}

export async function clearHistory(paperId: string | null): Promise<void> {
  const res = await fetch(ROUTES.history(paperId), { ...WITH_COOKIE, method: "DELETE" });
  if (!res.ok) throw await readError(res);
}

export async function removePaper(paperId: string): Promise<void> {
  const res = await fetch(ROUTES.paper(paperId), { ...WITH_COOKIE, method: "DELETE" });
  if (!res.ok && res.status !== 404) throw await readError(res);
}

// Accounts

async function postAuth<T = { user: User }>(url: string, body: object): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, {
      ...WITH_COOKIE,
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    // The browser's own text ("NetworkError…", "Failed to fetch") says nothing useful.
    throw new ApiError("Can't reach the Scholar server. Check your connection and try again.", 0);
  }
  if (!res.ok) {
    // A failed sign-in is a 401 too, but it is not an expired session,
    // so this doesn't go through readError's sign-out handler.
    let payload: unknown = null;
    try {
      payload = await res.json();
    } catch {
      payload = null;
    }
    throw new ApiError(describeError(payload, res.status), res.status);
  }
  return res.status === 204 ? (null as T) : ((await res.json()) as T);
}

export async function signUp(username: string, email: string, password: string): Promise<User> {
  return (await postAuth(ROUTES.signup, { username, email, password })).user;
}

export async function signIn(identifier: string, password: string): Promise<User> {
  return (await postAuth(ROUTES.login, { identifier, password })).user;
}

/** Always resolves the same way whether or not the email has an account. */
export async function forgotPassword(email: string): Promise<string> {
  return (await postAuth<{ detail: string }>(ROUTES.forgot, { email })).detail;
}

export async function resetPassword(token: string, password: string): Promise<void> {
  await postAuth<null>(ROUTES.reset, { token, password });
}

export async function verifyEmail(token: string): Promise<void> {
  await postAuth<{ ok: boolean }>(ROUTES.verify, { token });
}

export async function resendConfirmation(): Promise<void> {
  await postAuth<null>(ROUTES.resend, {});
}

export async function signOut(): Promise<void> {
  await fetch(ROUTES.logout, { ...WITH_COOKIE, method: "POST" }).catch(() => {});
}

/** The signed-in user, or null. */
export async function getMe(signal?: AbortSignal): Promise<User | null> {
  const res = await fetch(ROUTES.me, { ...WITH_COOKIE, signal });
  if (!res.ok) throw await readError(res);
  return ((await res.json()) as { user: User | null }).user;
}

/** Counts one page view. Failures don't matter here, so they are ignored. */
export function recordVisit(view: "home" | "ask" | "signin" | "papers" | "metrics" | "reset" | "verify"): void {
  void fetch(ROUTES.visit, {
    ...WITH_COOKIE,
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ view, referrer: document.referrer || null }),
    keepalive: true,
  }).catch(() => {});
}

export async function getAdminMetrics(days: number, signal?: AbortSignal): Promise<AdminMetrics> {
  const res = await fetch(ROUTES.adminMetrics(days), { ...WITH_COOKIE, signal });
  if (!res.ok) throw await readError(res);
  return (await res.json()) as AdminMetrics;
}

export function humanSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1_048_576) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1_048_576).toFixed(1)} MB`;
}
