"""Section detection on small generated PDFs (no Ollama or network needed)."""
from pathlib import Path

import pymupdf
import pytest

from sections import FRONT_MATTER, extract_sections

SAMPLE = Path(__file__).resolve().parent.parent / "papers" / "25C28_IEEE_Format_Research_Paper.pdf"
BODY = "This is body text of the paper that runs long enough to be the most common size. " * 3


def make_pdf(lines):
    """lines = [(text, size, bold)], written top to bottom with page breaks as needed."""
    doc = pymupdf.open()
    page = doc.new_page()
    y = 60
    for text, size, bold in lines:
        if y > 760:
            page = doc.new_page()
            y = 60
        page.insert_text((60, y), text, fontsize=size, fontname="hebo" if bold else "helv")
        y += size + 8
    return doc


def titles(secs):
    return [s.title for s in secs]


def test_sample_paper_sections():
    with pymupdf.open(SAMPLE) as doc:
        secs = extract_sections(doc)
    paths = [s.path for s in secs]
    assert paths[0] == FRONT_MATTER
    assert "Abstract" in paths
    assert "1 Introduction" in paths
    assert "3 Methodology › 3.1 System Architecture" in paths
    refs = [s for s in secs if s.kind == "references"]
    assert len(refs) == 1 and refs[0].title == "References"
    assert "Ritesh Tiwari" in secs[0].text          # authors stay on the title page


def test_numbered_bold_headings_at_body_size():
    doc = make_pdf([
        ("A Study of Things", 20, True), ("Jane Doe, Some University", 10, False),
        ("1 Introduction", 10, True), (BODY, 10, False), (BODY, 10, False),
        ("2 Method", 10, True), (BODY, 10, False),
        ("2.1 Data", 10, True), (BODY, 10, False),
        ("References", 10, True), ("[1] A. Author. A paper. 2024.", 10, False),
    ])
    secs = extract_sections(doc)
    assert titles(secs) == [FRONT_MATTER, "1 Introduction", "2 Method", "2.1 Data", "References"]
    assert secs[3].parent == "2 Method" and secs[3].level == 2
    assert secs[-1].kind == "references"


def test_ieee_roman_small_caps():
    doc = make_pdf([
        ("Title Here", 22, True), ("Author", 10, False),
        ("I. INTRODUCTION", 10, False), (BODY, 10, False), (BODY, 10, False),
        ("II. RELATED WORK", 10, False), (BODY, 10, False),
        ("A. Retrieval", 10, True), (BODY, 10, False),
    ])
    secs = extract_sections(doc)
    assert titles(secs)[1:] == ["I. INTRODUCTION", "II. RELATED WORK", "A. Retrieval"]
    assert secs[3].level == 2 and secs[3].parent == "II. RELATED WORK"


def test_unnumbered_larger_headings_and_inline_abstract():
    doc = make_pdf([
        ("Big Title", 20, True), ("Someone", 10, False),
        ("Abstract: We study a thing and report results.", 10, False),
        ("Introduction", 13, True), (BODY, 10, False), (BODY, 10, False),
        ("Conclusion", 13, True), (BODY, 10, False),
    ])
    secs = extract_sections(doc)
    assert titles(secs) == [FRONT_MATTER, "Abstract", "Introduction", "Conclusion"]
    assert secs[1].text.startswith("We study a thing")


def test_bullets_and_sentences_are_not_headings():
    doc = make_pdf([
        ("Title", 20, True),
        ("1 Introduction", 12, True), (BODY, 10, False),
        ("1. Multilingual Support: the system can be extended to sup-", 10, True),
        ("• Speech Module", 10, True),
        ("This sentence is bold and ends with a period.", 10, True),
        ("2 Results", 12, True), (BODY, 10, False),
    ])
    assert titles(extract_sections(doc)) == [FRONT_MATTER, "1 Introduction", "2 Results"]


def test_running_heads_and_page_numbers_removed():
    doc = pymupdf.open()
    for n in range(3):
        page = doc.new_page()
        page.insert_text((60, 30), "Journal of Tests, Vol. 1", fontsize=9)
        page.insert_text((300, 820), str(n + 1), fontsize=9)
        page.insert_text((60, 100), f"{n + 1} Part {n + 1}", fontsize=12, fontname="hebo")
        page.insert_text((60, 130), BODY[:90], fontsize=10)
    secs = extract_sections(doc)
    joined = " ".join(s.text for s in secs)
    assert "Journal of Tests" not in joined
    assert titles(secs)[1:] == ["1 Part 1", "2 Part 2", "3 Part 3"]


def test_no_headings_falls_back_to_full_text():
    doc = make_pdf([(BODY, 10, False)] * 6)
    secs = extract_sections(doc)
    assert titles(secs) == ["Full text"]


def test_page_cap():
    doc = make_pdf([(BODY, 10, False)] * 200)
    with pytest.raises(ValueError):
        extract_sections(doc, max_pages=2)



def test_page_of_each_passage():
    doc = pymupdf.open()
    pages = [
        [("A Test Paper", 20, True), ("1 Introduction", 14, True), ("Words on the first page. " * 3, 10, False)]
        + [(BODY, 10, False)] * 3,
        [("Words on the second page. " * 3, 10, False)] + [(BODY, 10, False)] * 3,
        [("2 Method", 14, True)] + [(BODY, 10, False)] * 3,
    ]
    for lines in pages:
        page = doc.new_page()
        y = 60
        for text, size, bold in lines:
            page.insert_text((60, y), text, fontsize=size, fontname="hebo" if bold else "helv")
            y += size + 8
    intro = {s.title: s for s in extract_sections(doc)}["1 Introduction"]
    assert (intro.page_start, intro.page_end) == (1, 2)
    assert intro.page_at(0) == 1
    assert intro.page_at(intro.text.index("Words on the second page")) == 2
