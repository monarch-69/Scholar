"""Chroma: turning a PDF into searchable passages, and reading them back."""
from __future__ import annotations

import os
from dataclasses import dataclass

import pymupdf
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

import env  # noqa: F401  (loads .env before the settings below are read)
from sections import IndexingError, extract_sections

# Longer PDFs are rejected instead of indexed; 500 pages is already far more
# than any research paper. Change with MAX_PDF_PAGES.
MAX_PDF_PAGES = int(os.getenv("MAX_PDF_PAGES") or 500)

# Stored on every passage. Papers indexed before section-based splitting have
# no `scheme` and should be uploaded again.
INDEX_SCHEME = "sections-v1"

# Every passage starts with one line naming its paper and section, so a search
# for "the method" finds method passages. The line is removed before display.
HEADER_MARK = "§ "

_splitter = RecursiveCharacterTextSplitter(chunk_size=1200, chunk_overlap=150, add_start_index=True)


def create_vector_handle(embedding_model: Embeddings, collection_name: str, persistant_dir: str) -> Chroma:
    """The one Chroma handle the app shares."""
    return Chroma(
        embedding_function=embedding_model,
        collection_name=collection_name,
        persist_directory=persistant_dir,
    )


def passage_text(doc: Document) -> str:
    """A passage's text without its paper/section header line."""
    text = doc.page_content
    if text.startswith(HEADER_MARK):
        return text.split("\n", 1)[1] if "\n" in text else ""
    return text


@dataclass
class IndexResult:
    chunks: int
    # The abstract (or the first section) for writing a summary when the
    # uploader didn't give one.
    lead_text: str


def _lead_text(sections) -> str:
    body = [s for s in sections if s.kind != "references" and s.text]
    for s in body:
        if s.title.lower().startswith("abstract"):
            return s.text[:4000]
    first = next((s for s in body if s.kind == "body"), body[0] if body else None)
    return first.text[:4000] if first else ""


def _open_pdf(pdf_path: str | None, pdf_content: bytes | None) -> pymupdf.Document:
    try:
        return pymupdf.open(pdf_path) if pdf_path else pymupdf.open(stream=pdf_content, filetype="pdf")
    except Exception as exc:
        raise IndexingError("The file couldn't be opened as a PDF. It may be damaged.") from exc


def build_index(
    vector_store: Chroma,
    paper_id: str,
    paper_title: str,
    pdf_path: str | None = None,
    pdf_content: bytes | None = None,
) -> IndexResult:
    """Split a paper into sections, cut each section into passages, and store
    them. Returns how many passages were stored, and the text to summarise.

    Passages never cross a section boundary. The reference list is skipped:
    it is mostly other papers' titles, which would pull unrelated questions
    towards it.
    """
    with _open_pdf(pdf_path, pdf_content) as pdf_document:
        if pdf_document.needs_pass:
            raise IndexingError("The PDF is password-protected.")
        sections = extract_sections(pdf_document, max_pages=MAX_PDF_PAGES)

    chunks: list[Document] = []
    for section in sections:
        if section.kind == "references" or not section.text:
            continue
        for n, piece in enumerate(_splitter.create_documents([section.text])):
            start = piece.metadata.get("start_index", -1)
            page = section.page_at(start) if start >= 0 else section.page_start
            chunks.append(Document(
                page_content=f"{HEADER_MARK}{paper_title} › {section.path}\n{piece.page_content}",
                metadata={
                    "source": "user",
                    "id": paper_id,
                    "name": paper_title,
                    "section": section.title,
                    "parent": section.parent,
                    "section_path": section.path,
                    "section_index": section.index,
                    "kind": section.kind,
                    "chunk": n,
                    "page": page,
                    "page_end": section.page_end,
                    "scheme": INDEX_SCHEME,
                },
            ))
    if not chunks:
        raise IndexingError("No text could be read from the PDF. Scanned pages aren't supported yet.")

    vector_store.add_documents(documents=chunks, ids=[f"{paper_id}--{i}" for i in range(len(chunks))])
    return IndexResult(chunks=len(chunks), lead_text=_lead_text(sections))


def paper_chunks(vector_store: Chroma, paper_id: str) -> list[Document]:
    """All passages of one paper, in reading order."""
    got = vector_store.get(where={"id": paper_id}, include=["documents", "metadatas"])
    docs = [
        Document(page_content=text, metadata=meta or {}, id=cid)
        for cid, text, meta in zip(got["ids"], got["documents"], got["metadatas"], strict=True)
    ]
    docs.sort(key=lambda d: (d.metadata.get("section_index", 0), d.metadata.get("chunk", 0)))
    return docs


def delete_paper(vector_store: Chroma, paper_id: str) -> int:
    """Remove every passage of a paper. Returns how many were removed."""
    ids = vector_store.get(where={"id": paper_id}, include=[])["ids"]
    if ids:
        vector_store.delete(ids=ids)
    return len(ids)
