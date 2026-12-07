import { useCallback, useEffect, useRef, useState } from "react";
import AccountDialog from "./components/AccountDialog";
import AskPanel from "./components/AskPanel";
import AuthPage from "./components/AuthPage";
import BrandMark from "./components/BrandMark";
import { ConfirmEmailPage, ResetPage, VerifyPage } from "./components/EmailPages";
import EvalResults from "./components/EvalResults";
import FeedbackDialog from "./components/FeedbackDialog";
import HeroDemo from "./components/HeroDemo";
import HowItWorks from "./components/HowItWorks";
import IndexForm from "./components/IndexForm";
import Library from "./components/Library";
import MetricsPanel from "./components/MetricsPanel";
import SearchPanel from "./components/SearchPanel";
import Sidebar from "./components/Sidebar";
import SummaryReview from "./components/SummaryReview";
import {
  getAllPapers,
  getMe,
  getPublicLibrary,
  recordVisit,
  removePaper,
  setUnauthorizedHandler,
  signOut,
} from "./api";
import { useIndexPolling } from "./hooks/useIndexPolling";
import type { PaperPatch } from "./hooks/useIndexPolling";
import { Link, askPath, navigate, signInPath, useRoute } from "./router";
import type { Paper, User } from "./types";
import "./styles.css";

function SectionTitle({ addr, children }: { addr: string; children: string }) {
  return (
    <h2 className="section-title">
      <span className="addr">{addr}</span> {children} <span className="rule" />
    </h2>
  );
}

const here = () => window.location.pathname + window.location.search;
const SIDEBAR_KEY = "scholar.sidebar";

// Collapsed unless opened before: open, it covers the left of the page.
function startCollapsed(): boolean {
  try {
    return localStorage.getItem(SIDEBAR_KEY) !== "open";
  } catch {
    return true; // storage blocked
  }
}

export default function App() {
  const route = useRoute();
  const [papers, setPapers] = useState<Paper[]>([]);
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [navSplit, setNavSplit] = useState(false);
  // undefined while checking the session cookie, null when signed out.
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [authReason, setAuthReason] = useState<string | undefined>();
  const [reviewId, setReviewId] = useState<string | null>(null);
  const prompted = useRef(new Set<string>());
  const [collapsed, setCollapsed] = useState(startCollapsed);

  function toggleSidebar() {
    setCollapsed((c) => {
      try {
        localStorage.setItem(SIDEBAR_KEY, c ? "open" : "collapsed");
      } catch {
        // not saved; it still toggles for this visit
      }
      return !c;
    });
  }

  // Count a page view each time a page is shown.
  useEffect(() => {
    recordVisit(route.page);
  }, [route.page]);

  // The nav arrives as one bar and comes apart into three modules.
  useEffect(() => {
    if (route.page !== "home") return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    setNavSplit(false);
    const id = window.setTimeout(() => setNavSplit(true), reduced ? 0 : 700);
    return () => window.clearTimeout(id);
  }, [route.page]);

  const updatePaper = useCallback((paperId: string, patch: PaperPatch) => {
    setPapers((prev) => {
      let changed = false;
      const next = prev.map((p) => {
        if (p.paper_id !== paperId) return p;
        const merged = { ...p, ...patch };
        if (
          merged.status === p.status &&
          merged.chunks === p.chunks &&
          merged.error === p.error &&
          merged.paper_summary === p.paper_summary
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
      .catch(() => setUser(null)); // server unavailable: treat as signed out
    return () => controller.abort();
  }, []);

  // Any 401 means the session ended: go to sign-in, then come back here.
  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      setAuthReason("Your session ended. Sign in again to continue.");
      navigate(signInPath(here()), { replace: true });
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  // The library: everything you can see when signed in, or the public list.
  useEffect(() => {
    if (user === undefined || user?.email_verified === false) return;
    const controller = new AbortController();
    (user ? getAllPapers(controller.signal) : getPublicLibrary(controller.signal))
      .then(setPapers)
      .catch(() => {}); // server may be unavailable; the empty state covers it
    return () => controller.abort();
  }, [user]);

  // Pages that need (or skip) sign-in.
  useEffect(() => {
    if (route.page === "signin" && user) navigate(route.next, { replace: true });
    if ((route.page === "ask" || route.page === "papers" || route.page === "metrics") && user === null) {
      setAuthReason(route.page === "ask" ? "Sign in to ask questions about the papers." : "Sign in to continue.");
      navigate(signInPath(here()), { replace: true });
    }
    if (route.page === "metrics" && user && !user.is_admin) navigate("/", { replace: true });
  }, [route, user]);

  // A paper of yours that is waiting for its summary to be checked opens
  // the review dialog, once per paper per visit.
  useEffect(() => {
    if (reviewId || !user) return;
    const waiting = papers.find((p) => p.status === "review" && p.can_remove && !prompted.current.has(p.paper_id));
    if (waiting) {
      prompted.current.add(waiting.paper_id);
      setReviewId(waiting.paper_id);
    }
  }, [papers, reviewId, user]);

  useIndexPolling(papers, updatePaper);

  function onAccepted(paper: Paper) {
    // You uploaded it, so you can review and remove it.
    setPapers((prev) => [{ ...paper, can_remove: true, mine: true }, ...prev]);
  }

  async function onRemove(paperId: string) {
    await removePaper(paperId);
    setPapers((prev) => prev.filter((p) => p.paper_id !== paperId));
  }

  function onSummaryAccepted(paperId: string, summary: string) {
    updatePaper(paperId, { status: "done", paper_summary: summary });
    setReviewId(null);
  }

  function onSignedIn(u: User) {
    setAuthReason(undefined);
    setUser(u);
    navigate(route.page === "signin" ? route.next : "/", { replace: true });
  }

  /** After the emailed link is clicked: ask the server again, then go in. */
  function refreshUser() {
    getMe()
      .then(setUser)
      .catch(() => {})
      .finally(() => navigate("/", { replace: true }));
  }

  async function onSignOut() {
    await signOut();
    setUser(null);
    navigate("/");
  }

  /** Ask about one paper, or (no id) find papers for a topic. Visitors who
   *  aren't signed in go to sign-in first and come back here after. */
  function openAsk(paperId?: string) {
    const to = askPath(paperId);
    if (user) {
      navigate(to);
      return;
    }
    setAuthReason(paperId ? "Sign in to ask about this paper." : "Sign in to find papers for your topic.");
    navigate(signInPath(to));
  }

  const reviewPaper = reviewId ? papers.find((p) => p.paper_id === reviewId) : undefined;
  const review = reviewPaper && (
    <SummaryReview paper={reviewPaper} onAccepted={onSummaryAccepted} onClose={() => setReviewId(null)} />
  );

  if (route.page === "signin") {
    return <AuthPage mode={route.mode} reason={authReason} onSignedIn={onSignedIn} />;
  }
  // Pages opened from an email; they work signed in or not.
  if (route.page === "reset") return <ResetPage token={route.token} />;
  if (route.page === "verify") return <VerifyPage token={route.token} onVerified={refreshUser} />;

  const footer = (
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
          <span className="footer-tag">Beta: answers can be wrong, so check them against their passages.</span>
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setFeedbackOpen(true)}>
            Give feedback
          </button>
        </div>
      </div>
    </footer>
  );
  const feedback = <FeedbackDialog open={feedbackOpen} onClose={() => setFeedbackOpen(false)} />;

  if (user === undefined || (user === null && route.page !== "home")) {
    return <div className="page-loading">Checking your session…</div>;
  }

  // Signed in: a dashboard with the sidebar. The landing page's hero, how it
  // works and evaluation are for visitors only.
  if (user?.email_verified === false) {
    return <ConfirmEmailPage user={user} onConfirmed={setUser} onSignOut={() => void onSignOut()} />;
  }

  if (user) {
    const ready = papers.filter((p) => p.status === "done");
    let page;
    if (route.page === "ask") {
      page = <AskPanel papers={papers} initialFocusId={route.paper ?? undefined} />;
    } else {
      page = (
        <main className="dash-page">
          <div className="wrap">
            {route.page === "papers" ? (
              <>
                <SectionTitle addr="0x02">your papers</SectionTitle>
                <div className="library-grid">
                  <IndexForm onAccepted={onAccepted} />
                  <Library
                    papers={papers.filter((p) => p.mine)}
                    signedIn
                    own
                    onOpen={(id) => openAsk(id)}
                    onFindRelated={() => openAsk()}
                    onRemove={onRemove}
                    onReview={setReviewId}
                  />
                </div>
              </>
            ) : route.page === "metrics" ? (
              <>
                <SectionTitle addr="0x03">metrics</SectionTitle>
                {user.is_admin && <MetricsPanel />}
              </>
            ) : (
              <>
                <SectionTitle addr="0x01">library</SectionTitle>
                <Library
                  papers={ready}
                  signedIn
                  onOpen={(id) => openAsk(id)}
                  onFindRelated={() => openAsk()}
                  onRemove={onRemove}
                  onReview={setReviewId}
                  search={<SearchPanel papers={ready} onAskPaper={(id) => openAsk(id)} />}
                />
              </>
            )}
          </div>
          {footer}
        </main>
      );
    }
    return (
      <div className={`dash${collapsed ? " collapsed" : ""}`}>
        <Sidebar
          user={user}
          page={route.page}
          collapsed={collapsed}
          onToggle={toggleSidebar}
          onFeedback={() => setFeedbackOpen(true)}
          onSignOut={() => void onSignOut()}
          onAccount={() => setAccountOpen(true)}
        />
        <div className="dash-main">{page}</div>
        {feedback}
        {accountOpen && <AccountDialog user={user} onClose={() => setAccountOpen(false)} />}
        {review}
      </div>
    );
  }

  const ready = papers.filter((p) => p.status === "done").length;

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
              <a href="#how">~/how-it-works</a>
              <a href="#library">~/library</a>
              <a href="#evaluation">~/evaluation</a>
            </nav>
            <div className="nav-mod nav-mod-cta">
              <Link className="btn btn-primary btn-sm" to={signInPath("/")}>
                Sign in
              </Link>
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
                A shared library of research papers. Add your own PDFs, explore
                the ones others have added, and ask any of them a question in
                plain language. Scholar answers only from the paper and numbers
                every claim with the passage it came from.
              </p>
              <div className="hero-actions">
                <a className="btn btn-primary" href="#library">
                  Explore the library
                </a>
                <Link className="btn btn-quiet" to={signInPath("/", "signup")}>
                  Create an account
                </Link>
              </div>
              <p className="hero-note">
                {ready > 0
                  ? `${ready} paper${ready === 1 ? " is" : "s are"} in the library`
                  : "Text-based PDFs up to 10 MB"}
              </p>
              <p className="beta-note">
                <b>Beta.</b> Scholar is new, so expect rough edges: some things may break or change, and
                answers can be wrong. Check them against their passages, and tell us what goes wrong
                through Give feedback.
              </p>
            </div>
            <HeroDemo />
          </div>
        </section>

        <section className="section" id="how">
          <span className="watermark" aria-hidden="true">0x01</span>
          <div className="wrap">
            <SectionTitle addr="0x01">how it works</SectionTitle>
            <HowItWorks />
          </div>
        </section>

        <section className="section" id="library">
          <span className="watermark" aria-hidden="true">0x02</span>
          <div className="wrap">
            <SectionTitle addr="0x02">library</SectionTitle>
            <Library
              papers={papers}
              signedIn={false}
              onOpen={(id) => openAsk(id)}
              onFindRelated={() => openAsk()}
              onRemove={onRemove}
              onReview={setReviewId}
            />
          </div>
        </section>

        <section className="section" id="evaluation">
          <span className="watermark" aria-hidden="true">0x03</span>
          <div className="wrap">
            <SectionTitle addr="0x03">evaluation</SectionTitle>
            <EvalResults />
          </div>
        </section>
      </main>

      {footer}
      {feedback}
    </div>
  );
}
