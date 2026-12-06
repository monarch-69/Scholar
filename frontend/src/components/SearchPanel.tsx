import { useState } from "react";
import type { FormEvent } from "react";
import { searchPassages } from "../api";
import type { Paper, SearchHit } from "../types";

interface Props {
  papers: Paper[];
  onAskPaper: (paperId: string) => void;
}

/** Semantic search: finds passages by meaning, with no AI model writing
 *  anything. Every result is the paper's own text. */
export default function SearchPanel({ papers, onAskPaper }: Props) {
  const ready = papers.filter((p) => p.status === "done");
  const [query, setQuery] = useState("");
  const [paperId, setPaperId] = useState<string>("");
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const q = query.trim();
    if (!q || busy) return;
    setBusy(true);
    setError(null);
    try {
      setHits(await searchPassages(q, paperId || null, 10));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search failed. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="paper search-panel">
      <form className="search-form" onSubmit={onSubmit} role="search">
        <input
          className="search-input"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search by meaning, e.g. how was the model evaluated"
          maxLength={500}
          aria-label="Search the library"
          disabled={ready.length === 0}
        />
        <select
          className="search-scope"
          value={paperId}
          onChange={(e) => setPaperId(e.target.value)}
          aria-label="Where to search"
          disabled={ready.length === 0}
        >
          <option value="">All papers</option>
          {ready.map((p) => (
            <option key={p.paper_id} value={p.paper_id}>
              {p.paper_title}
            </option>
          ))}
        </select>
        <button className="btn btn-primary" type="submit" disabled={busy || !query.trim() || ready.length === 0}>
          {busy ? "Searching…" : "Search"}
        </button>
      </form>

      {ready.length === 0 && <p className="search-empty">Add a paper first. Search looks only at papers in this library.</p>}
      {error && <p className="auth-error" role="alert">{error}</p>}

      {hits && hits.length === 0 && <p className="search-empty">No passages matched. Try other words.</p>}
      {hits && hits.length > 0 && (
        <ol className="search-results" aria-live="polite">
          {hits.map((h, i) => (
            <li key={`${h.paper_id}-${i}`} className="search-hit">
              <div className="search-hit-head">
                <span className="search-paper">{h.paper_name}</span>
                <span className="search-where">
                  {h.section}
                  {h.page ? `, p. ${h.page}` : ""}
                </span>
                <span className="search-score" title="How close the passage is in meaning, from 0 to 1">
                  {h.score.toFixed(2)}
                </span>
              </div>
              <p className="search-excerpt">{h.excerpt.length > 420 ? `${h.excerpt.slice(0, 420).trimEnd()}…` : h.excerpt}</p>
              <button type="button" className="btn-text" onClick={() => onAskPaper(h.paper_id)}>
                ask this paper
              </button>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
