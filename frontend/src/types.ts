// The shapes the FastAPI backend sends and expects. When a field changes on
// the server, change it here as well; the compiler then lists every place
// in the UI that uses it.

/** Where a paper is in the background indexing job. "review" means it was
 *  indexed without a summary: the uploader has to accept the suggested one
 *  before it joins the library. */
export type IndexStatus = "queued" | "processing" | "review" | "done" | "failed";

/** The server has nothing more to do for this paper, so polling can stop. */
export function isTerminal(status: IndexStatus): boolean {
  return status === "done" || status === "failed" || status === "review";
}

/** A paper the user has submitted, at whatever stage it has reached. */
export interface Paper {
  paper_id: string;
  paper_title: string;
  paper_authors?: string;
  paper_summary?: string;
  status: IndexStatus;
  chunks?: number;
  error?: string;
  /** True when the signed-in user uploaded it (or is an admin). */
  can_remove?: boolean;
  /** True when the signed-in user uploaded it. */
  mine?: boolean;
  /** Epoch ms when the server accepted the upload; used to stop polling. */
  submitted_at: number;
}

/** 202 body from POST /research/index. */
export interface IndexAccepted {
  paper_id: string;
  status?: IndexStatus;
}

/** Body from GET /research/{paper_id}/status. */
export interface IndexStatusResponse {
  paper_id: string;
  status: IndexStatus;
  chunks?: number | null;
  error?: string | null;
  summary?: string | null;
}

/** One passage the answer cited. `ref` is the label the model wrote
 *  (e.g. "P3"); `n` is the number shown to the reader. */
export interface Source {
  ref: string;
  /** Every label cited from this section; older saved answers lack it. */
  refs?: string[];
  n: number;
  paper_id: string;
  paper_name: string;
  excerpt: string;
  section?: string | null;
  page?: number | null;
}

/** One hit from semantic search. */
export interface SearchHit {
  paper_id: string;
  paper_name: string;
  section?: string | null;
  page?: number | null;
  excerpt: string;
  /** Cosine similarity, 0 to 1. */
  score: number;
}

/** The signed-in person. */
export interface User {
  username: string;
  email: string;
  /** Listed in ADMIN_USERS on the server: can see the metrics. */
  is_admin?: boolean;
  /** When the account was made (ISO time). */
  joined?: string;
  /** False until the emailed link is clicked (only when the server sends email). */
  email_verified?: boolean;
}

/** One UTC day in the admin metrics. */
export interface MetricsDay {
  day: string;
  page_views: number;
  questions: number;
  signups: number;
  active_users: number;
}

/** Body from GET /admin/metrics. */
export interface AdminMetrics {
  days: number;
  daily: MetricsDay[];
  totals: {
    page_views: number;
    signups: number;
    sign_ins: number;
    failed_sign_ins: number;
    questions: number;
    searches: number;
    uploads: number;
    indexing_failed: number;
    users: number;
    papers: number;
  };
  answers: {
    errors: number;
    cached: number;
    p50_seconds: number | null;
    p95_seconds: number | null;
    models: { model: string; count: number }[];
  };
  referrers: { host: string; views: number }[];
  active_now: number;
  capacity: number;
}

/** Body from GET /research/models. */
export interface ModelInfo {
  primary: string;
  fallback: string | null;
}

/** One step the agent reports while it works (a tool call, a model switch). */
export interface Step {
  type: "planning" | "searching";
  text: string;
}

/** One question-and-answer exchange in the transcript. */
export interface Turn {
  id: string;
  question: string;
  /** The paper asked about, or null for "find papers in the library". */
  paperId: string | null;
  steps: Step[];
  /** null until the first words of the answer arrive. */
  answer: string | null;
  sources: Source[];
  /** The model that answered, "cache" for a reused answer, null on error. */
  model: string | null;
  error: string | null;
}

/** The upload form's fields before they are sent. */
export interface IndexFormValues {
  paper_title: string;
  paper_authors: string;
  paper_summary: string;
}
