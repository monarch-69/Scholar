import { memo, useCallback, useEffect, useRef, useState } from "react";
import type { CSSProperties, FormEvent, KeyboardEvent, ReactNode } from "react";
import { clearHistory, getHistory, getModels, streamAskQuestion } from "../api";
import type { ModelInfo, Paper, Source, Step, Turn } from "../types";
import Markdown from "./Markdown";

interface Props {
  papers: Paper[];
  initialFocusId?: string;
}

const EXCERPT_PREVIEW = 260;

// crypto.randomUUID only exists on https or localhost. Opening the dev
// server by its LAN address over plain http would break asking without this.
let idSeq = 0;
const newId = (): string =>
  typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `t${Date.now().toString(36)}-${(idSeq++).toString(36)}`;

const STATUS_LABEL: Record<string, string> = {
  queued: "waiting",
  processing: "indexing",
  review: "needs review",
  failed: "failed",
};

function suggestionsFor(paperMode: boolean) {
  if (paperMode) {
    return [
      { q: "Who wrote this paper, and where are they from?", hint: "authors and affiliations" },
      { q: "What problem does this paper set out to solve?", hint: "motivation" },
      { q: "Explain the method section step by step.", hint: "reads the whole section" },
      { q: "What are the main results and limitations?", hint: "findings" },
    ];
  }
  return [
    { q: "Which papers in the library are about large language models?", hint: "find papers" },
    { q: "I'm writing a paper on retrieval-augmented generation. Which papers here are related?", hint: "related work" },
    { q: "What papers are in the library?", hint: "browse" },
    { q: "Which paper should I read to learn about evaluation methods?", hint: "where to start" },
  ];
}

/** Citation numbers for a turn: the server's numbering once the answer is
 *  done; while streaming, a provisional numbering by first appearance. */
function citeNumbers(turn: Turn, live: boolean): Map<string, number> {
  const map = new Map<string, number>();
  if (!live) {
    for (const s of turn.sources) for (const r of s.refs ?? [s.ref]) map.set(r, s.n);
    return map;
  }
  const groups = (turn.answer ?? "").match(/\[P\d+(?:\s*[,;]\s*P\d+)*\]/g) ?? [];
  for (const g of groups) {
    for (const label of g.match(/P\d+/g) ?? []) {
      if (!map.has(label)) map.set(label, map.size + 1);
    }
  }
  return map;
}

/** Scroll to the reference card a footnote points at and flash it. */
function jumpToRef(turnId: string, n: number) {
  const cards = Array.from(document.querySelectorAll<HTMLElement>(`[data-ref="${turnId}-${n}"]`));
  const card = cards.find((el) => el.offsetParent !== null) ?? cards[0];
  if (!card) return;
  card.scrollIntoView({ behavior: "smooth", block: "nearest" });
  card.classList.remove("flash");
  void card.offsetWidth; // restart the animation
  card.classList.add("flash");
}


const Tick = () => (
  <svg className="tick" viewBox="0 0 12 12" fill="none" aria-hidden="true">
    <path d="M2.5 6.2 5 8.6l4.5-5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);
const Chevron = () => (
  <svg width="9" height="9" viewBox="0 0 10 10" fill="none" aria-hidden="true">
    <path d="M3.5 2 6.5 5l-3 3" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);


function StepList({ steps, live }: { steps: Step[]; live: boolean }) {
  return (
    <div className="trail-live">
      {steps.map((s, i) => {
        const current = live && i === steps.length - 1;
        return (
          <div key={i} className={`trail-step${current ? " current" : ""}`}>
            {current ? <span className="spinner" aria-hidden="true" /> : <span className="trail-dot" />}
            <span>{s.text}</span>
          </div>
        );
      })}
    </div>
  );
}

/** Shown while the agent is searching: pages being read, plus live steps. */
function Reading({ steps }: { steps: Step[] }) {
  return (
    <div className="reading" aria-live="polite">
      <div className="reading-pages" aria-hidden="true">
        <i />
        <i />
        <i />
      </div>
      {steps.length > 0 ? (
        <StepList steps={steps} live />
      ) : (
        <div className="trail-live">
          <div className="trail-step current">
            <span className="spinner" aria-hidden="true" />
            <span>Reading your papers</span>
          </div>
        </div>
      )}
    </div>
  );
}

function RefCard({ s, turnId }: { s: Source; turnId: string }) {
  const [open, setOpen] = useState(false);
  const n = s.n;
  const text = s.excerpt.trim();
  const long = text.length > EXCERPT_PREVIEW;
  const shown = open || !long ? text : `${text.slice(0, EXCERPT_PREVIEW).trimEnd()}…`;
  return (
    <div className="ref-card" data-ref={`${turnId}-${n}`} style={{ "--i": n - 1 } as CSSProperties}>
      <span className="ref-n">[{n}]</span>
      <div>
        <p className="ref-paper">{s.paper_name}</p>
        {(s.section || s.page) && (
          <p className="ref-where">
            {s.section}
            {s.page ? `${s.section ? ", " : ""}p. ${s.page}` : ""}
          </p>
        )}
        <p className="ref-excerpt">
          <mark>{shown}</mark>
        </p>
        {long && (
          <button
            type="button"
            className="btn-text ref-toggle"
            onClick={() => setOpen((o) => !o)}
            aria-expanded={open}
          >
            {open ? "show less" : "show full passage"}
          </button>
        )}
      </div>
    </div>
  );
}

function References({ turn, n, live }: { turn: Turn; n: number; live: boolean }) {
  return (
    <>
      <p className="ref-head">
        <b>Q{n}</b>
        <span>{turn.question}</span>
      </p>
      {live && turn.sources.length === 0 ? (
        <>
          <div className="ref-skel"><i /><i /><i style={{ width: "80%" }} /></div>
          <div className="ref-skel"><i /><i style={{ width: "70%" }} /></div>
        </>
      ) : turn.sources.length > 0 ? (
        turn.sources.map((s) => <RefCard key={s.ref} s={s} turnId={turn.id} />)
      ) : (
        <p className="ref-none">
          {turn.error
            ? "No passages, the question didn’t complete."
            : "No passages cited. This answer didn’t need the papers."}
        </p>
      )}
    </>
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
      {done ? "copied" : "copy answer"}
    </button>
  );
}

interface TurnRowProps {
  turn: Turn;
  n: number;
  live: boolean;
  canAsk: boolean;
  linked: boolean;
  onHover: (turnId: string | null) => void;
  onRetry: (turn: Turn) => void;
}

/** One question and its answer, in both columns. Memoised: while an answer
 *  streams, only the row being written re-renders, not the whole transcript. */
const TurnRow = memo(function TurnRow({ turn, n, live, canAsk, linked, onHover, onRetry }: TurnRowProps) {
  const searching = live && turn.answer === null && !turn.error;
  const nums = citeNumbers(turn, live);
  const cite = (labels: string[], key: string): ReactNode => {
    // Two labels from one section share a number: show it once.
    const shown = [...new Set(labels.map((l) => nums.get(l)).filter((x): x is number => x !== undefined))];
    if (shown.length === 0) return null; // a label the server didn't recognise
    return (
      <sup key={key} className="cite">
        {shown.map((num, j) => (
          <button
            key={j}
            type="button"
            className="cite-n"
            disabled={live}
            onClick={() => jumpToRef(turn.id, num)}
            aria-label={`Reference ${num}`}
          >
            {num}
          </button>
        ))}
      </sup>
    );
  };
  const hover = {
    onMouseEnter: () => onHover(turn.id),
    onMouseLeave: () => onHover(null),
  };

  return (
    <div className={`turn${linked ? " linked" : ""}`}>
      <div className="cell cell-refs" {...hover}>
        <References turn={turn} n={n} live={live} />
      </div>

      <div className="cell cell-conv" {...hover}>
        <div className="msg-user">{turn.question}</div>

        <article className="msg-bot">
          <p className="who">
            <span>scholar</span>
            <span>Q{n}</span>
          </p>

          {searching ? (
            <Reading steps={turn.steps} />
          ) : (
            turn.steps.length > 0 && (
              <div className="trail">
                <details>
                  <summary>
                    <Chevron />
                    {turn.steps.length} step{turn.steps.length === 1 ? "" : "s"} taken
                  </summary>
                  <StepList steps={turn.steps} live={false} />
                </details>
              </div>
            )
          )}

          {turn.error ? (
            <div className="turn-error" role="alert">
              <span>{turn.error}</span>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={!canAsk}
                onClick={() => onRetry(turn)}
              >
                Try again
              </button>
            </div>
          ) : (
            turn.answer !== null && (
              <>
                <div className={`answer${live ? " streaming" : ""}`}>
                  <Markdown text={turn.answer} cite={cite} />
                </div>
                {!live && turn.sources.length > 0 && (
                  <div className="inline-refs">
                    {turn.sources.map((s) => (
                      <RefCard key={s.ref} s={s} turnId={turn.id} />
                    ))}
                  </div>
                )}
                {!live && (
                  <div className="turn-meta">
                    <span>
                      {turn.model && turn.model !== "cache" ? `answered by ${turn.model}` : "reused from an earlier answer"}
                      {turn.sources.length > 0 &&
                        `, ${turn.sources.length} passage${turn.sources.length === 1 ? "" : "s"}`}
                    </span>
                    <span className="turn-actions">
                      <CopyButton text={turn.answer} />
                    </span>
                  </div>
                )}
              </>
            )
          )}
        </article>
      </div>
    </div>
  );
});


export default function AskPanel({ papers, initialFocusId }: Props) {
  // One paper, or null for library mode (help finding papers).
  const [selected, setSelected] = useState<string | null>(initialFocusId ?? null);
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [models, setModels] = useState<ModelInfo | null>(null);
  const [linked, setLinked] = useState<string | null>(null);
  const [clearArmed, setClearArmed] = useState(false);
  const scrollerRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const donePapers = papers.filter((p) => p.status === "done");
  const selectedPaper = donePapers.find((p) => p.paper_id === selected) ?? null;
  const paperMode = selectedPaper !== null;
  const canAsk = !busy;

  // A paper removed or not ready any more falls back to library mode.
  // Not before the list has loaded, or a link to a paper would lose it.
  const listLoading = papers.length === 0;
  useEffect(() => {
    if (selected && !listLoading && !selectedPaper) setSelected(null);
  }, [selected, listLoading, selectedPaper]);

  // Each paper (and library mode) has its own saved conversation.
  const historyKey = selectedPaper?.paper_id ?? null;
  const waitForList = selected !== null && listLoading;
  useEffect(() => {
    if (waitForList) return;
    const c = new AbortController();
    setTurns([]);
    setClearArmed(false);
    // Keep anything asked while the history was loading.
    getHistory(historyKey, c.signal)
      .then((saved) => setTurns((prev) => [...saved, ...prev]))
      .catch(() => {});
    return () => c.abort();
  }, [historyKey, waitForList]);

  async function onClear() {
    if (!clearArmed) {
      setClearArmed(true);
      return;
    }
    setClearArmed(false);
    try {
      await clearHistory(historyKey);
      setTurns([]);
    } catch {
      // the turns stay on screen, which shows nothing was cleared
    }
  }

  useEffect(() => {
    const c = new AbortController();
    getModels(c.signal).then(setModels).catch(() => {});
    return () => c.abort();
  }, []);

  useEffect(() => {
    textareaRef.current?.focus();
  }, []);

  // Follow the newest turn while it streams.
  useEffect(() => {
    const el = scrollerRef.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [turns]);

  function grow() {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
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

  /** Asks `override` (a suggestion or a retry) or what's in the box. A retry
   *  passes the paper the question was first asked about. */
  async function handleSend(override?: string, paperOverride?: string | null) {
    const q = (override ?? question).trim();
    if (!q || !canAsk) return;
    const paperId = paperOverride !== undefined ? paperOverride : (selectedPaper?.paper_id ?? null);

    const id = newId();
    setTurns((prev) => [
      ...prev,
      { id, question: q, paperId, steps: [], answer: null, sources: [], model: null, error: null },
    ]);
    if (override === undefined) {
      setQuestion("");
      const ta = textareaRef.current;
      if (ta) ta.style.height = "auto";
    }
    setBusy(true);

    // The server gives each model attempt at most 35 s (primary, then
    // fallback), so this only fires if the server itself hangs.
    const abort = new AbortController();
    const tid = window.setTimeout(() => abort.abort(), 90_000);

    // Tokens arrive faster than the screen redraws. Collect them and add
    // them to the answer once per frame.
    let pending = "";
    let frame = 0;
    const flush = () => {
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
      if (!pending) return;
      const text = pending;
      pending = "";
      patchTurn(id, (t) => ({ ...t, answer: (t.answer ?? "") + text }));
    };

    try {
      await streamAskQuestion(
        q,
        paperId,
        (token) => {
          pending += token;
          if (!frame) frame = requestAnimationFrame(flush);
        },
        (sources, model) => {
          flush();
          patchTurn(id, (t) => ({ ...t, sources, model }));
        },
        (message) => {
          flush();
          patchTurn(id, (t) => ({ ...t, error: message }));
        },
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
      flush();
      window.clearTimeout(tid);
      setBusy(false);
      textareaRef.current?.focus();
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    void handleSend();
  }

  // Stable callbacks, so the memoised rows don't all re-render on each token.
  const sendRef = useRef(handleSend);
  useEffect(() => {
    sendRef.current = handleSend;
  });
  const onRetry = useCallback((t: Turn) => void sendRef.current(t.question, t.paperId), []);
  const onHover = useCallback((turnId: string | null) => {
    setLinked((cur) => (turnId === null ? null : turnId === cur ? cur : turnId));
  }, []);

  const placeholder = selectedPaper
    ? `Ask about ${selectedPaper.paper_title}`
    : "Describe your topic and Scholar will point you to papers in this library";

  const lastId = turns[turns.length - 1]?.id;

  return (
    <div className="ask-page">
      {/* The top bar: what to ask, and the models. */}
      <header className="polybar">
        <div className="mod mod-papers" role="radiogroup" aria-label="What to ask">
          <span className="mod-label">ask</span>
          <div className="chips">
            <button
              type="button"
              role="radio"
              className={`chip${!paperMode ? " on" : ""}`}
              aria-checked={!paperMode}
              title="Find papers in this library related to your topic"
              onClick={() => setSelected(null)}
            >
              {!paperMode && <Tick />}
              <span>library</span>
            </button>
            {papers.map((p) => {
              const isDone = p.status === "done";
              const on = isDone && p.paper_id === selected;
              return (
                <button
                  key={p.paper_id}
                  type="button"
                  role="radio"
                  className={`chip${on ? " on" : ""}`}
                  disabled={!isDone}
                  aria-checked={on}
                  title={
                    isDone
                      ? `${p.paper_title}${p.paper_authors ? `\n${p.paper_authors}` : ""}`
                      : `${p.paper_title} (${STATUS_LABEL[p.status] ?? p.status})`
                  }
                  onClick={() => setSelected(p.paper_id)}
                >
                  {on && <Tick />}
                  <span>{p.paper_title}</span>
                  {!isDone && <span>({STATUS_LABEL[p.status] ?? p.status})</span>}
                </button>
              );
            })}
          </div>
        </div>

        {models && (
          <div className="mod mod-models">
            <span className="mod-label">model</span>
            <b>{models.primary}</b>
            {models.fallback && (
              <>
                <span className="dim">backup</span>
                <b>{models.fallback}</b>
              </>
            )}
          </div>
        )}
      </header>

      {/* Column headings sit above the panels, apart from them. */}
      <div className="col-heads">
        <div className="col-head refs">
          <span><span className="addr">0x01</span>references</span>
          <span>
            {(() => {
              const total = turns.reduce((n, t) => n + t.sources.length, 0);
              return `${total} passage${total === 1 ? "" : "s"}`;
            })()}
          </span>
        </div>
        <div className="col-head conv">
          <span><span className="addr">0x02</span>conversation</span>
          <span className="conv-meta">
            {selectedPaper ? "one paper" : `library, ${donePapers.length} paper${donePapers.length === 1 ? "" : "s"}`}
            {turns.length > 0 && !busy && (
              <button
                type="button"
                className={`btn-text${clearArmed ? " danger" : ""}`}
                onClick={() => void onClear()}
                onBlur={() => setClearArmed(false)}
              >
                {clearArmed ? "confirm clear" : "clear chat"}
              </button>
            )}
          </span>
        </div>
      </div>

      {/* Two panels that scroll together. */}
      <section className="workspace">
        <div className="paper panel-bg refs" aria-hidden="true" />

        <div className="scroller" ref={scrollerRef}>
          <div className="rows">
            {turns.length === 0 ? (
              <div className="turn">
                <div className="cell cell-refs">
                  <div className="refs-empty">
                    <svg width="52" height="40" viewBox="0 0 52 40" fill="none" aria-hidden="true">
                      <rect x="1" y="5" width="24" height="32" rx="2" stroke="currentColor" />
                      <rect x="14" y="1" width="24" height="32" rx="2" fill="#181818" stroke="currentColor" />
                      <path d="M19 10h14M19 15h14M19 20h9" stroke="currentColor" />
                      <path d="M19 25h12" stroke="#e3b341" strokeWidth="3" opacity=".6" />
                    </svg>
                    The passages an answer cites appear here, numbered to
                    match the answer. Click a number to jump to its passage.
                  </div>
                </div>
                <div className="cell cell-conv">
                  <div className="chat-empty">
                    <h2>
                      {paperMode
                        ? "What would you like to know about this paper?"
                        : "What are you working on?"}
                    </h2>
                    <p>
                      {paperMode
                        ? "Answers come only from this paper, with every claim numbered. Pick another paper above, or try one of these."
                        : "Scholar points you to papers in this library and says why each fits. It never searches the web. Pick a paper above to ask about it directly."}
                    </p>
                    <div className="suggestions">
                      {suggestionsFor(paperMode).map((s, i) => (
                        <button
                          key={s.q}
                          type="button"
                          className="suggestion"
                          style={{ "--i": i } as CSSProperties}
                          disabled={!canAsk}
                          onClick={() => void handleSend(s.q)}
                        >
                          {s.q}
                          <span>{s.hint}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            ) : (
              turns.map((turn, idx) => (
                <TurnRow
                  key={turn.id}
                  turn={turn}
                  n={idx + 1}
                  live={busy && turn.id === lastId}
                  canAsk={canAsk}
                  linked={linked === turn.id}
                  onHover={onHover}
                  onRetry={onRetry}
                />
              ))
            )}
          </div>
        </div>

        <div className="composer">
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
              maxLength={2000}
              placeholder={placeholder}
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
      </section>
    </div>
  );
}
