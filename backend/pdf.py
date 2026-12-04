from typing import cast
import pymupdf


def get_doc_handle(
    pdf_path: str | None = None,
    stream: bytes | None = None
) -> pymupdf.Document:
    return pymupdf.open(pdf_path) if pdf_path else pymupdf.open(stream=stream, filetype="pdf")


def parse_paper(document: pymupdf.Document, max_pages: int | None = None) -> str:
    """Return the plain text of every page.

    Raises ValueError when the document has more than `max_pages` pages, so a
    hostile or accidental huge PDF can't tie up the indexer.
    """
    if max_pages is not None and document.page_count > max_pages:
        raise ValueError(f"PDF has {document.page_count} pages; the limit is {max_pages}.")
    return "".join(cast(str, page.get_text("text")) for page in document)
