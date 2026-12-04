from typing import List
import os
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.vectorstores import VectorStore
from langchain_text_splitters import RecursiveCharacterTextSplitter

from pdf import get_doc_handle, parse_paper

# Papers longer than this are rejected instead of indexed (a 500-page PDF is
# already far beyond a research paper). Override with MAX_PDF_PAGES.
MAX_PDF_PAGES: int = int(os.getenv("MAX_PDF_PAGES") or 500)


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


def build_index(
    vector_store: VectorStore, # The vector store handle (application wise)
    id: str,
    paper_title: str,
    pdf_path: str | None = None,
    pdf_content: bytes | None = None
) -> int:
    """Parse, chunk in vector form and store Research Paper in Chroma DB"""

    with get_doc_handle(pdf_path=pdf_path, stream=pdf_content) as pdf_document:
        content = parse_paper(pdf_document, max_pages=MAX_PDF_PAGES)

    document: Document = Document(
        page_content=f"Authors and Affiliations of paper `{paper_title}`\n{content}",
        metadata={
            "source": "user",
            "name": paper_title,
            "id": id
        }
    )
    text_splitter: RecursiveCharacterTextSplitter = RecursiveCharacterTextSplitter(
        chunk_size=1000,
        chunk_overlap=200
    )
    splitted_chunks: List[Document] = text_splitter.split_documents([document])
    ids = [f"{id}--{i}" for i in range(len(splitted_chunks))]

    vector_store.add_documents(documents=splitted_chunks, ids=ids)

    return len(splitted_chunks)
