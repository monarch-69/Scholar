from pathlib import Path

import pytest
from langchain_ollama import OllamaEmbeddings
from uuid_utils import uuid7

from vector_store import build_index, create_vector_handle

PDF_PATH = Path(__file__).resolve().parent.parent / "papers" / "25C28_IEEE_Format_Research_Paper.pdf"
PAPER_TITLE = "AI Assistant For Disabled"


def test_vector_retrieval_from_db(tmp_path):
    """Index the sample paper into a throwaway store and find its authors.

    Uses tmp_path so running the tests never adds chunks to the real store.
    Needs Ollama running with mxbai-embed-large pulled; skipped otherwise.
    """
    embedding_model = OllamaEmbeddings(model="mxbai-embed-large")
    try:
        embedding_model.embed_query("ping")
    except Exception as exc:  # Ollama not running or model not pulled
        pytest.skip(f"Ollama embeddings unavailable: {exc}")

    vector_store = create_vector_handle(
        embedding_model,
        collection_name="test_papers",
        persistant_dir=str(tmp_path / "chroma"),
    )
    paper_id = str(uuid7())

    result = build_index(vector_store, paper_id, PAPER_TITLE, pdf_path=str(PDF_PATH))
    assert result.chunks > 0
    assert result.lead_text

    docs = vector_store.similarity_search(
        f"Who are the authors of the research paper `{PAPER_TITLE}`?",
        k=4,
        filter={"id": paper_id},
    )
    assert docs, "expected at least one passage back"
    assert all(doc.metadata["id"] == paper_id for doc in docs)
