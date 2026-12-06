import { useEffect, useRef, useState } from "react";
import { acceptSummary } from "../api";
import type { Paper } from "../types";

const SUMMARY_MAX = 2000;

interface Props {
  paper: Paper;
  onAccepted: (paperId: string, summary: string) => void;
  /** "Later": the paper stays out of the library until the summary is accepted. */
  onClose: () => void;
}

/** Shown when a paper was uploaded without a summary: Scholar wrote one, and
 *  the uploader checks it, edits it if needed, and accepts it. */
export default function SummaryReview({ paper, onAccepted, onClose }: Props) {
  const [text, setText] = useState(paper.paper_summary ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const boxRef = useRef<HTMLTextAreaElement>(null);
  const closeRef = useRef(onClose);
  useEffect(() => {
    closeRef.current = onClose;
  });

  useEffect(() => {
    boxRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeRef.current();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const trimmed = text.trim();
  const suggested = Boolean(paper.paper_summary);

  async function accept() {
    if (!trimmed || busy) return;
    setBusy(true);
    setError(null);
    try {
      onAccepted(paper.paper_id, await acceptSummary(paper.paper_id, trimmed));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't save the summary. Try again.");
      setBusy(false);
    }
  }

  return (
    <div className="dialog-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <form
        className="paper dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="sr-heading"
        onSubmit={(e) => {
          e.preventDefault();
          void accept();
        }}
      >
        <div className="dialog-head">
          <h2 id="sr-heading">Check the summary</h2>
          <button type="button" className="dialog-x" onClick={onClose} aria-label="Close">
            ×
          </button>
        </div>

        <p className="dialog-lede">
          {suggested
            ? <>You didn’t add a summary for <b>{paper.paper_title}</b>, so Scholar wrote one from the abstract. Edit it if anything is off, then accept it.</>
            : <>Scholar couldn’t write a summary for <b>{paper.paper_title}</b>. Add a short one to finish.</>}{" "}
          The paper joins the library once you accept.
        </p>

        <div className="dialog-field">
          <label className="dialog-label" htmlFor="sr-text">
            Summary <span className="req" aria-hidden="true">*</span>
          </label>
          <textarea
            id="sr-text"
            ref={boxRef}
            className="dialog-textarea"
            rows={6}
            value={text}
            maxLength={SUMMARY_MAX}
            onChange={(e) => setText(e.target.value)}
            placeholder="Two or three sentences: the problem, the approach, the main result."
          />
          <p className="dialog-md">{trimmed.length} / {SUMMARY_MAX}</p>
        </div>

        {error && <p className="auth-error" role="alert">{error}</p>}

        <div className="dialog-actions">
          <button type="button" className="btn btn-quiet" onClick={onClose}>
            Later
          </button>
          <button type="submit" className="btn btn-primary" disabled={!trimmed || busy}>
            {busy ? "Saving…" : "Accept summary"}
          </button>
        </div>
      </form>
    </div>
  );
}
