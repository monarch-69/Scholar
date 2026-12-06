import { useCallback, useEffect, useRef, useState } from "react";
import type { CSSProperties, ReactNode } from "react";

/* ═══════════════════════════════════════════════════════════════════════
   "How it works": a LaTeX-style method page beside an animated figure.
   One timeline drives both. As the figure plays, the matching part of the
   text is highlighted; clicking a part of the text jumps the figure there.
   ═══════════════════════════════════════════════════════════════════════ */

const SCENES = [
  { label: "abstract", dur: 3600 },
  { label: "upload", dur: 5200 },
  { label: "split into passages", dur: 5200 },
  { label: "keep the title page whole", dur: 5400 },
  { label: "answer with sources", dur: 6400 },
];
const STARTS = SCENES.reduce<number[]>((acc, _s, i) => {
  acc.push(i === 0 ? 0 : acc[i - 1] + SCENES[i - 1].dur);
  return acc;
}, []);
const TOTAL = SCENES.reduce((n, s) => n + s.dur, 0);

const STEPS = [
  {
    title: "Upload",
    body: "The PDF is accepted at once and indexed in the background, so you can keep adding papers while earlier ones are processed.",
  },
  {
    title: "Split by section",
    body: "The text is split at the paper's own headings, such as Abstract, Method and Results, then into passages that never cross a section. The reference list is left out.",
  },
  {
    title: "Keep the title page whole",
    body: "Title, authors and affiliations are stored together. Ask who wrote a paper and you get the authors, not the abstract.",
    key: true,
  },
  {
    title: "Answer with sources",
    body: "Scholar reads the sections it needs, answers only from them, and numbers each claim with the passage it came from. A greeting gets no passages.",
  },
];

/* ── timeline ────────────────────────────────────────────────────────── */

function sceneAt(t: number): { scene: number; p: number } {
  for (let i = SCENES.length - 1; i >= 0; i--) {
    if (t >= STARTS[i]) return { scene: i, p: Math.min(1, (t - STARTS[i]) / SCENES[i].dur) };
  }
  return { scene: 0, p: 0 };
}

function useTimeline(rootRef: React.RefObject<HTMLElement | null>) {
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const userPaused = useRef(false);
  const reduced =
    typeof window !== "undefined" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Advance the clock while playing.
  useEffect(() => {
    if (!playing) return;
    let last = performance.now();
    let id = 0;
    const tick = (now: number) => {
      const dt = Math.min(now - last, 100); // don't jump after a background tab
      last = now;
      setT((prev) => (prev + dt) % TOTAL);
      id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, [playing]);

  // Play while the section is on screen, unless the viewer paused it.
  useEffect(() => {
    const el = rootRef.current;
    if (!el || reduced) return;
    const io = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting && !userPaused.current) setPlaying(true);
        if (!entry.isIntersecting) setPlaying(false);
      },
      // any part of the section inside the middle half of the screen
      { threshold: 0, rootMargin: "-25% 0px -25% 0px" },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [rootRef, reduced]);

  const toggle = useCallback(() => {
    setPlaying((p) => {
      userPaused.current = p;
      return !p;
    });
  }, []);

  const seekScene = useCallback((i: number) => setT(STARTS[i] + 1), []);

  return { t, playing, toggle, seekScene, ...sceneAt(t) };
}

/* ── tiny animation helpers ──────────────────────────────────────────── */

const clamp = (v: number) => Math.min(1, Math.max(0, v));
const ease = (v: number) => 1 - Math.pow(1 - v, 3);
/** 0→1 progress of the window [a, b] inside the scene, eased. */
const seg = (p: number, a: number, b: number) => ease(clamp((p - a) / (b - a)));
const lerp = (a: number, b: number, k: number) => a + (b - a) * k;
const typed = (s: string, k: number) => s.slice(0, Math.round(s.length * clamp(k)));

const C = {
  paper: "#181818",
  card: "#222222",
  edge: "#3a3a3a",
  line: "#3c3c3c",
  dim: "#8a8a8a",
  text: "#e6e6e6",
  white: "#f2f2f2",
  amber: "#e3b341",
  wash: "rgba(227,179,65,0.22)",
};

function Lines({ x, y, w, n, gap = 10, color = C.line, widths }: {
  x: number; y: number; w: number; n: number; gap?: number; color?: string; widths?: number[];
}) {
  return (
    <>
      {Array.from({ length: n }, (_, i) => (
        <rect key={i} x={x} y={y + i * gap} width={w * (widths?.[i % widths.length] ?? 1)} height={4} rx={2} fill={color} />
      ))}
    </>
  );
}

function Page({ x, y, w = 96, h = 128, children, opacity = 1, stroke = C.edge }: {
  x: number; y: number; w?: number; h?: number; children?: ReactNode; opacity?: number; stroke?: string;
}) {
  return (
    <g opacity={opacity}>
      <rect x={x} y={y} width={w} height={h} rx={3} fill={C.card} stroke={stroke} />
      {children}
    </g>
  );
}

const WIDTHS = [1, 0.92, 0.97, 0.85, 0.94, 0.7];

/* ── scenes (viewBox 520 × 340) ──────────────────────────────────────── */

function Intro({ p }: { p: number }) {
  const drop = seg(p, 0, 0.35);
  return (
    <g>
      <g transform={`translate(0 ${lerp(-40, 0, drop)})`} opacity={drop}>
        <Page x={212} y={58} w={96} h={124}>
          <rect x={226} y={72} width={68} height={6} rx={3} fill={C.text} />
          <rect x={238} y={84} width={44} height={4} rx={2} fill={C.dim} />
          <Lines x={226} y={100} w={68} n={6} widths={WIDTHS} />
        </Page>
      </g>
      <text x={260} y={226} textAnchor="middle" className="fig-serif" fontSize={30} fill={C.white} opacity={seg(p, 0.25, 0.55)}>
        Scholar
      </text>
      <line x1={260 - 110 * seg(p, 0.4, 0.75)} x2={260 + 110 * seg(p, 0.4, 0.75)} y1={242} y2={242} stroke="#5a5a5a" />
      <text x={260} y={266} textAnchor="middle" className="fig-serif" fontSize={15} fontStyle="italic" fill={C.text} opacity={seg(p, 0.5, 0.8)}>
        From PDF to a cited answer
      </text>
    </g>
  );
}

function Upload({ p }: { p: number }) {
  const fly = seg(p, 0.02, 0.28);
  const bar = seg(p, 0.26, 0.56);
  const into = seg(p, 0.56, 0.74);
  const second = seg(p, 0.72, 0.92);
  const status = p < 0.56 ? "waiting" : p < 0.74 ? "queued" : "indexing";
  const pageX = lerp(-110, 82, fly) + lerp(0, 340, into);
  const pageY = 100 + lerp(0, 40, into);
  const scale = lerp(1, 0.55, into);
  return (
    <g>
      <rect x={58} y={78} width={144} height={190} rx={6} fill="none" stroke="#4a4a4a" strokeDasharray="5 5" />
      <text x={130} y={290} textAnchor="middle" className="fig-mono" fontSize={10} fill={C.dim}>
        drop a PDF here
      </text>

      {/* the flow to the indexer */}
      <line x1={210} y1={173} x2={322} y2={173} stroke="#4a4a4a" strokeDasharray="3 5" />
      <circle cx={lerp(214, 318, (p * 3) % 1)} cy={173} r={2.5} fill={C.amber} opacity={bar > 0 ? 1 : 0} />

      <g>
        <rect x={326} y={110} width={170} height={126} rx={6} fill="#1d1d1d" stroke={C.edge} />
        <text x={340} y={132} className="fig-mono" fontSize={10.5} fill={C.text}>indexer</text>
        <circle cx={343} cy={150} r={3.5} fill={status === "indexing" ? C.amber : C.dim} opacity={status === "indexing" ? 0.5 + 0.5 * Math.sin(p * 40) : 1} />
        <text x={352} y={153} className="fig-mono" fontSize={10} fill={status === "indexing" ? C.amber : C.dim}>{status}</text>
        {second > 0 && (
          <text x={340} y={224} className="fig-mono" fontSize={9.5} fill={C.dim} opacity={second}>
            paper 2 queued
          </text>
        )}
      </g>

      <g transform={`translate(${pageX} ${pageY}) scale(${scale})`}>
        <Page x={0} y={0} w={96} h={124}>
          <rect x={12} y={14} width={64} height={6} rx={3} fill={C.text} />
          <Lines x={12} y={32} w={72} n={8} widths={WIDTHS} />
        </Page>
      </g>

      {into < 1 && (
        <g opacity={1 - into}>
          <rect x={70} y={244} width={120} height={4} rx={2} fill="#2c2c2c" />
          <rect x={70} y={244} width={120 * bar} height={4} rx={2} fill={C.white} />
          <text x={70} y={238} className="fig-mono" fontSize={9.5} fill={C.dim}>
            {bar < 1 ? `uploading ${Math.round(bar * 100)}%` : "accepted"}
          </text>
        </g>
      )}

      {second > 0 && (
        <g opacity={second} transform={`translate(${lerp(-40, 0, second)} 0)`}>
          <Page x={82} y={100} w={96} h={124}>
            <rect x={94} y={114} width={50} height={6} rx={3} fill={C.text} />
            <Lines x={94} y={132} w={72} n={8} widths={WIDTHS} />
          </Page>
        </g>
      )}
    </g>
  );
}

function Split({ p }: { p: number }) {
  const scanY = lerp(52, 292, seg(p, 0.02, 0.36));
  const out = (i: number) => seg(p, 0.34 + i * 0.1, 0.56 + i * 0.1);
  const overlap = seg(p, 0.8, 0.95);
  const made = Math.min(4, Math.floor(seg(p, 0.34, 0.86) * 4.999));
  return (
    <g>
      <Page x={40} y={40} w={150} h={262}>
        <Lines x={54} y={56} w={122} n={23} widths={WIDTHS} />
      </Page>
      {p < 0.4 && (
        <g opacity={1 - seg(p, 0.33, 0.4)}>
          <rect x={40} y={scanY - 14} width={150} height={14} fill="url(#beam)" />
          <line x1={40} x2={190} y1={scanY} y2={scanY} stroke={C.amber} strokeWidth={1.5} />
        </g>
      )}
      {[0, 1, 2, 3].map((i) => {
        const k = out(i);
        const y = 48 + i * 64;
        return (
          <g key={i} opacity={k} transform={`translate(${lerp(-150, 0, k)} 0)`}>
            <rect x={240} y={y} width={240} height={54} rx={4} fill={C.card} stroke={C.edge} />
            {i > 0 && <rect x={252} y={y + 10} width={200} height={6} rx={2} fill={C.wash} />}
            <Lines x={254} y={y + 11} w={196} n={4} gap={10} widths={[0.95, 1, 0.9, 0.75]} />
            <text x={470} y={y + 46} textAnchor="end" className="fig-mono" fontSize={8.5} fill={C.dim}>
              passage {i + 1}
            </text>
          </g>
        );
      })}
      {[1, 2, 3].map((i) => (
        <path
          key={i}
          d={`M 236 ${48 + (i - 1) * 64 + 44} C 222 ${48 + (i - 1) * 64 + 50}, 222 ${48 + i * 64 + 8}, 236 ${48 + i * 64 + 13}`}
          fill="none" stroke={C.amber} strokeWidth={1.2} opacity={overlap}
        />
      ))}
      <text x={226} y={322} className="fig-mono" fontSize={9.5} fill={C.amber} opacity={overlap}>
        overlap keeps context
      </text>
      <text x={40} y={322} className="fig-mono" fontSize={9.5} fill={C.dim}>
        passages: {made}
      </text>
    </g>
  );
}

function TitlePage({ p }: { p: number }) {
  const outline = seg(p, 0.02, 0.3);
  const lift = seg(p, 0.3, 0.55);
  const body = seg(p, 0.42, 0.66);
  const ask = seg(p, 0.62, 0.78);
  const hit = seg(p, 0.76, 0.9);
  const tx = lerp(0, 212, lift);
  const ty = lerp(0, 2, lift);
  return (
    <g>
      <Page x={40} y={40} w={150} h={262}>
        <Lines x={54} y={150} w={122} n={14} widths={WIDTHS} />
      </Page>

      {/* title block: drawn round, then lifted out whole */}
      <g transform={`translate(${tx} ${ty})`}>
        <rect x={48} y={48} width={134} height={88} rx={3} fill={lift > 0 ? C.card : "none"} stroke={lift > 0 ? (hit > 0 ? C.amber : C.edge) : "none"} />
        <rect x={60} y={60} width={110} height={7} rx={3} fill={C.white} />
        <rect x={74} y={72} width={82} height={7} rx={3} fill={C.white} />
        <rect x={68} y={92} width={94} height={4} rx={2} fill={C.text} />
        <rect x={78} y={104} width={74} height={4} rx={2} fill={C.dim} />
        <rect x={84} y={114} width={62} height={4} rx={2} fill={C.dim} />
        <rect
          x={48} y={48} width={134} height={88} rx={3} fill={hit > 0 ? C.wash : "none"}
          stroke={C.amber} strokeWidth={1.5} pathLength={1}
          strokeDasharray={1} strokeDashoffset={1 - outline} opacity={hit > 0 ? hit : 1}
        />
        {lift > 0.6 && (
          <g opacity={seg(p, 0.45, 0.6)}>
            <rect x={56} y={121} width={13} height={10} rx={2} fill="none" stroke={C.amber} />
            <path d="M 58.5 121 v -2.5 a 4 4 0 0 1 8 0 v 2.5" fill="none" stroke={C.amber} />
          </g>
        )}
      </g>
      <text x={260} y={160} className="fig-mono" fontSize={9.5} fill={C.amber} opacity={seg(p, 0.48, 0.62)}>
        kept as one passage
      </text>

      {[0, 1, 2].map((i) => {
        const k = clamp(body * 3 - i);
        return (
          <g key={i} opacity={ease(k)} transform={`translate(${lerp(-80, 0, ease(k))} 0)`}>
            <rect x={260} y={180 + i * 34} width={150} height={26} rx={3} fill={C.card} stroke={C.edge} />
            <Lines x={270} y={187 + i * 34} w={130} n={2} gap={8} widths={[1, 0.7]} />
          </g>
        );
      })}

      <g opacity={ask} transform={`translate(${lerp(20, 0, ask)} 0)`}>
        <rect x={314} y={282} width={178} height={30} rx={10} fill={C.white} />
        <text x={326} y={301} className="fig-mono" fontSize={10.5} fill="#181818">
          {typed("Who wrote this paper?", seg(p, 0.64, 0.78))}
        </text>
      </g>
      <path d="M 476 280 C 506 230, 504 110, 400 96" fill="none" stroke={C.amber} strokeDasharray="3 4" opacity={hit} />
      <text x={408} y={66} className="fig-mono" fontSize={9.5} fill={C.amber} opacity={seg(p, 0.86, 0.98)}>
        all 5 authors
      </text>
    </g>
  );
}

function Answer({ p }: { p: number }) {
  const q = seg(p, 0.02, 0.18);
  const beam = seg(p, 0.18, 0.44);
  const lit = seg(p, 0.44, 0.56);
  const card = seg(p, 0.52, 0.6);
  const write = clamp((p - 0.58) / 0.28);
  const links = seg(p, 0.76, 0.92);
  const meta = seg(p, 0.9, 1);
  const LINES = ["They evaluated on NarrativeQA", "and QASPER, and report F1", "on both test splits."];
  const total = LINES.join("").length;
  let budget = Math.round(total * write);
  const hits = [1, 3];
  return (
    <g>
      {[0, 1, 2, 3].map((i) => {
        const y = 44 + i * 66;
        const on = hits.includes(i) && lit > 0;
        return (
          <g key={i}>
            <rect x={30} y={y} width={176} height={54} rx={4} fill={on ? "#262318" : C.card} stroke={on ? C.amber : C.edge} strokeOpacity={on ? lit : 1} />
            <Lines x={42} y={y + 12} w={150} n={4} gap={9} widths={[0.95, 1, 0.88, 0.6]} color={on ? "#5a5035" : C.line} />
            {on && (
              <text x={196} y={y + 48} textAnchor="end" className="fig-mono" fontSize={9} fontWeight={700} fill={C.amber} opacity={lit}>
                [{hits.indexOf(i) + 1}]
              </text>
            )}
          </g>
        );
      })}
      {beam > 0 && beam < 1 && <rect x={26} y={lerp(30, 300, beam)} width={184} height={16} fill="url(#beam)" />}

      <g opacity={q} transform={`translate(${lerp(24, 0, q)} 0)`}>
        <rect x={252} y={30} width={238} height={32} rx={11} fill={C.white} />
        <text x={266} y={50} className="fig-mono" fontSize={10.5} fill="#181818">
          {typed("Which datasets did they use?", seg(p, 0.03, 0.17))}
        </text>
      </g>

      <g opacity={card} transform={`translate(${lerp(-24, 0, card)} 0)`}>
        <rect x={238} y={84} width={252} height={166} rx={6} fill="#1f1f1f" stroke={C.edge} />
        <text x={254} y={104} className="fig-mono" fontSize={9.5} fill={C.dim}>scholar</text>
        {beam < 1 && card > 0 && (
          <text x={254} y={128} className="fig-mono" fontSize={10} fill={C.text}>searching passages…</text>
        )}
        {LINES.map((ln, i) => {
          const show = ln.slice(0, Math.max(0, budget));
          budget -= ln.length;
          const sup = (n: number) => (
            <tspan className="fig-mono" fontSize={8} fontWeight={700} dy={-6} fill={C.amber}>
              {n}
            </tspan>
          );
          if (i === 0 && show.length === ln.length)
            return (
              <text key={i} x={254} y={134} className="fig-serif" fontSize={15} fill={C.white}>
                {show}
                {sup(1)}
              </text>
            );
          if (i === 1 && show.length >= 10)
            return (
              <text key={i} x={254} y={158} className="fig-serif" fontSize={15} fill={C.white}>
                {show.slice(0, 10)}
                {sup(2)}
                <tspan dy={6}>{show.slice(10)}</tspan>
              </text>
            );
          return (
            <text key={i} x={254} y={134 + i * 24} className="fig-serif" fontSize={15} fill={C.white}>
              {show}
            </text>
          );
        })}
        <line x1={254} x2={474} y1={222} y2={222} stroke={C.edge} opacity={meta} />
        <text x={254} y={238} className="fig-mono" fontSize={9} fill={C.dim} opacity={meta}>
          answered, 2 passages
        </text>
      </g>

      <path d="M 206 140 C 226 140, 232 128, 250 128" fill="none" stroke={C.amber} pathLength={1} strokeDasharray={1} strokeDashoffset={1 - links} />
      <path d="M 206 272 C 236 272, 236 156, 250 152" fill="none" stroke={C.amber} pathLength={1} strokeDasharray={1} strokeDashoffset={1 - links} />
    </g>
  );
}

const SCENE_VIEWS = [Intro, Upload, Split, TitlePage, Answer];

/* ── player ──────────────────────────────────────────────────────────── */

const fmt = (ms: number) => {
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

export default function HowItWorks() {
  const rootRef = useRef<HTMLDivElement>(null);
  const { t, playing, toggle, seekScene, scene, p } = useTimeline(rootRef);
  const View = SCENE_VIEWS[scene];

  const stepProps = (i: number) => ({
    className: `method-part${scene === i ? " active" : ""}`,
    style: { "--sp": scene === i ? p : scene > i ? 1 : 0 } as CSSProperties,
    onClick: () => seekScene(i),
    onKeyDown: (e: React.KeyboardEvent) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        seekScene(i);
      }
    },
    role: "button",
    tabIndex: 0,
    "aria-current": scene === i ? ("step" as const) : undefined,
    "aria-label": `Play ${i === 0 ? "the overview" : `step ${i}`} in the figure`,
  });

  return (
    <div className="method-grid" ref={rootRef}>
      <article className="paper method">
        <div className="paper-running">
          <span>Scholar</span>
          <span>Method</span>
        </div>
        <h3 className="method-title">From PDF to a Cited Answer</h3>
        <p className="method-sub">Four steps, run for every paper you add. See Figure 1.</p>

        <div className="method-abstract method-part-wrap">
          <div {...stepProps(0)}>
            <h3>Abstract</h3>
            <p>
              <span className="hl">
                Scholar is a question-answering tool for research papers. It
                indexes each PDF section by section, keeps the title page
                intact, and answers questions about one paper using only its
                passages. Every claim is numbered with the passage it relies
                on, so it can be checked against the paper.
              </span>
            </p>
          </div>
        </div>

        <ol>
          {STEPS.map((s, i) => (
            <li key={s.title} className={s.key ? "key" : undefined}>
              <div {...stepProps(i + 1)}>
                <h4>{s.title}</h4>
                <p>
                  <span className="hl">{s.body}</span>
                </p>
              </div>
            </li>
          ))}
        </ol>
        <p className="method-note">
          <span>†</span>The step most tools skip, and the reason questions about
          authorship land.
        </p>
        <p className="method-pageno">1</p>
      </article>

      <figure className="player">
        <div className="paper player-frame">
          <div className="player-stage">
            <svg viewBox="0 0 520 340" role="img" aria-label={`Figure 1, ${SCENES[scene].label}`}>
              <defs>
                <pattern id="dots" width="16" height="16" patternUnits="userSpaceOnUse">
                  <circle cx="1" cy="1" r="0.8" fill="#2a2a2a" />
                </pattern>
                <linearGradient id="beam" x1="0" x2="0" y1="0" y2="1">
                  <stop offset="0" stopColor="#e3b341" stopOpacity="0" />
                  <stop offset="1" stopColor="#e3b341" stopOpacity="0.28" />
                </linearGradient>
              </defs>
              <rect width="520" height="340" fill={C.paper} />
              <rect width="520" height="340" fill="url(#dots)" />
              <g key={scene} className="scene">
                <View p={p} />
              </g>
            </svg>
            <div className="player-tag">
              <span>fig. 1</span>
              {scene > 0 ? `step ${scene}: ${SCENES[scene].label}` : "overview"}
            </div>
          </div>

          <div className="player-controls">
            <button
              type="button"
              className="player-play"
              onClick={toggle}
              aria-label={playing ? "Pause figure" : "Play figure"}
            >
              {playing ? (
                <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><rect x="2" y="1.5" width="3" height="9" rx="1" fill="currentColor" /><rect x="7" y="1.5" width="3" height="9" rx="1" fill="currentColor" /></svg>
              ) : (
                <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M3 1.8v8.4L10 6z" fill="currentColor" /></svg>
              )}
            </button>
            <div className="player-track">
              {SCENES.map((s, i) => (
                <button
                  key={s.label}
                  type="button"
                  className={`player-seg${i === scene ? " now" : ""}`}
                  style={{ flexGrow: s.dur, "--f": i < scene ? 1 : i === scene ? p : 0 } as CSSProperties}
                  onClick={() => seekScene(i)}
                  aria-label={`Jump to ${s.label}`}
                />
              ))}
            </div>
            <span className="player-time">
              {fmt(t)} / {fmt(TOTAL)}
            </span>
          </div>
        </div>
        <figcaption>
          <b>Figure 1.</b> How a paper becomes a cited answer. The highlighted
          paragraph follows the figure; click any paragraph to jump to it.
        </figcaption>
      </figure>
    </div>
  );
}
