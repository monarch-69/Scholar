import { useEffect, useMemo, useState } from "react";
import { getAdminMetrics } from "../api";
import type { AdminMetrics, MetricsDay } from "../types";

const RANGES = [7, 30, 90] as const;

const fmtInt = (n: number) => n.toLocaleString("en");
const fmtSeconds = (s: number | null) => (s === null ? "n/a" : `${s.toFixed(s < 1 ? 2 : 1)} s`);
const plural = (n: number, word: string) => `${fmtInt(n)} ${word}${n === 1 ? "" : "s"}`;
const pct = (part: number, whole: number) => (whole ? `${Math.round((part / whole) * 100)}%` : "n/a");

/** A clean upper bound for the y-axis: 1, 2 or 5 times a power of ten. */
function niceMax(v: number): number {
  if (v <= 4) return 4;
  const p = 10 ** Math.floor(Math.log10(v));
  for (const m of [1, 2, 5, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

/** Every day in the range, so days with no events show as zero, not a gap. */
function fillDays(daily: MetricsDay[], days: number): MetricsDay[] {
  const byDay = new Map(daily.map((d) => [d.day, d]));
  const out: MetricsDay[] = [];
  const today = new Date();
  for (let i = days - 1; i >= 0; i--) {
    const d = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() - i));
    const key = d.toISOString().slice(0, 10);
    out.push(byDay.get(key) ?? { day: key, page_views: 0, questions: 0, signups: 0, active_users: 0 });
  }
  return out;
}

const shortDay = (iso: string) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString("en", { month: "short", day: "numeric", timeZone: "UTC" });

interface ChartProps {
  title: string;
  unit: string;
  days: MetricsDay[];
  value: (d: MetricsDay) => number;
}

/** One series per chart, so the title names it and no legend is needed. */
function DailyBars({ title, unit, days, value }: ChartProps) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 600;
  const H = 170;
  const pad = { top: 18, right: 8, bottom: 22, left: 34 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;
  const values = days.map(value);
  const max = niceMax(Math.max(0, ...values));
  const band = plotW / days.length;
  const barW = Math.min(24, Math.max(2, band - 2)); // leaves a gap of at least 2px between bars
  const y = (v: number) => pad.top + plotH - (v / max) * plotH;
  const ticks = [0, max / 2, max];
  const peak = values.indexOf(Math.max(...values));
  const total = values.reduce((a, b) => a + b, 0);

  // Bars with a rounded top and a square base.
  const bar = (i: number, v: number) => {
    const x = pad.left + i * band + (band - barW) / 2;
    const top = y(v);
    const h = pad.top + plotH - top;
    if (h <= 0) return "";
    const r = Math.min(4, barW / 2, h);
    return `M${x},${top + h}V${top + r}Q${x},${top} ${x + r},${top}H${x + barW - r}Q${x + barW},${top} ${x + barW},${top + r}V${top + h}Z`;
  };

  const labelEvery = Math.ceil(days.length / 6);

  return (
    <figure className="mchart">
      <figcaption>
        <span>{title}</span>
        <span className="dim">{fmtInt(total)} in {days.length} days</span>
      </figcaption>
      <div className="mchart-plot">
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${title}, ${fmtInt(total)} over ${days.length} days`}>
          {ticks.map((t) => (
            <g key={t}>
              <line x1={pad.left} x2={W - pad.right} y1={y(t)} y2={y(t)} className="mchart-grid" />
              <text x={pad.left - 6} y={y(t) + 3} className="mchart-tick" textAnchor="end">
                {fmtInt(t)}
              </text>
            </g>
          ))}
          {days.map((d, i) => (
            <path key={d.day} d={bar(i, values[i])} className={`mchart-bar${hover === i ? " on" : ""}`} />
          ))}
          {values[peak] > 0 && (
            <text
              x={pad.left + peak * band + band / 2}
              y={y(values[peak]) - 5}
              className="mchart-value"
              textAnchor="middle"
            >
              {fmtInt(values[peak])}
            </text>
          )}
          {days.map((d, i) =>
            i % labelEvery === 0 ? (
              <text key={d.day} x={pad.left + i * band + band / 2} y={H - 6} className="mchart-tick" textAnchor="middle">
                {shortDay(d.day)}
              </text>
            ) : null,
          )}
          {/* Hit areas span the whole day, wider than the bar. */}
          {days.map((d, i) => (
            <rect
              key={d.day}
              x={pad.left + i * band}
              y={pad.top}
              width={band}
              height={plotH}
              fill="transparent"
              onMouseEnter={() => setHover(i)}
              onMouseLeave={() => setHover((h) => (h === i ? null : h))}
            />
          ))}
        </svg>
        {hover !== null && (
          <div
            className="mchart-tip"
            style={{ left: `${((pad.left + hover * band + band / 2) / W) * 100}%` }}
            role="status"
          >
            <b>{fmtInt(values[hover])}</b> {values[hover] === 1 ? unit : `${unit}s`}
            <span>{shortDay(days[hover].day)}</span>
          </div>
        )}
      </div>
    </figure>
  );
}

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="mtile">
      <dt>{label}</dt>
      <dd>{value}</dd>
      {note && <p>{note}</p>}
    </div>
  );
}

/** Usage numbers for admins. No IPs or cookies, so visitors aren't told
 *  apart: there are page views, not unique visitors. */
export default function MetricsPanel() {
  const [days, setDays] = useState<(typeof RANGES)[number]>(30);
  const [data, setData] = useState<AdminMetrics | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reloads, setReloads] = useState(0);   // bumped by Refresh to fetch again
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const c = new AbortController();
    setError(null);
    setBusy(true);
    getAdminMetrics(days, c.signal)
      .then(setData)
      .catch((e: unknown) => {
        if (!(e instanceof DOMException && e.name === "AbortError")) {
          setError(e instanceof Error ? e.message : "Couldn't load the metrics.");
        }
      })
      .finally(() => { if (!c.signal.aborted) setBusy(false); });
    return () => c.abort();
  }, [days, reloads]);

  const filled = useMemo(() => (data ? fillDays(data.daily, data.days) : []), [data]);

  return (
    <div className="paper metrics-card">
      <div className="metrics-head">
        <div>
          <h3 className="eval-title">Usage</h3>
          <p className="eval-sub">Only admins see this. Days are UTC.</p>
        </div>
        <div className="metrics-actions">
          <button type="button" className="btn btn-quiet btn-sm" onClick={() => setReloads((n) => n + 1)} disabled={busy}>
            {busy ? "Refreshing…" : "Refresh"}
          </button>
          <div className="auth-tabs metrics-range" role="tablist" aria-label="Time range">
            {RANGES.map((r) => (
              <button key={r} type="button" role="tab" aria-selected={days === r} className={days === r ? "on" : ""} onClick={() => setDays(r)}>
                {r} days
              </button>
            ))}
          </div>
        </div>
      </div>

      {error && <p className="auth-error" role="alert">{error}</p>}
      {!data && !error && <p className="eval-sub">Loading…</p>}

      {data && (
        <>
          <dl className="mtiles">
            <Tile label="Active now" value={`${data.active_now} / ${data.capacity}`} note="signed-in people, last 15 minutes" />
            <Tile label="Page views" value={fmtInt(data.totals.page_views)} note="no IPs or cookies used" />
            <Tile label="New accounts" value={fmtInt(data.totals.signups)} note={`${plural(data.totals.users, "account")} in total`} />
            <Tile label="Questions" value={fmtInt(data.totals.questions)} note={`${pct(data.answers.cached, data.totals.questions)} from the cache`} />
            <Tile label="Answer time" value={fmtSeconds(data.answers.p50_seconds)} note={`median; 95th percentile ${fmtSeconds(data.answers.p95_seconds)}`} />
            <Tile label="Failed answers" value={pct(data.answers.errors, data.totals.questions)} note={`${fmtInt(data.answers.errors)} of ${fmtInt(data.totals.questions)}`} />
            <Tile label="Searches" value={fmtInt(data.totals.searches)} />
            <Tile label="Uploads" value={fmtInt(data.totals.uploads)} note={`${fmtInt(data.totals.indexing_failed)} failed to index; ${plural(data.totals.papers, "paper")} in the library`} />
          </dl>

          <div className="mcharts">
            <DailyBars title="Page views per day" unit="page view" days={filled} value={(d) => d.page_views} />
            <DailyBars title="Questions per day" unit="question" days={filled} value={(d) => d.questions} />
          </div>

          <div className="mlists">
            <div>
              <h4>Where page views came from</h4>
              {data.referrers.length === 0 ? (
                <p className="dim">No other sites yet. Direct visits aren't listed.</p>
              ) : (
                <ol>
                  {data.referrers.map((r) => (
                    <li key={r.host}><span>{r.host}</span><b>{fmtInt(r.views)}</b></li>
                  ))}
                </ol>
              )}
            </div>
            <div>
              <h4>Models that answered</h4>
              {data.answers.models.length === 0 ? (
                <p className="dim">No answers yet.</p>
              ) : (
                <ol>
                  {data.answers.models.map((m) => (
                    <li key={m.model}><span>{m.model}</span><b>{fmtInt(m.count)}</b></li>
                  ))}
                </ol>
              )}
            </div>
            <div>
              <h4>Sign-ins</h4>
              <ol>
                <li><span>successful</span><b>{fmtInt(data.totals.sign_ins)}</b></li>
                <li><span>failed</span><b>{fmtInt(data.totals.failed_sign_ins)}</b></li>
              </ol>
            </div>
          </div>

          <details className="mtable">
            <summary>Show the numbers as a table</summary>
            <table className="eval-table">
              <thead>
                <tr>
                  <th scope="col">Day</th>
                  <th scope="col">Page views</th>
                  <th scope="col">Questions</th>
                  <th scope="col">New accounts</th>
                  <th scope="col">Active users</th>
                </tr>
              </thead>
              <tbody>
                {[...filled].reverse().map((d) => (
                  <tr key={d.day}>
                    <th scope="row">{d.day}</th>
                    <td>{d.page_views}</td>
                    <td>{d.questions}</td>
                    <td>{d.signups}</td>
                    <td>{d.active_users}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>

          <p className="metrics-note">
            No IP addresses, cookies or visitor ids are used, so these are page views, not unique visitors.
            Browsers that send Do Not Track or Global Privacy Control aren't counted.
          </p>
        </>
      )}
    </div>
  );
}
