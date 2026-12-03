import { useCallback, useEffect, useState } from "react";
import AskPanel from "./components/AskPanel";
import BrandMark from "./components/BrandMark";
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
    body: "The PDF is accepted right away and indexed in the background, so you can keep adding papers.",
  },
  {
    title: "Split into passages",
    body: "The text is read in order and cut into overlapping passages, so no sentence loses its context.",
  },
  {
    title: "Keep the title page whole",
    body: "Title, authors and affiliations stay together. Ask who wrote a paper and you get the authors, not the abstract.",
    key: true,
  },
  {
    title: "Answer with sources",
    body: "When you ask, Scholar searches the passages, answers from what it finds, and shows you where each answer came from.",
  },
];

function useScrolled(threshold = 8): boolean {
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > threshold);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, [threshold]);
  return scrolled;
}

export default function App() {
  const [papers, setPapers] = useState<Paper[]>([]);
  const [view, setView] = useState<View>("home");
  const [askFocusId, setAskFocusId] = useState<string | undefined>();
  const scrolled = useScrolled();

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

  /* ── Ask page ── */
  if (view === "ask") {
    return (
      <AskPanel papers={papers} initialFocusId={askFocusId} onBack={goHome} />
    );
  }

  /* ── Home page ── */
  return (
    <div className="home-page">
      <header className={`nav${scrolled ? " scrolled" : ""}`}>
        <div className="wrap nav-inner">
          <a className="brand" href="#top">
            <BrandMark />
            Scholar
          </a>
          <nav className="nav-links" aria-label="Main">
            <a href="#library">Library</a>
            <a href="#how">How it works</a>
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
      </header>

      <main id="top">
        <section className="wrap hero">
          <div>
            <h1>
              Ask your papers.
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
                  <button
                    className="btn btn-primary"
                    type="button"
                    onClick={() => openAsk()}
                  >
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
                ? `${ready} paper${ready === 1 ? " is" : "s are"} ready to ask.`
                : "Text-based PDFs up to 10 MB."}
            </p>
          </div>

          <HeroDemo />
        </section>

        <section className="section" id="library">
          <div className="wrap">
            <div className="section-head">
              <h2>Your library</h2>
              <p>
                Add papers on the left. Each one is indexed in the background,
                and you can ask about it as soon as it’s ready, on its own or
                together with the rest.
              </p>
            </div>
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
          <div className="wrap">
            <div className="section-head">
              <h2>How it works</h2>
              <p>
                Four steps from PDF to answer. The third is the one most tools
                skip, and the reason questions about authorship land.
              </p>
            </div>
            <ol className="steps">
              {STEPS.map((step, i) => (
                <li className={`step${step.key ? " key" : ""}`} key={step.title}>
                  <div className="step-n" aria-hidden="true">
                    {i + 1}
                  </div>
                  <h3>{step.title}</h3>
                  <p>{step.body}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>
      </main>

      <footer className="footer">
        <div className="wrap">
          <span>Scholar</span>
          <span>Answers are only as good as the papers behind them.</span>
        </div>
      </footer>
    </div>
  );
}
