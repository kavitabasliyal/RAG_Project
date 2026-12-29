"""Phase 1 checks for BGE embedding setup and the local Chroma index."""

import json
import shutil
from pathlib import Path

import pytest

from src.ingest.build_index import COLLECTION_NAME, build_index, get_collection, index_exists
from src.ingest.chunk import chunk_all, load_chunks
from src.ingest.coverage import ABSENT_ON_CURRENT_SNAPSHOTS, PRESENT_ON_CURRENT_SNAPSHOTS
from src.ingest.documents import write_corpus_catalog, write_processed_document
from src.ingest.embed import (
    DEFAULT_EMBEDDING_MODEL,
    QUERY_PREFIX,
    embed_passages,
    query_text_for_embedding,
)
from src.sources import FROZEN_URLS, load_sources

PROCESSED_DIR = Path(__file__).resolve().parents[1] / "data" / "processed"


def _fake_embed(chunks):
    vectors = []
    for index, chunk in enumerate(chunks):
        vector = [0.0] * 8
        vector[index % 8] = 1.0
        vectors.append(vector)
        assert chunk["text"] != chunk["source_url"]
        assert "<html" not in chunk["text"].lower()
    return vectors


def _copy_processed(tmp_path: Path) -> Path:
    catalog = load_sources()
    processed_dir = tmp_path / "processed"
    processed_dir.mkdir()
    documents = []
    for source in catalog.sources:
        payload = json.loads((PROCESSED_DIR / f"{source.doc_id}.json").read_text(encoding="utf-8"))
        write_processed_document(payload, processed_dir)
        documents.append(payload)
    write_corpus_catalog(documents, catalog=catalog, processed_dir=processed_dir)
    chunk_all(catalog=catalog, processed_dir=processed_dir)
    return processed_dir


def test_default_embedding_model_is_bge_small(monkeypatch):
    monkeypatch.delenv("EMBEDDING_MODEL", raising=False)
    from src.ingest.embed import get_embedding_model_name

    assert DEFAULT_EMBEDDING_MODEL == "BAAI/bge-small-en-v1.5"
    assert get_embedding_model_name() == "BAAI/bge-small-en-v1.5"


def test_query_embedding_uses_bge_prefix():
    question = "What is the exit load of HDFC Large Cap Fund Direct Growth?"
    assert query_text_for_embedding(question) == f"{QUERY_PREFIX}{question}"
    assert query_text_for_embedding(f"{QUERY_PREFIX}{question}").startswith(QUERY_PREFIX)


def test_passage_embedding_rejects_source_url():
    with pytest.raises(ValueError, match="source URL"):
        embed_passages([FROZEN_URLS[0]])


def test_build_index_stores_chunk_metadata_and_manifest(tmp_path):
    catalog = load_sources()
    processed_dir = _copy_processed(tmp_path)
    index_dir = tmp_path / "index"
    manifest_file = tmp_path / "manifest.json"
    notes_path = tmp_path / "fact-coverage.md"

    manifest = build_index(
        catalog=catalog,
        processed_dir=processed_dir,
        index_dir=index_dir,
        manifest_file=manifest_file,
        notes_path=notes_path,
        embedding_model=DEFAULT_EMBEDDING_MODEL,
        embed_fn=_fake_embed,
    )

    chunks = load_chunks(processed_dir)
    collection = get_collection(index_dir, COLLECTION_NAME)
    stored = collection.get(include=["documents", "metadatas"])

    assert manifest["embedding_model"] == "BAAI/bge-small-en-v1.5"
    assert manifest["similarity"] == "cosine"
    assert manifest["embedding_normalized"] is True
    assert manifest["chunk_count"] == 65
    assert manifest["urls"] == list(FROZEN_URLS)
    assert manifest["coverage"]["present_on_all_schemes"] == list(PRESENT_ON_CURRENT_SNAPSHOTS)
    assert manifest["coverage"]["absent_on_all_schemes"] == list(ABSENT_ON_CURRENT_SNAPSHOTS)
    assert index_exists(index_dir)
    assert collection.count() == 65
    assert set(stored["ids"]) == {chunk["chunk_id"] for chunk in chunks}

    for metadata, document in zip(stored["metadatas"], stored["documents"], strict=True):
        assert metadata["source_url"] in FROZEN_URLS
        assert metadata["fetched_at"]
        assert metadata["doc_id"]
        assert document != metadata["source_url"]
        assert metadata["source_url"] not in document

    notes = notes_path.read_text(encoding="utf-8")
    assert "expense_ratio" in notes
    assert "lock_in" in notes
    written = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert written["fact_coverage_notes"] == "eval/fact-coverage.md"
    for source in written["sources"]:
        assert source["chunk_count"] == 13
        assert source["source_url"] in FROZEN_URLS


def test_reading_index_leaves_its_files_unchanged(tmp_path):
    index_dir = tmp_path / "index"
    build_index(
        catalog=load_sources(),
        processed_dir=_copy_processed(tmp_path),
        index_dir=index_dir,
        manifest_file=tmp_path / "manifest.json",
        notes_path=tmp_path / "fact-coverage.md",
        embedding_model=DEFAULT_EMBEDDING_MODEL,
        embed_fn=_fake_embed,
    )
    published = tmp_path / "published"
    shutil.copytree(index_dir, published)

    def snapshot():
        return {
            path.relative_to(published): path.read_bytes()
            for path in published.rglob("*")
            if path.is_file()
        }

    before = snapshot()
    collection = get_collection(published, COLLECTION_NAME)
    assert collection.count() == 65
    collection.query(query_embeddings=[[1.0] + [0.0] * 7], n_results=1)
    assert index_exists(published)
    assert snapshot() == before
