import { useCallback, useEffect, useState } from "react";
import AskPanel from "./components/AskPanel";
import AuthCard from "./components/AuthCard";
import BrandMark from "./components/BrandMark";
import EvalResults from "./components/EvalResults";
import FeedbackDialog from "./components/FeedbackDialog";
import HeroDemo from "./components/HeroDemo";
import HowItWorks from "./components/HowItWorks";
import IndexForm from "./components/IndexForm";
import Library from "./components/Library";
import MetricsPanel from "./components/MetricsPanel";
import SearchPanel from "./components/SearchPanel";
import { getAllPapers, getMe, recordVisit, removePaper, setUnauthorizedHandler, signOut } from "./api";
import { useIndexPolling } from "./hooks/useIndexPolling";
import type { PaperPatch } from "./hooks/useIndexPolling";
import type { Paper, User } from "./types";
import "./styles.css";

type View = "home" | "ask";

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
  const [navSplit, setNavSplit] = useState(false);
  // undefined while checking the session cookie, null when signed out.
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [authReason, setAuthReason] = useState<string | undefined>();

  // Count a page view each time the page or the ask view is shown.
  useEffect(() => {
    recordVisit(view);
  }, [view]);

  // The nav arrives as one bar and comes apart into three modules.
  useEffect(() => {
    if (view !== "home") return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    setNavSplit(false);
    const id = window.setTimeout(() => setNavSplit(true), reduced ? 0 : 700);
    return () => window.clearTimeout(id);
  }, [view]);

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

  // Who is signed in? The session is an HttpOnly cookie, so ask the server.
  useEffect(() => {
    const controller = new AbortController();
    getMe(controller.signal)
      .then(setUser)
      .catch(() => setUser(null)); // server unavailable: show sign-in
    return () => controller.abort();
  }, []);

  // Any 401 means the session ended: drop to the sign-in card.
  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      setPapers([]);
      setView("home");
      setAuthReason("Your session ended. Sign in again to continue.");
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  // Load the library once signed in.
  useEffect(() => {
    if (!user) return;
    const controller = new AbortController();
    getAllPapers(controller.signal)
      .then(setPapers)
      .catch(() => {}); // server may be unavailable; the empty state covers it
    return () => controller.abort();
  }, [user]);

  useIndexPolling(papers, updatePaper);

  function onAccepted(paper: Paper) {
    setPapers((prev) => [paper, ...prev]);
  }

  async function onRemove(paperId: string) {
    await removePaper(paperId);
    setPapers((prev) => prev.filter((p) => p.paper_id !== paperId));
  }

  function onSignedIn(u: User) {
    setAuthReason(undefined);
    setUser(u);
  }

  async function onSignOut() {
    await signOut();
    setUser(null);
    setPapers([]);
    setView("home");
  }

  function openAsk(paperId?: string) {
    if (!user) {
      setAuthReason("Sign in to ask questions.");
      document.getElementById("library")?.scrollIntoView({ behavior: "smooth" });
      return;
    }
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
      <header className={`nav${navSplit ? " split" : ""}`}>
        <div className="wrap">
          <div className="nav-inner">
            <div className="nav-bg" aria-hidden="true" />
            <div className="nav-mod nav-mod-brand">
              <a className="brand" href="#top">
                <BrandMark />
                Scholar
              </a>
            </div>
            <nav className="nav-mod nav-mod-links nav-links" aria-label="Main">
              <a href="#library">~/library</a>
              {user && <a href="#search">~/search</a>}
              <a href="#how">~/how-it-works</a>
              <a href="#evaluation">~/evaluation</a>
              {user?.is_admin && <a href="#metrics">~/metrics</a>}
            </nav>
            <div className="nav-mod nav-mod-cta">
              {user ? (
                <>
                  <span className="nav-user" title={user.email}>{user.username}</span>
                  <button className="btn-text nav-signout" type="button" onClick={() => void onSignOut()}>
                    sign out
                  </button>
                  <button
                    className="btn btn-primary btn-sm"
                    type="button"
                    onClick={() => openAsk()}
                    disabled={ready === 0}
                    title={ready === 0 ? "Add a paper first" : undefined}
                  >
                    Ask your papers
                  </button>
                </>
              ) : (
                <a className="btn btn-primary btn-sm" href="#library">
                  Sign in
                </a>
              )}
            </div>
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
                Upload research papers as PDFs and ask about one in plain
                language. Scholar answers only from that paper and numbers
                every claim with the passage it came from.
              </p>
              <div className="hero-actions">
                {!user ? (
                  <a className="btn btn-primary" href="#library">
                    Sign in to start
                  </a>
                ) : ready > 0 ? (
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
            {user === undefined ? (
              <p className="dim">Checking your session…</p>
            ) : user === null ? (
              <div className="auth-wrap">
                <AuthCard onSignedIn={onSignedIn} reason={authReason} />
              </div>
            ) : (
              <div className="library-grid">
                <IndexForm onAccepted={onAccepted} />
                <Library
                  papers={papers}
                  onRemove={onRemove}
                  onAskLibrary={() => openAsk()}
                  onAskPaper={(id) => openAsk(id)}
                />
              </div>
            )}
          </div>
        </section>

        {user && (
          <section className="section" id="search">
            <span className="watermark" aria-hidden="true">0x02</span>
            <div className="wrap">
              <SectionTitle addr="0x02">semantic search</SectionTitle>
              <SearchPanel papers={papers} onAskPaper={(id) => openAsk(id)} />
            </div>
          </section>
        )}

        <section className="section" id="how">
          <span className="watermark" aria-hidden="true">0x03</span>
          <div className="wrap">
            <SectionTitle addr="0x03">how it works</SectionTitle>
            <HowItWorks />
          </div>
        </section>

        <section className="section" id="evaluation">
          <span className="watermark" aria-hidden="true">0x04</span>
          <div className="wrap">
            <SectionTitle addr="0x04">evaluation</SectionTitle>
            <EvalResults />
          </div>
        </section>

        {user?.is_admin && (
          <section className="section" id="metrics">
            <span className="watermark" aria-hidden="true">0x05</span>
            <div className="wrap">
              <SectionTitle addr="0x05">metrics</SectionTitle>
              <MetricsPanel />
            </div>
          </section>
        )}
      </main>

      <footer className="footer">
        <div className="footer-inner">
          <div className="footer-left">
            <span className="brand">
              <BrandMark />
              Scholar
            </span>
            <span className="footer-credit">
              Made with <span className="heart" aria-label="love">♥</span> by Claude and Ritesh
            </span>
          </div>
          <span className="footer-theme">
            <span className="addr">theme</span> Research Paper Modern Dark
          </span>
          <div className="footer-right">
            <span className="footer-tag">Answers are only as good as the papers behind them.</span>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => setFeedbackOpen(true)}
            >
              Give feedback
            </button>
          </div>
        </div>
      </footer>

      <FeedbackDialog open={feedbackOpen} onClose={() => setFeedbackOpen(false)} />
    </div>
  );
}
