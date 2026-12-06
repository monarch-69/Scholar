from typing import List
import os
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.vectorstores import VectorStore
from langchain_text_splitters import RecursiveCharacterTextSplitter

from pdf import get_doc_handle
from sections import extract_sections

# Papers longer than this are rejected instead of indexed (a 500-page PDF is
# already far beyond a research paper). Override with MAX_PDF_PAGES.
MAX_PDF_PAGES: int = int(os.getenv("MAX_PDF_PAGES") or 500)

# Version of the chunking scheme, stored on every chunk. Papers indexed before
# section-based chunking have no `scheme` and should be re-uploaded.
INDEX_SCHEME = "sections-v1"

# Every chunk starts with one line naming its paper and section, so a search
# for "the method" finds method passages. It is stripped before display.
HEADER_MARK = "§ "


def create_vector_handle(
    embedding_model: Embeddings,
    collection_name: str,
    persistant_dir: str
) -> Chroma:
    """Get a Chroma DB vector handle (this would be used as application wise)"""

    return Chroma(
        embedding_function=embedding_model,
        collection_name=collection_name,
        persist_directory=persistant_dir
    )


def passage_text(doc: Document) -> str:
    """A chunk's text without its paper/section header line."""
    text = doc.page_content
    if text.startswith(HEADER_MARK):
        return text.split("\n", 1)[1] if "\n" in text else ""
    return text


def build_index(
    vector_store: VectorStore, # The vector store handle (application wise)
    id: str,
    paper_title: str,
    pdf_path: str | None = None,
    pdf_content: bytes | None = None
) -> int:
    """Parse a paper into sections, chunk each section, and store the chunks.

    Chunks never cross a section boundary. The reference list is skipped: it
    is mostly other papers' titles, which would pull unrelated questions to it.
    """
    with get_doc_handle(pdf_path=pdf_path, stream=pdf_content) as pdf_document:
        sections = extract_sections(pdf_document, max_pages=MAX_PDF_PAGES)

    splitter = RecursiveCharacterTextSplitter(chunk_size=1200, chunk_overlap=150)
    chunks: List[Document] = []
    for section in sections:
        if section.kind == "references" or not section.text:
            continue
        for n, piece in enumerate(splitter.split_text(section.text)):
            chunks.append(Document(
                page_content=f"{HEADER_MARK}{paper_title} › {section.path}\n{piece}",
                metadata={
                    "source": "user",
                    "id": id,
                    "name": paper_title,
                    "section": section.title,
                    "parent": section.parent,
                    "section_path": section.path,
                    "section_index": section.index,
                    "kind": section.kind,
                    "chunk": n,
                    "page": section.page_start,
                    "page_end": section.page_end,
                    "scheme": INDEX_SCHEME,
                },
            ))
    if not chunks:
        raise ValueError("No text could be extracted from the PDF.")

    ids = [f"{id}--{i}" for i in range(len(chunks))]
    vector_store.add_documents(documents=chunks, ids=ids)
    return len(chunks)


def paper_chunks(vector_store: Chroma, paper_id: str) -> List[Document]:
    """All chunks of one paper, in reading order."""
    got = vector_store.get(where={"id": paper_id}, include=["documents", "metadatas"])
    docs = [
        Document(page_content=text, metadata=meta or {}, id=cid)
        for cid, text, meta in zip(got.get("ids", []), got.get("documents", []), got.get("metadatas", []))
    ]
    docs.sort(key=lambda d: (d.metadata.get("section_index", 0), d.metadata.get("chunk", 0), d.id or ""))
    return docs


def delete_paper(vector_store: Chroma, paper_id: str) -> int:
    """Remove every chunk of a paper. Returns how many were removed."""
    got = vector_store.get(where={"id": paper_id}, include=[])
    ids = got.get("ids", [])
    if ids:
        vector_store.delete(ids=ids)
    return len(ids)
