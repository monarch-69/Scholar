import { useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import { getModels, streamAskQuestion } from "../api";
import type { ModelInfo, Paper, Source, Step, Turn } from "../types";
import BrandMark from "./BrandMark";
import Markdown from "./Markdown";

interface Props {
  papers: Paper[];
  initialFocusId?: string;
  onBack: () => void;
}

function suggestionsFor(count: number) {
  const one = count === 1;
  return [
    {
      q: one ? "Who wrote this paper, and where are they from?" : "Who wrote each of these papers?",
      hint: "Authors and affiliations",
    },
    {
      q: one ? "What problem does this paper set out to solve?" : "What problem does each paper set out to solve?",
      hint: "Motivation",
    },
    {
      q: one ? "Summarise the method in a few sentences." : "How do their methods differ?",
      hint: one ? "Approach" : "Comparison",
    },
    { q: "What are the main results and limitations?", hint: "Findings" },
  ];
}

const STATUS_LABEL: Record<string, string> = {
  queued: "Waiting to index",
  processing: "Indexing",
  failed: "Couldn't index",
};

const EXCERPT_PREVIEW = 240;

/* ── small icons ─────────────────────────────────────────────────────── */

const Check = () => (
  <svg width="10" height="10" viewBox="0 0 12 12" fill="none" aria-hidden="true">
    <path d="M2.5 6.2 5 8.6l4.5-5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);
const Dot = () => (
  <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
    <circle cx="6" cy="6" r="2.5" fill="currentColor" />
  </svg>
);
const Chevron = () => (
  <svg width="10" height="10" viewBox="0 0 10 10" fill="none" aria-hidden="true">
    <path d="M3.5 2 6.5 5l-3 3" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

/* ── pieces of a turn ────────────────────────────────────────────────── */

function Trail({ steps, live }: { steps: Step[]; live: boolean }) {
  if (steps.length === 0) return null;

  const list = (
    <div className="trail-live">
      {steps.map((s, i) => {
        const current = live && i === steps.length - 1;
        return (
          <div key={i} className={`trail-step${current ? " current" : ""}`}>
            {current ? <span className="spinner" aria-hidden="true" /> : <Dot />}
            <span>{s.text}</span>
          </div>
        );
      })}
    </div>
  );

  if (live) return <div className="trail" aria-live="polite">{list}</div>;

  return (
    <div className="trail">
      <details>
        <summary>
          <Chevron />
          {steps.length} step{steps.length === 1 ? "" : "s"} taken
        </summary>
        {list}
      </details>
    </div>
  );
}

function SourceItem({ s, n }: { s: Source; n: number }) {
  const [open, setOpen] = useState(false);
  const text = s.excerpt.trim();
  const long = text.length > EXCERPT_PREVIEW;
  const shown = open || !long ? text : `${text.slice(0, EXCERPT_PREVIEW).trimEnd()}…`;

  return (
    <div className="source">
      <span className="source-n">{n}</span>
      <div>
        <p className="source-paper">
          {s.paper_name}
          {s.section && `, ${s.section}`}
        </p>
        <p className="source-excerpt">
          <mark>{shown}</mark>
        </p>
        {long && (
          <button
            type="button"
            className="btn-text source-toggle"
            onClick={() => setOpen((o) => !o)}
            aria-expanded={open}
          >
            {open ? "Show less" : "Show full passage"}
          </button>
        )}
      </div>
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className="btn-text"
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => {
          setDone(true);
          window.setTimeout(() => setDone(false), 1600);
        });
      }}
    >
      {done ? "Copied" : "Copy answer"}
    </button>
  );
}

/* ── main panel ──────────────────────────────────────────────────────── */

export default function AskPanel({ papers, initialFocusId, onBack }: Props) {
  const [excluded, setExcluded] = useState<Set<string>>(() => {
    if (!initialFocusId) return new Set<string>();
    return new Set(
      papers
        .filter((p) => p.status === "done" && p.paper_id !== initialFocusId)
        .map((p) => p.paper_id),
    );
  });
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [models, setModels] = useState<ModelInfo | null>(null);
  const [filter, setFilter] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const donePapers = papers.filter((p) => p.status === "done");
  const selectedIds = donePapers
    .map((p) => p.paper_id)
    .filter((id) => !excluded.has(id));
  const canAsk = selectedIds.length > 0 && !busy;

  const visiblePapers = useMemo(() => {
    const f = filter.trim().toLowerCase();
    if (!f) return papers;
    return papers.filter(
      (p) =>
        p.paper_title.toLowerCase().includes(f) ||
        (p.paper_authors ?? "").toLowerCase().includes(f),
    );
  }, [papers, filter]);

  function toggle(id: string) {
    setExcluded((prev) => {
      const next = new Set(prev);
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });
  }

  useEffect(() => {
    const c = new AbortController();
    getModels(c.signal).then(setModels).catch(() => {});
    return () => c.abort();
  }, []);

  useEffect(() => {
    textareaRef.current?.focus();
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns]);

  function grow() {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void handleSend();
    }
  }

  function patchTurn(id: string, fn: (t: Turn) => Turn) {
    setTurns((prev) => prev.map((t) => (t.id === id ? fn(t) : t)));
  }

  async function handleSend(override?: string) {
    const q = (override ?? question).trim();
    if (!q || !canAsk) return;

    const id = crypto.randomUUID();
    setTurns((prev) => [
      ...prev,
      { id, question: q, steps: [], answer: null, sources: [], model: null, error: null },
    ]);
    if (override === undefined) {
      setQuestion("");
      const ta = textareaRef.current;
      if (ta) ta.style.height = "auto";
    }
    setBusy(true);
    setSidebarOpen(false);

    // Client-side safety net. The server caps each model attempt at 35 s
    // (primary, then fallback), so this only fires if the server hangs.
    const abort = new AbortController();
    const tid = window.setTimeout(() => abort.abort(), 90_000);

    try {
      await streamAskQuestion(
        q,
        selectedIds,
        (token) => patchTurn(id, (t) => ({ ...t, answer: (t.answer ?? "") + token })),
        (sources, model) => patchTurn(id, (t) => ({ ...t, sources, model })),
        (message) => patchTurn(id, (t) => ({ ...t, error: message })),
        (step: Step) => patchTurn(id, (t) => ({ ...t, steps: [...t.steps, step] })),
        abort.signal,
      );
    } catch (err) {
      const isAbort = err instanceof Error && err.name === "AbortError";
      const msg = isAbort
        ? "No reply from the server after 90 seconds. Check that the backend is running, then try again."
        : err instanceof Error
          ? err.message
          : "Something went wrong. Try again.";
      patchTurn(id, (t) => ({ ...t, error: msg }));
    } finally {
      window.clearTimeout(tid);
      setBusy(false);
      textareaRef.current?.focus();
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    void handleSend();
  }

  const scopeText =
    donePapers.length === 0
      ? "No papers are ready yet"
      : selectedIds.length === donePapers.length
        ? `All ${donePapers.length} paper${donePapers.length === 1 ? "" : "s"} selected`
        : `${selectedIds.length} of ${donePapers.length} selected`;

  const placeholder =
    donePapers.length === 0
      ? "Waiting for a paper to finish indexing"
      : selectedIds.length === 0
        ? "Select at least one paper to ask about"
        : selectedIds.length === 1
          ? `Ask about ${donePapers.find((p) => p.paper_id === selectedIds[0])?.paper_title ?? "this paper"}`
          : `Ask across ${selectedIds.length} papers`;

  const lastId = turns[turns.length - 1]?.id;

  return (
    <div className="ask-page">
      <header className="ask-header">
        <div className="ask-header-left">
          <button className="ask-back" onClick={onBack} type="button">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path d="M10 3.5 5.5 8l4.5 4.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            Library
          </button>
          <span className="brand">
            <BrandMark />
            Scholar
          </span>
          <button
            type="button"
            className="sidebar-toggle"
            onClick={() => setSidebarOpen((o) => !o)}
            aria-expanded={sidebarOpen}
            aria-controls="paper-sidebar"
          >
            Papers ({selectedIds.length})
          </button>
        </div>
        {models && (
          <p className="ask-models">
            Answers by <b>{models.primary}</b>
            {models.fallback && (
              <>
                , with <b>{models.fallback}</b> as backup
              </>
            )}
          </p>
        )}
      </header>

      <section className={`chat-section${sidebarOpen ? " sidebar-open" : ""}`}>
        {/* ── Sidebar: which papers to search ── */}
        <aside className="paper-sidebar" id="paper-sidebar" aria-label="Papers to search">
          <div className="sidebar-header">
            <div className="sidebar-row">
              <span className="sidebar-label">Search in</span>
              {donePapers.length > 1 && (
                <span className="sidebar-bulk">
                  <button type="button" className="btn-text" onClick={() => setExcluded(new Set())}>
                    All
                  </button>
                  <button
                    type="button"
                    className="btn-text"
                    onClick={() => setExcluded(new Set(donePapers.map((p) => p.paper_id)))}
                  >
                    None
                  </button>
                </span>
              )}
            </div>
            <p className="sidebar-tally">{scopeText}</p>
            {papers.length > 5 && (
              <input
                className="sidebar-search"
                type="search"
                placeholder="Filter by title or author"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                aria-label="Filter papers"
              />
            )}
          </div>

          {papers.length === 0 ? (
            <p className="sidebar-empty">No papers yet. Go back to the library to add one.</p>
          ) : visiblePapers.length === 0 ? (
            <p className="sidebar-empty">No papers match “{filter}”.</p>
          ) : (
            <ul className="sidebar-papers">
              {visiblePapers.map((p) => {
                const isDone = p.status === "done";
                const on = isDone && !excluded.has(p.paper_id);
                return (
                  <li
                    key={p.paper_id}
                    className={`sp${isDone ? " sp-done" : " sp-muted"}${on ? " sp-on" : ""}`}
                    role={isDone ? "checkbox" : undefined}
                    aria-checked={isDone ? on : undefined}
                    aria-disabled={isDone ? undefined : true}
                    tabIndex={isDone ? 0 : -1}
                    onClick={() => isDone && toggle(p.paper_id)}
                    onKeyDown={(e) => {
                      if (isDone && (e.key === "Enter" || e.key === " ")) {
                        e.preventDefault();
                        toggle(p.paper_id);
                      }
                    }}
                  >
                    <span className="sp-check" aria-hidden="true">
                      {isDone && <Check />}
                    </span>
                    <span>
                      <p className="sp-title">{p.paper_title}</p>
                      <p className="sp-meta">
                        {isDone
                          ? p.paper_authors || (p.chunks != null ? `${p.chunks} passages` : "Ready")
                          : STATUS_LABEL[p.status] ?? p.status}
                      </p>
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
        </aside>

        {/* ── Conversation ── */}
        <div className="chat-pane">
          <div className="chat-scroll">
            <div className="chat-column">
              {turns.length === 0 ? (
                <div className="chat-empty">
                  <h2>
                    {selectedIds.length === 1
                      ? "What would you like to know about this paper?"
                      : "What would you like to know?"}
                  </h2>
                  <p>
                    Answers come only from the papers you select, with the
                    passages they’re based on. Try one of these to start.
                  </p>
                  <div className="suggestions">
                    {suggestionsFor(selectedIds.length).map((s) => (
                      <button
                        key={s.q}
                        type="button"
                        className="suggestion"
                        disabled={!canAsk}
                        onClick={() => void handleSend(s.q)}
                      >
                        {s.q}
                        <span>{s.hint}</span>
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                turns.map((turn) => {
                  const live = busy && turn.id === lastId;
                  return (
                    <article key={turn.id} className="turn">
                      <p className="turn-q">{turn.question}</p>

                      <Trail steps={turn.steps} live={live && turn.answer === null && !turn.error} />

                      {turn.error ? (
                        <div className="turn-error" role="alert">
                          <span>{turn.error}</span>
                          <button
                            type="button"
                            className="btn btn-quiet btn-sm"
                            disabled={!canAsk}
                            onClick={() => void handleSend(turn.question)}
                          >
                            Try again
                          </button>
                        </div>
                      ) : turn.answer === null ? (
                        <div className="typing" aria-label="Writing the answer">
                          <span />
                          <span />
                          <span />
                        </div>
                      ) : (
                        <>
                          <div className={`answer${live ? " streaming" : ""}`}>
                            <Markdown text={turn.answer} />
                          </div>

                          {!live && turn.sources.length > 0 && (
                            <div className="sources">
                              <p className="sources-label">
                                Based on {turn.sources.length} passage
                                {turn.sources.length === 1 ? "" : "s"}
                              </p>
                              {turn.sources.map((s, i) => (
                                <SourceItem key={`${s.paper_id}-${i}`} s={s} n={i + 1} />
                              ))}
                            </div>
                          )}

                          {!live && (
                            <div className="turn-meta">
                              <span>
                                {turn.model
                                  ? `Answered by ${turn.model}`
                                  : "Reused from an earlier answer"}
                              </span>
                              <span className="turn-actions">
                                <CopyButton text={turn.answer} />
                              </span>
                            </div>
                          )}
                        </>
                      )}
                    </article>
                  );
                })
              )}
              <div ref={bottomRef} aria-hidden="true" />
            </div>
          </div>

          <div className="composer">
            <div className="composer-inner">
              <form className="chat-form" onSubmit={onSubmit}>
                <textarea
                  ref={textareaRef}
                  className="chat-textarea"
                  rows={1}
                  value={question}
                  onChange={(e) => {
                    setQuestion(e.target.value);
                    grow();
                  }}
                  onKeyDown={onKey}
                  placeholder={placeholder}
                  disabled={selectedIds.length === 0 && !busy}
                  aria-label="Your question"
                />
                <button
                  type="submit"
                  className="chat-send"
                  disabled={!question.trim() || !canAsk}
                  aria-label={busy ? "Waiting for the answer" : "Send question"}
                >
                  {busy ? (
                    <span className="spinner" aria-hidden="true" />
                  ) : (
                    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                      <path d="M8 13V3M3.5 7.5 8 3l4.5 4.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  )}
                </button>
              </form>
              <p className="chat-hint">
                <kbd>Enter</kbd> to send, <kbd>Shift</kbd> + <kbd>Enter</kbd> for a new line
              </p>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
