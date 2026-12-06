"""Split a research-paper PDF into its sections.

PDFs carry no structure, only positioned text, so headings are recognised the
way a reader spots them: a short line that is larger and/or bolder than the
body text, often numbered ("3", "3.1", "IV.", "A."), or one of the names
papers always use (Abstract, Introduction, References, ...).

Everything before the first heading becomes a "Title and authors" section, so
questions about who wrote a paper land on the title page.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import re

import pymupdf

FRONT_MATTER = "Title and authors"

KNOWN_HEADINGS = {
    "abstract", "introduction", "background", "related work", "related works",
    "literature review", "preliminaries", "method", "methods", "methodology",
    "approach", "proposed method", "proposed approach", "system design",
    "architecture", "implementation", "experiments", "experimental setup",
    "experimental results", "evaluation", "results", "results and discussion",
    "discussion", "analysis", "limitations", "conclusion", "conclusions",
    "conclusion and future work", "future work", "future scope",
    "acknowledgment", "acknowledgments", "acknowledgement", "acknowledgements",
    "references", "bibliography", "appendix", "keywords", "index terms",
    "ethics statement", "broader impact", "data availability",
}
REFERENCE_HEADINGS = {"references", "bibliography"}

_NUMBER_ONLY = re.compile(r"^(?:\d+(?:\.\d+)*|[IVXLC]+|[A-H])\.?$")
_NUMBERED = re.compile(r"^(?P<num>\d+(?:\.\d+)*\.?|[IVXLC]+\.|[A-H]\.)\s+(?P<rest>\S.*)$")
_INLINE_ABSTRACT = re.compile(r"^(abstract|index terms|keywords)\s*[—–:.-]\s*(?P<rest>.+)$", re.I)
_BULLET = re.compile(r"^[•‣●◦–—*\-]\s")


@dataclass
class Line:
    text: str
    size: float
    bold: bool
    italic: bool
    page: int
    y: float
    block: int


@dataclass
class Section:
    title: str
    level: int                      # 0 = front matter, 1 = top level, 2+ = subsections
    parent: str                     # top-level section this belongs to (itself if level <= 1)
    index: int
    page_start: int                 # 1-based
    page_end: int
    kind: str = "body"              # front | body | references
    parts: list[str] = field(default_factory=list)

    @property
    def path(self) -> str:
        return self.title if self.parent == self.title else f"{self.parent} › {self.title}"

    @property
    def text(self) -> str:
        return _join_lines(self.parts).strip()


def _join_lines(parts: list[str]) -> str:
    out = ""
    for part in parts:
        if part == "\n":
            out = out.rstrip() + "\n"
            continue
        if out.endswith("-") and part[:1].islower():
            out = out[:-1] + part           # re-join a word hyphenated across lines
        elif out and not out.endswith("\n"):
            out += " " + part
        else:
            out += part
    return re.sub(r"[ \t]+", " ", out)


def _read_lines(document: pymupdf.Document) -> list[Line]:
    lines: list[Line] = []
    for pno, page in enumerate(document):
        height = page.rect.height or 1.0
        data = page.get_text("dict")
        for bno, block in enumerate(data.get("blocks", [])):
            for raw in block.get("lines", []):
                spans = [s for s in raw.get("spans", []) if s.get("text", "").strip()]
                if not spans:
                    continue
                text = "".join(s["text"] for s in raw["spans"]).strip()
                bold = all(
                    (s["flags"] & 16) or "bold" in s["font"].lower() or "black" in s["font"].lower()
                    for s in spans
                )
                italic = any(
                    (s["flags"] & 2) or "italic" in s["font"].lower() or "oblique" in s["font"].lower()
                    or s["font"].lower().endswith("ital")
                    for s in spans
                )
                lines.append(Line(
                    text=text,
                    size=round(max(s["size"] for s in spans), 1),
                    bold=bold,
                    italic=italic,
                    page=pno,
                    y=raw["bbox"][1] / height,
                    block=bno,
                ))
    return lines


def _body_size(lines: list[Line]) -> float:
    weights: Counter = Counter()
    for ln in lines:
        weights[ln.size] += len(ln.text)
    return weights.most_common(1)[0][0]


def _drop_running_heads(lines: list[Line], page_count: int) -> list[Line]:
    """Remove page numbers and headers/footers repeated in the page margins.

    Only body-sized (or smaller) text counts: a large "1" at the top of a page
    is a section number, not a page number."""
    body = _body_size(lines) if lines else 0
    def norm(t: str) -> str:
        return re.sub(r"\d+", "#", t.lower())

    in_margin = [ln for ln in lines if (ln.y < 0.07 or ln.y > 0.93) and ln.size <= body + 0.5]
    counts = Counter(norm(ln.text) for ln in in_margin)
    threshold = max(2, page_count // 2)
    repeated = {t for t, c in counts.items() if c >= threshold}
    kept = []
    for ln in lines:
        margin = (ln.y < 0.07 or ln.y > 0.93) and ln.size <= body + 0.5
        if margin and (norm(ln.text) in repeated or re.fullmatch(r"[\d\s\-–]+", ln.text)):
            continue
        kept.append(ln)
    return kept


def _merge_number_lines(lines: list[Line]) -> list[Line]:
    """LaTeX often puts "3.1" and "System Architecture" on separate lines."""
    out: list[Line] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        if (
            nxt is not None
            and _NUMBER_ONLY.match(ln.text)
            and nxt.page == ln.page
            and abs(nxt.size - ln.size) <= 0.3
            and ln.bold == nxt.bold
            and not _NUMBER_ONLY.match(nxt.text)
        ):
            out.append(Line(ln.text + " " + nxt.text, ln.size, ln.bold, ln.italic, ln.page, ln.y, ln.block))
            i += 2
            continue
        out.append(ln)
        i += 1
    return out


def _bare(text: str) -> str:
    m = _NUMBERED.match(text)
    core = m.group("rest") if m else text
    return re.sub(r"[^a-z ]", "", core.lower()).strip()


def _looks_like_heading(ln: Line, body: float) -> bool:
    text = ln.text
    words = text.split()
    if not words or len(words) > 12 or len(text) > 90:
        return False
    if _BULLET.match(text) or not re.search(r"[A-Za-z]", text):
        return False
    if text[-1] in ",;:-" or (text.endswith(".") and not _NUMBER_ONLY.match(words[0])):
        return False
    known = _bare(text) in KNOWN_HEADINGS
    numbered = bool(_NUMBERED.match(text))
    bigger = ln.size >= body + 0.9
    if bigger and (ln.bold or ln.size >= body + 2 or known or numbered):
        return True
    if abs(ln.size - body) <= 0.6:
        if numbered and ln.bold and not ln.italic:
            return True
        if numbered and text.isupper():          # IEEE small caps: "IV. RESULTS"
            return True
        if known and (ln.bold or text.isupper()):
            return True
    return False


def _level(text: str, size: float, size_rank: dict[float, int]) -> int:
    m = _NUMBERED.match(text)
    if m:
        num = m.group("num").rstrip(".")
        if re.fullmatch(r"[IVXLC]+", num):
            return 1
        if re.fullmatch(r"[A-H]", num):
            return 2
        return num.count(".") + 1
    return size_rank.get(size, 1)


def extract_sections(document: pymupdf.Document, max_pages: int | None = None) -> list[Section]:
    if max_pages is not None and document.page_count > max_pages:
        raise ValueError(f"PDF has {document.page_count} pages; the limit is {max_pages}.")

    lines = _merge_number_lines(_drop_running_heads(_read_lines(document), document.page_count))
    if not lines:
        return []

    body = _body_size(lines)

    # The paper title is the largest text on the first page; it is not a heading.
    first_page_max = max((ln.size for ln in lines if ln.page == 0), default=body)
    candidates = [
        ln for ln in lines
        if _looks_like_heading(ln, body) and not (ln.page == 0 and ln.size == first_page_max and ln.size > body + 2)
    ]
    heading_ids = {id(ln) for ln in candidates}
    heading_sizes = sorted({ln.size for ln in candidates if ln.size >= body + 0.9}, reverse=True)
    size_rank = {s: i + 1 for i, s in enumerate(heading_sizes)}

    sections: list[Section] = []
    current = Section(FRONT_MATTER, 0, FRONT_MATTER, 0, 1, 1, kind="front")
    top = FRONT_MATTER
    last_block = None

    def start(title: str, level: int, page: int) -> Section:
        nonlocal top
        name = re.sub(r"\s+", " ", title).strip()
        bare = _bare(name)
        if level <= 1:
            top = name
        kind = "references" if bare in REFERENCE_HEADINGS else "body"
        return Section(name, level, name if level <= 1 else top, len(sections) + 1, page + 1, page + 1, kind=kind)

    for ln in lines:
        inline = _INLINE_ABSTRACT.match(ln.text) if ln.page <= 1 else None
        if id(ln) in heading_ids:
            if current.parts or current.kind == "front":
                sections.append(current)
            current = start(ln.text, _level(ln.text, ln.size, size_rank), ln.page)
            last_block = None
            continue
        if inline and current.kind == "front":
            sections.append(current)
            current = start(inline.group(1).title(), 1, ln.page)
            current.parts.append(inline.group("rest"))
            last_block = (ln.page, ln.block)
            continue
        if last_block is not None and (ln.page, ln.block) != last_block:
            current.parts.append("\n")
        current.parts.append(ln.text)
        current.page_end = ln.page + 1
        last_block = (ln.page, ln.block)
    sections.append(current)

    sections = [s for s in sections if s.text or s.kind == "front"]
    body_sections = [s for s in sections if s.kind != "front"]
    if len(body_sections) < 2:
        # No usable structure: keep the title page, index the rest as one section.
        front = sections[0] if sections and sections[0].kind == "front" else None
        rest = [p for s in body_sections for p in s.parts]
        if not body_sections and front is not None:
            rest, front = front.parts, None      # no headings at all: nothing is "front matter"
        whole = Section("Full text", 1, "Full text", 1, 1, document.page_count, parts=rest)
        return [s for s in (front, whole) if s is not None and s.text]
    for i, s in enumerate(sections):
        s.index = i
    return sections
