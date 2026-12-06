// The contract between this frontend and the FastAPI backend.
// Rename a field on the server? Rename it here too, and the compiler
// will point at every place that needs to change.

/** Where a paper is in the background indexing job. */
export type IndexStatus = "queued" | "processing" | "done" | "failed";

/** A finished job never changes again, so there is nothing left to poll. */
export function isTerminal(status: IndexStatus): boolean {
  return status === "done" || status === "failed";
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
}

/** One passage the answer cited. `ref` is the label the model wrote
 *  (e.g. "P3"); `n` is the number shown to the reader. */
export interface Source {
  ref: string;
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
}

/** Body from GET /research/models. */
export interface ModelInfo {
  primary: string;
  fallback: string | null;
}

/** One reasoning step emitted during multi-hop retrieval. */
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
  steps: Step[];   // multi-hop reasoning steps, shown before the answer
  answer: string | null; // null while the request is in flight
  sources: Source[];
  model: string | null; // model that answered; null for cached answers
  error: string | null;
}

/** The upload form's fields before they are sent. */
export interface IndexFormValues {
  paper_title: string;
  paper_authors: string;
  paper_summary: string;
}
