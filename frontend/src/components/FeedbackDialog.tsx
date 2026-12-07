import { useEffect, useRef, useState } from "react";
import Markdown from "./Markdown";

const REPO = "https://github.com/monarch-69/scholar";
const CONTACT_EMAIL = "scholar.app.official@gmail.com";
const KINDS = ["Idea", "Bug", "Wrong answer", "Other"] as const;
type Kind = (typeof KINDS)[number];
const TITLE_MAX = 80;
// GitHub refuses very long "new issue" links, so the description is capped.
const BODY_MAX = 4000;

interface Props {
  open: boolean;
  onClose: () => void;
}

/**
 * A short issue draft laid out like GitHub's: a required title, then a
 * description with Write and Preview tabs. Sending opens a pre-filled GitHub
 * issue in a new tab, so feedback needs no backend of its own.
 */
export default function FeedbackDialog({ open, onClose }: Props) {
  const [kind, setKind] = useState<Kind>("Idea");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [tab, setTab] = useState<"write" | "preview">("write");
  const titleRef = useRef<HTMLInputElement>(null);
  const closeRef = useRef(onClose);
  useEffect(() => {
    closeRef.current = onClose;
  });

  useEffect(() => {
    if (!open) return;
    titleRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeRef.current();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  if (!open) return null;

  const canSend = title.trim().length > 0;

  function send() {
    if (!canSend) return;
    const fullTitle = `[${kind}] ${title.trim()}`;
    const fullBody = `${body.trim() || "_No description provided._"}\n\n---\nSent from the Scholar feedback form`;
    const url =
      `${REPO}/issues/new?title=${encodeURIComponent(fullTitle)}` +
      `&body=${encodeURIComponent(fullBody)}`;
    window.open(url, "_blank", "noopener");
    setTitle("");
    setBody("");
    setTab("write");
    onClose();
  }

  return (
    <div className="dialog-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <form
        className="paper dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="fb-heading"
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
      >
        <div className="dialog-head">
          <h2 id="fb-heading">Give feedback</h2>
          <button type="button" className="dialog-x" onClick={onClose} aria-label="Close">
            <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
              <path d="M3 3l8 8M11 3l-8 8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
            </svg>
          </button>
        </div>
        <p className="dialog-lede">
          This opens as a GitHub issue, so you can review it before it’s posted. No GitHub account, or
          rather keep it private? Email us at <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>.
        </p>

        <div className="dialog-field">
          <span className="dialog-label">Type</span>
          <div className="dialog-kinds" role="radiogroup" aria-label="Type of feedback">
            {KINDS.map((k) => (
              <button
                key={k}
                type="button"
                role="radio"
                aria-checked={kind === k}
                className={`chip${kind === k ? " on" : ""}`}
                onClick={() => setKind(k)}
              >
                <span>{k}</span>
              </button>
            ))}
          </div>
        </div>

        <div className="dialog-field">
          <label className="dialog-label" htmlFor="fb-title-input">
            Add a title <span className="req" aria-hidden="true">*</span>
          </label>
          <div className="dialog-title-row">
            <span className="dialog-kind-tag" aria-hidden="true">{kind}</span>
            <input
              id="fb-title-input"
              ref={titleRef}
              className="dialog-input"
              value={title}
              maxLength={TITLE_MAX}
              required
              onChange={(e) => setTitle(e.target.value)}
              placeholder="A short name for the issue"
              autoComplete="off"
            />
          </div>
        </div>

        <div className="dialog-field">
          <span className="dialog-label" id="fb-desc-label">Add a description</span>
          <div className="dialog-editor">
            <div className="dialog-tabs" role="tablist" aria-labelledby="fb-desc-label">
              <button type="button" role="tab" aria-selected={tab === "write"} className={tab === "write" ? "on" : ""} onClick={() => setTab("write")}>
                Write
              </button>
              <button type="button" role="tab" aria-selected={tab === "preview"} className={tab === "preview" ? "on" : ""} onClick={() => setTab("preview")}>
                Preview
              </button>
            </div>
            {tab === "write" ? (
              <textarea
                className="dialog-textarea"
                value={body}
                maxLength={BODY_MAX}
                onChange={(e) => setBody(e.target.value)}
                placeholder="What happened, what you expected, and the paper or question involved"
                aria-labelledby="fb-desc-label"
              />
            ) : (
              <div className="dialog-preview answer">
                {body.trim() ? <Markdown text={body} /> : <p className="dialog-empty">Nothing to preview.</p>}
              </div>
            )}
            <p className="dialog-md">Markdown is supported</p>
          </div>
        </div>

        <div className="dialog-actions">
          <button type="button" className="btn btn-quiet" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={!canSend}>
            Open GitHub issue
          </button>
        </div>
      </form>
    </div>
  );
}
