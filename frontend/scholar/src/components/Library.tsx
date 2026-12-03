import { isTerminal } from "../types";
import type { IndexStatus, Paper } from "../types";

interface Props {
  papers: Paper[];
  onDismiss: (paperId: string) => void;
  onAskAll: () => void;
  onAskPaper: (paperId: string) => void;
}

function statusText(p: Paper): string {
  const labels: Record<IndexStatus, string> = {
    queued: "Waiting to index",
    processing: "Indexing",
    done: "Ready",
    failed: "Couldn't index",
  };
  if (p.status === "done" && p.chunks != null) {
    return `${p.chunks} passage${p.chunks === 1 ? "" : "s"}`;
  }
  return labels[p.status];
}

export default function Library({ papers, onDismiss, onAskAll, onAskPaper }: Props) {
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
        {ready > 1 && (
          <button className="btn btn-quiet btn-sm" type="button" onClick={onAskAll}>
            Ask across all {ready}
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
                </div>

                {p.status === "failed" && (
                  <div className="shelf-error" role="alert">
                    <span>
                      {p.error ??
                        "Indexing failed. The PDF may be scanned or have no text layer."}
                    </span>
                    <button
                      type="button"
                      className="btn-text"
                      onClick={() => onDismiss(p.paper_id)}
                    >
                      Remove
                    </button>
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
