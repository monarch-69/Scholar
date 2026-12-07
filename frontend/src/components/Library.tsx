import { useMemo, useState } from "react";
import type { ReactNode } from "react";
import type { Paper } from "../types";
import Modal from "./Modal";

interface Props {
  papers: Paper[];
  signedIn: boolean;
  /** Ask about a paper (the parent sends visitors to sign in first). */
  onOpen: (paperId: string) => void;
  /** Library mode: describe a topic, get papers back. */
  onFindRelated: () => void;
  onRemove: (paperId: string) => Promise<void>;
  onReview: (paperId: string) => void;
  /** "Your papers": only your uploads, any status, no topic finder. */
  own?: boolean;
  /** Semantic search, shown next to the topic finder. */
  search?: ReactNode;
}

/** Two clicks, so a paper isn't removed for everyone by accident. */
function RemoveButton({ paper, onRemove }: { paper: Paper; onRemove: Props["onRemove"] }) {
  const [armed, setArmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <>
      <button
        type="button"
        className={`btn-text${armed ? " danger" : ""}`}
        disabled={busy}
        onBlur={() => setArmed(false)}
        onClick={async () => {
          if (!armed) {
            setArmed(true);
            return;
          }
          setBusy(true);
          setError(null);
          try {
            await onRemove(paper.paper_id);
          } catch (err) {
            setError(err instanceof Error ? err.message : "Couldn't remove it.");
            setBusy(false);
            setArmed(false);
          }
        }}
        aria-label={armed ? `Confirm removing ${paper.paper_title}` : `Remove ${paper.paper_title}`}
      >
        {busy ? "removing…" : armed ? "confirm remove" : "remove"}
      </button>
      {error && <span className="lib-remove-error" role="alert">{error}</span>}
    </>
  );
}

const FIRST_CARDS = 10;

function matches(p: Paper, words: string[]): boolean {
  const hay = `${p.paper_title} ${p.paper_authors ?? ""} ${p.paper_summary ?? ""}`.toLowerCase();
  return words.every((w) => hay.includes(w));
}

/** The library as a set of cards. Your own uploads that aren't finished
 *  (indexing, waiting for your review, or failed) come first. */
export default function Library({ papers, signedIn, onOpen, onFindRelated, onRemove, onReview, own, search }: Props) {
  const [filter, setFilter] = useState("");
  const [showAll, setShowAll] = useState(false);
  const [searching, setSearching] = useState(false);

  const { mine, ready, hidden } = useMemo(() => {
    const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
    const shown = papers.filter((p) => matches(p, words));
    const mine = shown.filter((p) => p.status !== "done");
    const ready = shown.filter((p) => p.status === "done");
    // First FIRST_CARDS cards, then "Explore all". A filter always searches everything.
    const room = showAll || words.length > 0 ? ready.length : Math.max(0, FIRST_CARDS - mine.length);
    return { mine, ready: ready.slice(0, room), hidden: ready.length - Math.min(room, ready.length) };
  }, [papers, filter, showAll]);

  const total = own ? papers.length : papers.filter((p) => p.status === "done").length;

  return (
    <div className="lib">
      {/* Signed in, the page title already says "library" and each row below says what it does. */}
      {(own || !signedIn || total === 0) && (
        <div className="lib-head">
          <h3 className="lib-title">{own ? "Papers you published" : "Explore the library"}</h3>
          <p className="lib-sub">
            {own
              ? "Everything you uploaded, with its status. Only you and admins can remove these."
              : total === 0
                ? "No papers yet."
                : "Browse what's here. Sign in to ask about any paper."}
          </p>
        </div>
      )}

      {!own && total > 0 && (
        <>
          <div className="lib-ways">
          <div className="lib-find">
            <div>
              <p className="lib-find-title">Find papers for my topic</p>
              <p className="lib-find-sub">
                Describe what you're working on, and Scholar points you to the papers here that fit, and why.
              </p>
            </div>
            <button className="btn btn-primary" type="button" onClick={onFindRelated}>
              Describe my topic
            </button>
          </div>
          {search && (
            <div className="lib-find lib-semantic">
              <div>
                <p className="lib-find-title">Search inside the papers</p>
                <p className="lib-find-sub">Finds passages by meaning. Nothing is written by AI: every result is the paper's own text.</p>
              </div>
              <button className="btn btn-quiet" type="button" onClick={() => setSearching(true)} aria-haspopup="dialog">
                Search passages
              </button>
            </div>
          )}
          </div>
          {searching && (
            <Modal title="Search inside the papers" onClose={() => setSearching(false)} className="search-dialog">
              {search}
            </Modal>
          )}
          <p className="lib-or" role="separator">
            <span>or</span>
          </p>
        </>
      )}

      {papers.length > 0 && (
        <div className="lib-browse">
          <p className="lib-browse-title">
            Browse {total} paper{total === 1 ? "" : "s"}
          </p>
          <label className="lib-search">
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <circle cx="7" cy="7" r="4.75" stroke="currentColor" strokeWidth="1.5" />
              <path d="m10.5 10.5 3.5 3.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
            </svg>
            <input
              type="search"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="Filter by title, author or topic"
              aria-label="Filter the papers"
              maxLength={100}
            />
          </label>
        </div>
      )}

      {papers.length === 0 ? (
        <div className="paper lib-empty">
          <p>
            <b>{own ? "You haven't added a paper yet." : "The library is empty."}</b>
            {own
              ? " Add a PDF and it shows up here while it indexes."
              : signedIn
                ? " Add one from Your papers."
                : " Sign in and add the first paper."}
          </p>
        </div>
      ) : mine.length + ready.length === 0 ? (
        <p className="lib-none">No paper matches “{filter}”.</p>
      ) : (
        <ul className="lib-grid" aria-live="polite">
          {mine.map((p) => (
            <li key={p.paper_id} className={`paper lib-card mine ${p.status}`}>
              <div className="lib-card-body">
                <h4>{p.paper_title}</h4>
                {p.paper_authors && <p className="lib-authors">{p.paper_authors}</p>}
                {p.status === "failed" ? (
                  <p className="lib-error" role="alert">
                    {p.error ?? "Indexing failed. The PDF may be scanned or have no text layer."}
                  </p>
                ) : p.status === "review" ? (
                  <p className="lib-summary">
                    {p.paper_summary ?? "No summary yet."}
                  </p>
                ) : (
                  <p className="lib-summary dim">Reading the PDF and indexing it by section…</p>
                )}
              </div>
              <div className="lib-card-foot">
                <span className={`status ${p.status}`}>
                  <span className="status-dot" aria-hidden="true" />
                  {p.status === "review" ? "Needs your review" : p.status === "failed" ? "Couldn't index" : "Indexing"}
                </span>
                <span className="lib-actions">
                  {p.status === "review" && (
                    <button type="button" className="btn btn-primary btn-sm" onClick={() => onReview(p.paper_id)}>
                      Review summary
                    </button>
                  )}
                  {p.status !== "processing" && p.status !== "queued" && p.can_remove && (
                    <RemoveButton paper={p} onRemove={onRemove} />
                  )}
                </span>
              </div>
            </li>
          ))}
          {ready.map((p) => (
            <li key={p.paper_id} className="paper lib-card">
              <button
                type="button"
                className="lib-card-body lib-open"
                onClick={() => onOpen(p.paper_id)}
                aria-label={signedIn ? `Ask about ${p.paper_title}` : `Sign in to ask about ${p.paper_title}`}
              >
                <h4>{p.paper_title}</h4>
                {p.paper_authors && <p className="lib-authors">{p.paper_authors}</p>}
                {p.paper_summary ? (
                  <p className="lib-summary">{p.paper_summary}</p>
                ) : (
                  <p className="lib-summary dim">No summary.</p>
                )}
              </button>
              <div className="lib-card-foot">
                <span className="lib-meta">
                  {p.chunks !== undefined ? `${p.chunks} passage${p.chunks === 1 ? "" : "s"}` : ""}
                </span>
                <span className="lib-actions">
                  {p.can_remove && <RemoveButton paper={p} onRemove={onRemove} />}
                  <button type="button" className="btn btn-quiet btn-sm" onClick={() => onOpen(p.paper_id)}>
                    {signedIn ? "Ask this paper" : "Sign in to ask"}
                  </button>
                </span>
              </div>
            </li>
          ))}
        </ul>
      )}
      {hidden > 0 && (
        <button type="button" className="btn btn-quiet lib-more" onClick={() => setShowAll(true)}>
          Explore all {total} papers
        </button>
      )}
    </div>
  );
}
