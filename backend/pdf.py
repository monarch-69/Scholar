import pymupdf


def get_doc_handle(
    pdf_path: str | None = None,
    stream: bytes | None = None
) -> pymupdf.Document:
    return pymupdf.open(pdf_path) if pdf_path else pymupdf.open(stream=stream, filetype="pdf")
