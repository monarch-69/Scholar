import { useEffect, useState } from "react";

type Phase = "idle" | "ask" | "search" | "mark" | "answer" | "done";

const QUESTION = "Which datasets did the authors evaluate on?";
const ANSWER = "They evaluated on NarrativeQA and QASPER, and report F1 on both.";

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/**
 * A self-playing example of what Scholar does:
 * the question is typed, a search beam runs down the page, the passage that
 * answers it is highlighted, and the answer is written with a footnote that
 * ripples together with the one on the page.
 */
export default function HeroDemo() {
  const [run, setRun] = useState(0);
  const [phase, setPhase] = useState<Phase>("idle");
  const [asked, setAsked] = useState(0);
  const [typed, setTyped] = useState(0);

  useEffect(() => {
    if (prefersReducedMotion()) {
      setPhase("done");
      setAsked(QUESTION.length);
      setTyped(ANSWER.length);
      return;
    }

    setPhase("idle");
    setAsked(0);
    setTyped(0);
    const timeouts: number[] = [];
    const intervals: number[] = [];
    const at = (ms: number, fn: () => void) => timeouts.push(window.setTimeout(fn, ms));
    const type = (len: number, set: (n: number) => void, step: number, done: () => void) => {
      let i = 0;
      const id = window.setInterval(() => {
        i += step;
        set(Math.min(i, len));
        if (i >= len) {
          window.clearInterval(id);
          done();
        }
      }, 30);
      intervals.push(id);
    };

    at(500, () => {
      setPhase("ask");
      type(QUESTION.length, setAsked, 1, () =>
        at(250, () => {
          setPhase("search");
          at(1100, () => {
            setPhase("mark");
            at(1000, () => {
              setPhase("answer");
              type(ANSWER.length, setTyped, 2, () => setPhase("done"));
            });
          });
        }),
      );
    });

    return () => {
      timeouts.forEach((t) => window.clearTimeout(t));
      intervals.forEach((t) => window.clearInterval(t));
    };
  }, [run]);

  const asking = phase === "ask";
  const writing = phase === "answer";
  const showAnswer = phase === "answer" || phase === "done";
  const searching = phase === "search" || phase === "mark";

  return (
    <figure className="demo" data-phase={phase} aria-label="Example of a cited answer">
      <div className="paper demo-sheet" aria-hidden="true">
        <div className="ds-scan" />
        <div className="paper-running ds-running">
          <span>Rao, Chen and Iyer</span>
          <span>Long-Context QA</span>
        </div>
        <p className="ds-title">Sparse Retrieval for Long-Context Question Answering</p>
        <p className="ds-authors">M. Rao, L. Chen and A. Iyer</p>
        <p className="ds-heading">
          <b>4</b>Experiments
        </p>
        <p className="ds-body">
          We compare dense and sparse retrievers under a fixed context budget
          of 4,096 tokens.{" "}
          <span className="ds-mark">
            We evaluate on NarrativeQA and QASPER, reporting token-level F1 on
            the held-out test splits.
          </span>
          <span className="fn ds-fn">1</span> Baselines are re-run with the
          authors’ released checkpoints.
        </p>
        <div className="ds-lines">
          <i style={{ width: "96%" }} />
          <i style={{ width: "88%" }} />
          <i style={{ width: "62%" }} />
        </div>
      </div>

      <div className="demo-card demo-user" aria-hidden="true">
        <span className="who">you</span>
        {QUESTION.slice(0, asked)}
        {asking && <span className="caret" />}
      </div>

      <div className="demo-card demo-result">
        <p className="dr-who">scholar</p>
        {searching && (
          <div className="dr-step">
            <span className="spinner" aria-hidden="true" />
            {phase === "search" ? "Searching section 4" : "Found a passage"}
          </div>
        )}
        {(showAnswer || phase === "idle" || phase === "ask") && (
          <p className="dr-a">
            {showAnswer && ANSWER.slice(0, typed)}
            {showAnswer && typed >= ANSWER.length && <span className="fn">1</span>}
            {writing && <span className="caret" aria-hidden="true" />}
          </p>
        )}
        <div className="dr-foot">
          <span>Source: section 4, Experiments</span>
          <button type="button" className="btn-text" onClick={() => setRun((r) => r + 1)}>
            Play again
          </button>
        </div>
      </div>
    </figure>
  );
}
