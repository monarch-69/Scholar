import type { ReactNode } from "react";

/**
 * A tiny, safe Markdown renderer for model answers.
 *
 * Handles what Gemini actually sends: paragraphs, "-"/"*" and "1." lists,
 * "#" headings, **bold**, *italic* and `code`. It builds React elements
 * directly, so no HTML from the model is ever injected into the page.
 * Unfinished syntax (mid-stream) simply shows as plain text until it closes.
 */

const INLINE = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\*[^*\n]+\*|_[^_\n]+_)/g;
/** Citation markers the agent writes, e.g. [P2] or [P1, P3]. */
const CITE = /(\[P\d+(?:\s*[,;]\s*P\d+)*\])/g;

/** Renders one citation marker; given the labels inside it, e.g. ["P1","P3"]. */
export type CiteRenderer = (labels: string[], key: string) => ReactNode;

function withCites(text: string, keyBase: string, cite?: CiteRenderer): ReactNode[] {
  if (!cite) return [text];
  return text.split(CITE).map((part, i) =>
    i % 2 === 1 ? cite(part.match(/P\d+/g) ?? [], `${keyBase}-c${i}`) : part,
  );
}

function inline(text: string, keyBase: string, cite?: CiteRenderer): ReactNode[] {
  return text.split(INLINE).flatMap((part, i): ReactNode[] => {
    const key = `${keyBase}-${i}`;
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4)
      return [<strong key={key}>{withCites(part.slice(2, -2), key, cite)}</strong>];
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2)
      return [<code key={key}>{part.slice(1, -1)}</code>];
    if (
      ((part.startsWith("*") && part.endsWith("*")) ||
        (part.startsWith("_") && part.endsWith("_"))) &&
      part.length > 2
    )
      return [<em key={key}>{part.slice(1, -1)}</em>];
    return withCites(part, key, cite);
  });
}

type Block =
  | { kind: "p"; lines: string[] }
  | { kind: "h"; text: string }
  | { kind: "ul" | "ol"; items: string[] };

function parse(src: string): Block[] {
  const blocks: Block[] = [];
  let cur: Block | null = null;
  const flush = () => {
    if (cur) blocks.push(cur);
    cur = null;
  };

  for (const raw of src.split("\n")) {
    const line = raw.trimEnd();
    const ul = /^\s*[-*•]\s+(.*)$/.exec(line);
    const ol = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    const h = /^#{1,4}\s+(.*)$/.exec(line);

    if (!line.trim()) {
      flush();
    } else if (h) {
      flush();
      blocks.push({ kind: "h", text: h[1] });
    } else if (ul || ol) {
      const kind = ul ? "ul" : "ol";
      const text = ul ? ul[1] : ol ? ol[1] : "";
      if (cur && cur.kind === kind) cur.items.push(text);
      else {
        flush();
        cur = { kind, items: [text] };
      }
    } else if (cur && (cur.kind === "ul" || cur.kind === "ol")) {
      // continuation of the last list item
      cur.items[cur.items.length - 1] += ` ${line.trim()}`;
    } else if (cur && cur.kind === "p") {
      cur.lines.push(line);
    } else {
      flush();
      cur = { kind: "p", lines: [line] };
    }
  }
  flush();
  return blocks;
}

export default function Markdown({ text, cite }: { text: string; cite?: CiteRenderer }) {
  return (
    <>
      {parse(text).map((b, i) => {
        const k = String(i);
        if (b.kind === "h") return <h3 key={k}>{inline(b.text, k, cite)}</h3>;
        if (b.kind === "p")
          return <p key={k}>{inline(b.lines.join(" "), k, cite)}</p>;
        const items = b.items.map((it, j) => (
          <li key={j}>{inline(it, `${k}-${j}`, cite)}</li>
        ));
        return b.kind === "ul" ? <ul key={k}>{items}</ul> : <ol key={k}>{items}</ol>;
      })}
    </>
  );
}
