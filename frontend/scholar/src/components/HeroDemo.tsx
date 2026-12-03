import { useEffect, useState } from "react";

type Phase = "idle" | "ask" | "search" | "mark" | "answer" | "done";

const QUESTION = "Which datasets did the authors evaluate on?";
const ANSWER =
  "They evaluated on NarrativeQA and QASPER, and report F1 on both.";

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/**
 * A short, self-playing example of what Scholar does: a question comes in,
 * the passage that answers it gets highlighted on the page, and the answer
 * is written out with a footnote pointing back to that passage.
 */
export default function HeroDemo() {
  const [run, setRun] = useState(0);
  const [phase, setPhase] = useState<Phase>("idle");
  const [typed, setTyped] = useState(0);

  useEffect(() => {
    if (prefersReducedMotion()) {
      setPhase("done");
      setTyped(ANSWER.length);
      return;
    }

    setPhase("idle");
    setTyped(0);
    const timers: number[] = [];
    const at = (ms: number, fn: () => void) =>
      timers.push(window.setTimeout(fn, ms));

    at(500, () => setPhase("ask"));
    at(1200, () => setPhase("search"));
    at(2200, () => setPhase("mark"));
    at(3300, () => {
      setPhase("answer");
      let i = 0;
      const tick = window.setInterval(() => {
        i += 2;
        setTyped(Math.min(i, ANSWER.length));
        if (i >= ANSWER.length) {
          window.clearInterval(tick);
          setPhase("done");
        }
      }, 28);
      timers.push(tick);
    });

    return () => timers.forEach((t) => {
      window.clearTimeout(t);
      window.clearInterval(t);
    });
  }, [run]);

  const writing = phase === "answer";
  const showAnswer = phase === "answer" || phase === "done";

  return (
    <figure className="demo" data-phase={phase} aria-label="Example of a cited answer">
      <div className="demo-sheet" aria-hidden="true">
        <p className="ds-title">Sparse Retrieval for Long-Context Question Answering</p>
        <p className="ds-authors">M. Rao, L. Chen and A. Iyer</p>
        <p className="ds-heading">4  Experiments</p>
        <p className="ds-body">
          We compare dense and sparse retrievers under a fixed context budget
          of 4,096 tokens.{" "}
          <span className="ds-mark">
            We evaluate on NarrativeQA and QASPER, reporting token-level F1 on
            the held-out test splits.
          </span>
          <span className="ds-fn">1</span> Baselines are re-run with the
          authors’ released checkpoints.
        </p>
        <div className="ds-lines">
          <i style={{ width: "96%" }} />
          <i style={{ width: "88%" }} />
          <i style={{ width: "92%" }} />
          <i style={{ width: "54%" }} />
        </div>
      </div>

      <div className="demo-chat">
        <p className="dc-q">{QUESTION}</p>
        <div className="dc-step">
          <span className="spinner" aria-hidden="true" />
          Searching the paper for datasets
        </div>
        <p className="dc-a" aria-live="off">
          {showAnswer && ANSWER.slice(0, typed)}
          {showAnswer && typed >= ANSWER.length && <sup>1</sup>}
          {writing && <span className="caret" aria-hidden="true" />}
        </p>
        <div className="dc-foot">
          <span>
            Source: <b>Section 4, Experiments</b>
          </span>
          <button
            type="button"
            className="dc-replay"
            onClick={() => setRun((r) => r + 1)}
          >
            Play again
          </button>
        </div>
      </div>
    </figure>
  );
}
