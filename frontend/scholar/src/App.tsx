import { useCallback, useEffect, useState } from "react";
import AskPanel from "./components/AskPanel";
import BrandMark from "./components/BrandMark";
import FeedbackDialog from "./components/FeedbackDialog";
import HeroDemo from "./components/HeroDemo";
import IndexForm from "./components/IndexForm";
import Library from "./components/Library";
import { getAllPapers } from "./api";
import { useIndexPolling } from "./hooks/useIndexPolling";
import type { PaperPatch } from "./hooks/useIndexPolling";
import type { Paper } from "./types";
import "./styles.css";

type View = "home" | "ask";

const STEPS = [
  {
    title: "Upload",
    body: "The PDF is accepted at once and indexed in the background, so you can keep adding papers while earlier ones are processed.",
  },
  {
    title: "Split into passages",
    body: "The text is read in order and cut into overlapping passages, so no sentence loses the context around it.",
  },
  {
    title: "Keep the title page whole",
    body: "Title, authors and affiliations are stored together. Ask who wrote a paper and you get the authors, not the abstract.",
    key: true,
  },
  {
    title: "Answer with sources",
    body: "Scholar searches the passages, answers only from what it finds, and shows each passage next to the answer it supports.",
  },
];

function SectionTitle({ addr, children }: { addr: string; children: string }) {
  return (
    <h2 className="section-title">
      <span className="addr">{addr}</span> {children} <span className="rule" />
    </h2>
  );
}

export default function App() {
  const [papers, setPapers] = useState<Paper[]>([]);
  const [view, setView] = useState<View>("home");
  const [askFocusId, setAskFocusId] = useState<string | undefined>();
  const [feedbackOpen, setFeedbackOpen] = useState(false);

  const updatePaper = useCallback((paperId: string, patch: PaperPatch) => {
    setPapers((prev) => {
      let changed = false;
      const next = prev.map((p) => {
        if (p.paper_id !== paperId) return p;
        const merged = { ...p, ...patch };
        if (
          merged.status === p.status &&
          merged.chunks === p.chunks &&
          merged.error === p.error
        ) {
          return p;
        }
        changed = true;
        return merged;
      });
      return changed ? next : prev;
    });
  }, []);

  // Load papers already on the server so the library is filled on first visit.
  useEffect(() => {
    const controller = new AbortController();
    getAllPapers(controller.signal)
      .then((serverPapers) => {
        if (serverPapers.length > 0) setPapers(serverPapers);
      })
      .catch(() => {}); // server may be unavailable; the empty state covers it
    return () => controller.abort();
  }, []);

  useIndexPolling(papers, updatePaper);

  function onAccepted(paper: Paper) {
    setPapers((prev) => [paper, ...prev]);
  }

  function onDismiss(paperId: string) {
    setPapers((prev) => prev.filter((p) => p.paper_id !== paperId));
  }

  function openAsk(paperId?: string) {
    setAskFocusId(paperId);
    setView("ask");
    window.scrollTo({ top: 0, behavior: "instant" as ScrollBehavior });
  }

  function goHome() {
    setView("home");
    setAskFocusId(undefined);
  }

  const ready = papers.filter((p) => p.status === "done").length;

  if (view === "ask") {
    return <AskPanel papers={papers} initialFocusId={askFocusId} onBack={goHome} />;
  }

  return (
    <div className="home-page">
      <header className="nav">
        <div className="wrap">
          <div className="nav-inner">
            <a className="brand" href="#top">
              <BrandMark />
              Scholar
            </a>
            <nav className="nav-links" aria-label="Main">
              <a href="#library">~/library</a>
              <a href="#how">~/how-it-works</a>
              <button
                className="btn btn-primary btn-sm"
                type="button"
                onClick={() => openAsk()}
                disabled={ready === 0}
                title={ready === 0 ? "Add a paper first" : undefined}
              >
                Ask your papers
              </button>
            </nav>
          </div>
        </div>
      </header>

      <main id="top">
        <section className="section hero-section">
          <span className="watermark" aria-hidden="true">0x00</span>
          <div className="wrap hero">
            <div>
              <h1>
                <span>Ask your papers.</span>
                <span>Check every answer.</span>
              </h1>
              <p className="hero-lede">
                Upload research papers as PDFs and ask about them in plain
                language. Scholar answers only from your papers and shows the
                passage each answer came from.
              </p>
              <div className="hero-actions">
                {ready > 0 ? (
                  <>
                    <button className="btn btn-primary" type="button" onClick={() => openAsk()}>
                      Ask your papers
                    </button>
                    <a className="btn btn-quiet" href="#add">
                      Add a paper
                    </a>
                  </>
                ) : (
                  <a className="btn btn-primary" href="#add">
                    Add your first paper
                  </a>
                )}
              </div>
              <p className="hero-note">
                {ready > 0
                  ? `${ready} paper${ready === 1 ? " is" : "s are"} ready to ask`
                  : "Text-based PDFs up to 10 MB"}
              </p>
            </div>
            <HeroDemo />
          </div>
        </section>

        <section className="section" id="library">
          <span className="watermark" aria-hidden="true">0x01</span>
          <div className="wrap">
            <SectionTitle addr="0x01">library</SectionTitle>
            <div className="library-grid">
              <IndexForm onAccepted={onAccepted} />
              <Library
                papers={papers}
                onDismiss={onDismiss}
                onAskAll={() => openAsk()}
                onAskPaper={(id) => openAsk(id)}
              />
            </div>
          </div>
        </section>

        <section className="section" id="how">
          <span className="watermark" aria-hidden="true">0x02</span>
          <div className="wrap">
            <SectionTitle addr="0x02">how it works</SectionTitle>
            <article className="paper method">
              <div className="paper-running">
                <span>Scholar</span>
                <span>Method</span>
              </div>
              <h3 className="method-title">From PDF to a Cited Answer</h3>
              <p className="method-sub">Four steps, run for every paper you add</p>
              <div className="method-abstract">
                <h3>Abstract</h3>
                <p>
                  Scholar is a question-answering tool for research papers. It
                  indexes each PDF into passages, keeps the title page intact,
                  and answers questions using only those passages. Every answer
                  is shown with the passages it relies on, so it can be checked
                  against the paper.
                </p>
              </div>
              <ol>
                {STEPS.map((s) => (
                  <li key={s.title} className={s.key ? "key" : undefined}>
                    <h4>{s.title}</h4>
                    <p>{s.body}</p>
                  </li>
                ))}
              </ol>
              <p className="method-note">
                <span>†</span>The step most tools skip, and the reason questions
                about authorship land.
              </p>
              <p className="method-pageno">1</p>
            </article>
          </div>
        </section>
      </main>

      <footer className="footer">
        <div className="wrap">
          <div className="footer-bar">
            <span className="brand">
              <BrandMark />
              Scholar
            </span>
            <div className="footer-right">
              <span>Answers are only as good as the papers behind them.</span>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => setFeedbackOpen(true)}
              >
                Give feedback
              </button>
            </div>
          </div>
        </div>
      </footer>

      <FeedbackDialog open={feedbackOpen} onClose={() => setFeedbackOpen(false)} />
    </div>
  );
}
