import { useEffect, useState } from "react";

/** Shape of public/eval-results.json, written by eval/run_eval.py. */
interface Metric {
  key: string;
  label: string;
  value: number | null;
  unit?: "ratio" | "seconds" | "score" | "count";
  ci95?: [number, number] | null;
  n: number;
  description: string;
}

interface CategoryRow {
  category: string;
  n: number;
  correctness: number | null;
  evidence_recall: number | null;
  citation_precision: number | null;
}

interface EvalReport {
  generated_at: string;
  dataset: { name: string; version: string; items: number; papers: number };
  models: { primary: string | null; fallback: string | null };
  metrics: Metric[];
  by_category: CategoryRow[];
}

function fmt(m: { value: number | null; unit?: string }): string {
  if (m.value === null || m.value === undefined) return "n/a";
  if (m.unit === "seconds") return `${m.value.toFixed(m.value < 1 ? 2 : 1)} s`;
  if (m.unit === "count") return String(m.value);
  if (m.unit === "score") return m.value.toFixed(2);
  return `${(m.value * 100).toFixed(1)}%`;
}

const pct = (v: number | null) => (v === null ? "n/a" : `${(v * 100).toFixed(0)}%`);

export default function EvalResults() {
  const [report, setReport] = useState<EvalReport | null>(null);
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    const c = new AbortController();
    fetch("/eval-results.json", { signal: c.signal, cache: "no-store" })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((data: EvalReport) => {
        if (!data || !Array.isArray(data.metrics)) throw new Error("bad file");
        setReport(data);
      })
      .catch((e: unknown) => {
        if (!(e instanceof DOMException && e.name === "AbortError")) setMissing(true);
      });
    return () => c.abort();
  }, []);

  if (missing || !report) {
    return (
      <div className="paper eval-card">
        <h3 className="eval-title">Evaluation</h3>
        <p className="eval-sub">
          {missing
            ? "No results published yet. Run eval/run_eval.py against a running server; it writes the numbers shown here. The dataset and every method are described in eval/README.md."
            : "Loading results…"}
        </p>
      </div>
    );
  }

  return (
    <div className="paper eval-card">
      <div className="paper-running">
        <span>{report.dataset.name} v{report.dataset.version}</span>
        <span>{new Date(report.generated_at).toLocaleDateString()}</span>
      </div>
      <h3 className="eval-title">How well Scholar answers</h3>
      <p className="eval-sub">
        {report.dataset.items} questions over {report.dataset.papers} open-access papers, asked
        to the live app{report.models.primary ? ` (answer model ${report.models.primary})` : ""}.
        Methods and the full dataset are in <code>eval/README.md</code>.
      </p>

      <dl className="eval-grid">
        {report.metrics.map((m) => (
          <div key={m.key} className="eval-metric">
            <dt>{m.label}</dt>
            <dd>{fmt(m)}</dd>
            <p>
              {m.description}{" "}
              <span className="dim">
                n = {m.n}
                {m.ci95 && m.unit === "ratio" && `, 95% CI ${(m.ci95[0] * 100).toFixed(0)}–${(m.ci95[1] * 100).toFixed(0)}%`}
              </span>
            </p>
          </div>
        ))}
      </dl>

      {report.by_category.length > 0 && (
        <table className="eval-table">
          <caption>Table 1. Results by question type.</caption>
          <thead>
            <tr>
              <th scope="col">Type</th>
              <th scope="col">n</th>
              <th scope="col">Correct</th>
              <th scope="col">Evidence found</th>
              <th scope="col">Citations on target</th>
            </tr>
          </thead>
          <tbody>
            {report.by_category.map((r) => (
              <tr key={r.category}>
                <th scope="row">{r.category}</th>
                <td>{r.n}</td>
                <td>{pct(r.correctness)}</td>
                <td>{pct(r.evidence_recall)}</td>
                <td>{pct(r.citation_precision)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
