import { useEffect, useRef, useState } from "react";

const REPO = "https://github.com/monarch-69/scholar";
const KINDS = ["Idea", "Bug", "Wrong answer", "Other"] as const;
type Kind = (typeof KINDS)[number];

interface Props {
  open: boolean;
  onClose: () => void;
}

/**
 * Collects feedback and opens it as a pre-filled GitHub issue, so it lands
 * somewhere it will be read without needing a backend endpoint.
 */
export default function FeedbackDialog({ open, onClose }: Props) {
  const [kind, setKind] = useState<Kind>("Idea");
  const [text, setText] = useState("");
  const areaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (!open) return;
    areaRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  function send() {
    const body = text.trim();
    if (!body) return;
    const title = `[${kind}] ${body.split("\n")[0].slice(0, 70)}`;
    const url =
      `${REPO}/issues/new?title=${encodeURIComponent(title)}` +
      `&body=${encodeURIComponent(`${body}\n\n---\nSent from the Scholar feedback form`)}`;
    window.open(url, "_blank", "noopener,noreferrer");
    setText("");
    onClose();
  }

  return (
    <div className="dialog-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="paper dialog" role="dialog" aria-modal="true" aria-labelledby="fb-title">
        <h2 id="fb-title">Give feedback</h2>
        <p>Tell us what worked, what didn’t, or what you’d like next. It opens as a GitHub issue you can review before sending.</p>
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
        <textarea
          ref={areaRef}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="What happened, or what would help?"
          aria-label="Your feedback"
        />
        <div className="dialog-actions">
          <button type="button" className="btn btn-quiet" onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="btn btn-primary" onClick={send} disabled={!text.trim()}>
            Open GitHub issue
          </button>
        </div>
      </div>
    </div>
  );
}
