import { useState } from "react";
import { isTerminal } from "../types";
import type { IndexStatus, Paper } from "../types";

interface Props {
  papers: Paper[];
  /** Removes the paper for everyone (server call). Rejects with a message. */
  onRemove: (paperId: string) => Promise<void>;
  onAskLibrary: () => void;
  onAskPaper: (paperId: string) => void;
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
      {error && <span className="shelf-remove-error" role="alert">{error}</span>}
    </>
  );
}

function statusText(p: Paper): string {
  const labels: Record<IndexStatus, string> = {
    queued: "Waiting to index",
    processing: "Indexing",
    done: "Ready",
    failed: "Couldn't index",
  };
  if (p.status === "done" && p.chunks !== undefined) {
    return `${p.chunks} passage${p.chunks === 1 ? "" : "s"}`;
  }
  return labels[p.status];
}

export default function Library({ papers, onRemove, onAskLibrary, onAskPaper }: Props) {
  const ready = papers.filter((p) => p.status === "done").length;

  return (
    <div className="paper shelf">
      <div className="shelf-head">
        <h3>
          Papers
          {papers.length > 0 && (
            <span className="shelf-count">
              {ready} of {papers.length} ready
            </span>
          )}
        </h3>
        {ready > 0 && (
          <button className="btn btn-quiet btn-sm" type="button" onClick={onAskLibrary}>
            Find related papers
          </button>
        )}
      </div>

      {papers.length === 0 ? (
        <div className="shelf-empty">
          <p>
            <b>Nothing on the shelf yet</b>
            Add a PDF and it will show up here while it indexes. You can ask
            questions as soon as it says Ready.
          </p>
        </div>
      ) : (
        <ul className="shelf-list" aria-live="polite">
          {papers.map((p) => {
            const pending = !isTerminal(p.status);
            return (
              <li
                key={p.paper_id}
                className={`shelf-item${pending ? " pending" : ""}`}
              >
                <div>
                  <h4 className="shelf-title">{p.paper_title}</h4>
                  {p.paper_authors && (
                    <p className="shelf-authors">{p.paper_authors}</p>
                  )}
                  {p.paper_summary && (
                    <p className="shelf-summary">{p.paper_summary}</p>
                  )}
                </div>

                <div className="shelf-side">
                  <span className={`status ${p.status}`}>
                    <span className="status-dot" aria-hidden="true" />
                    {statusText(p)}
                  </span>
                  {p.status === "done" && (
                    <button
                      type="button"
                      className="btn btn-quiet btn-sm"
                      onClick={() => onAskPaper(p.paper_id)}
                      aria-label={`Ask about ${p.paper_title}`}
                    >
                      Ask
                    </button>
                  )}
                  {p.status === "done" && p.can_remove && <RemoveButton paper={p} onRemove={onRemove} />}
                </div>

                {p.status === "failed" && (
                  <div className="shelf-error" role="alert">
                    <span>
                      {p.error ??
                        "Indexing failed. The PDF may be scanned or have no text layer."}
                    </span>
                    <RemoveButton paper={p} onRemove={onRemove} />
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
