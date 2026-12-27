"""Embed chunks and questions with the local BGE sentence-transformer model."""

from __future__ import annotations

import os
from typing import Iterable, Sequence

from dotenv import load_dotenv

DEFAULT_EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
BGE_SMALL_DIMENSION = 384

_model = None
_model_name: str | None = None


def get_embedding_model_name() -> str:
    """Return the ingest/query embedding model. Defaults to BGE-small."""
    load_dotenv()
    configured = (os.getenv("EMBEDDING_MODEL") or "").strip()
    return configured or DEFAULT_EMBEDDING_MODEL


def query_text_for_embedding(question: str) -> str:
    """Prefix a retrieval question as required by BGE."""
    text = question.strip()
    if not text:
        raise ValueError("Cannot embed an empty question.")
    if text.startswith(QUERY_PREFIX):
        return text
    return f"{QUERY_PREFIX}{text}"


def load_embedding_model(model_name: str | None = None):
    """Load the sentence-transformer model once per process."""
    global _model, _model_name
    name = model_name or get_embedding_model_name()
    if _model is not None and _model_name == name:
        return _model

    from sentence_transformers import SentenceTransformer

    _model = SentenceTransformer(name)
    _model_name = name
    return _model


def embedding_dimension(model_name: str | None = None) -> int:
    model = load_embedding_model(model_name)
    if hasattr(model, "get_embedding_dimension"):
        return int(model.get_embedding_dimension())
    return int(model.get_sentence_embedding_dimension())


def _as_float_lists(vectors) -> list[list[float]]:
    rows: list[list[float]] = []
    for vector in vectors:
        rows.append([float(value) for value in vector])
    return rows


def embed_texts(
    texts: Sequence[str],
    *,
    model_name: str | None = None,
    normalize: bool = True,
) -> list[list[float]]:
    """Embed raw texts. Callers must pass passage or prefixed query text."""
    if not texts:
        return []
    cleaned = [text.strip() for text in texts]
    if any(not text for text in cleaned):
        raise ValueError("Cannot embed empty text.")

    model = load_embedding_model(model_name)
    vectors = model.encode(
        cleaned,
        normalize_embeddings=normalize,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    return _as_float_lists(vectors)


def embed_passages(
    texts: Sequence[str],
    *,
    model_name: str | None = None,
) -> list[list[float]]:
    """Embed chunk passages. Do not pass source URLs as embedding text."""
    for text in texts:
        stripped = text.strip()
        if stripped.startswith("http://") or stripped.startswith("https://"):
            raise ValueError("Chunk embeddings must use section text, not a source URL.")
    return embed_texts(texts, model_name=model_name, normalize=True)


def embed_query(question: str, *, model_name: str | None = None) -> list[float]:
    """Embed one retrieval question with the BGE query prefix."""
    vectors = embed_texts(
        [query_text_for_embedding(question)],
        model_name=model_name,
        normalize=True,
    )
    return vectors[0]


def embed_chunks(
    chunks: Iterable[dict],
    *,
    model_name: str | None = None,
) -> list[list[float]]:
    """Embed each chunk's section text. Metadata URLs are not embedded."""
    texts = []
    for chunk in chunks:
        text = (chunk.get("text") or "").strip()
        source_url = (chunk.get("source_url") or "").strip()
        if not text:
            raise ValueError(f"Chunk {chunk.get('chunk_id')} has empty text.")
        if text == source_url:
            raise ValueError(f"Chunk {chunk.get('chunk_id')} cannot embed a source URL.")
        texts.append(text)
    return embed_passages(texts, model_name=model_name)
