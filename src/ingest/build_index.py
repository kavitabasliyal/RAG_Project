"""Build the local Chroma index from processed section chunks."""

from __future__ import annotations

import atexit
import json
import shutil
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import chromadb

from src.ingest.chunk import chunk_all, load_chunks
from src.ingest.coverage import record_fact_coverage
from src.ingest.documents import load_processed_documents
from src.ingest.embed import embed_chunks, embedding_dimension, get_embedding_model_name
from src.ingest.paths import (
    FACT_COVERAGE_PATH,
    FETCH_STATUS_PATH,
    INDEX_DIR,
    MANIFEST_PATH,
    PROCESSED_DIR,
)
from src.sources import PROJECT_ROOT, SourceCatalog, load_sources, require_allowed_url

COLLECTION_NAME = "scheme_chunks"
EmbedFn = Callable[[list[dict[str, Any]]], list[list[float]]]


def manifest_path(path: Path | None = None) -> Path:
    return path or MANIFEST_PATH


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _coverage_metadata(coverage: Any) -> str | None:
    if coverage is None:
        return None
    if isinstance(coverage, str):
        return coverage
    return json.dumps(coverage, ensure_ascii=False, sort_keys=True)


def chunk_metadata(chunk: dict[str, Any]) -> dict[str, str]:
    source_url = require_allowed_url(chunk["source_url"])
    metadata = {
        "chunk_id": chunk["chunk_id"],
        "doc_id": chunk["doc_id"],
        "scheme_name": chunk["scheme_name"],
        "source_url": source_url,
        "fetched_at": chunk["fetched_at"],
        "section": chunk["section"],
        "title": chunk.get("title") or chunk["section"],
    }
    coverage = _coverage_metadata(chunk.get("coverage"))
    if coverage is not None:
        metadata["coverage"] = coverage
    return metadata


def validate_chunks(chunks: list[dict[str, Any]], catalog: SourceCatalog) -> None:
    if not chunks:
        raise ValueError("No chunks available to index.")
    allowed = set(catalog.urls)
    allowed_ids = set(catalog.doc_ids)
    for chunk in chunks:
        source_url = require_allowed_url(chunk["source_url"], catalog)
        if source_url not in allowed:
            raise ValueError(f"Chunk {chunk.get('chunk_id')} has a non-allow-listed URL.")
        if chunk.get("doc_id") not in allowed_ids:
            raise ValueError(f"Chunk {chunk.get('chunk_id')} has an unknown doc_id.")
        text = (chunk.get("text") or "").strip()
        if not text:
            raise ValueError(f"Chunk {chunk.get('chunk_id')} has empty text.")
        if text == source_url:
            raise ValueError(f"Chunk {chunk.get('chunk_id')} was built from a source URL.")
        if "<html" in text.lower():
            raise ValueError(f"Chunk {chunk.get('chunk_id')} contains raw HTML.")


def load_or_build_chunks(
    *,
    catalog: SourceCatalog,
    processed_dir: Path,
) -> list[dict[str, Any]]:
    chunks_file = processed_dir / "chunks.json"
    if chunks_file.is_file():
        chunks = load_chunks(processed_dir)
        if chunks:
            return chunks
    return chunk_all(catalog=catalog, processed_dir=processed_dir)


def _fetch_status(raw_status_path: Path = FETCH_STATUS_PATH) -> str:
    if not raw_status_path.is_file():
        return "unknown"
    payload = json.loads(raw_status_path.read_text(encoding="utf-8"))
    return str(payload.get("status") or "unknown")


def write_manifest(
    *,
    catalog: SourceCatalog,
    chunks: list[dict[str, Any]],
    documents: list[dict[str, Any]],
    embedding_model: str,
    dimension: int,
    status: str,
    coverage_report: dict[str, Any],
    path: Path = MANIFEST_PATH,
    index_dir: Path = INDEX_DIR,
) -> Path:
    counts: dict[str, int] = {}
    for chunk in chunks:
        counts[chunk["doc_id"]] = counts.get(chunk["doc_id"], 0) + 1

    fetched_dates = sorted(
        {document["fetched_at"] for document in documents if document.get("fetched_at")}
    )
    payload = {
        "amc": catalog.amc,
        "status": status,
        "built_at": _utc_now_iso(),
        "embedding_model": embedding_model,
        "embedding_dimension": dimension,
        "embedding_normalized": True,
        "similarity": "cosine",
        "vector_store": "chromadb",
        "collection": COLLECTION_NAME,
        "index_path": _display_path(index_dir),
        "chunk_count": len(chunks),
        "fetched_at": fetched_dates[-1] if fetched_dates else None,
        "urls": list(catalog.urls),
        "sources": [
            {
                "doc_id": source.doc_id,
                "scheme_name": source.scheme_name,
                "source_url": source.url,
                "fetched_at": next(
                    (
                        document["fetched_at"]
                        for document in documents
                        if document["doc_id"] == source.doc_id
                    ),
                    None,
                ),
                "chunk_count": counts.get(source.doc_id, 0),
            }
            for source in catalog.sources
        ],
        "coverage": coverage_report.get("summary"),
        "fact_coverage_notes": "eval/fact-coverage.md",
    }
    return _write_json(path, payload)


_client_lock = threading.RLock()
_writable_indexes: set[Path] = set()
_read_copies: dict[Path, tuple[tuple, Path]] = {}
_copy_root: Path | None = None


def get_chroma_client(index_dir: Path = INDEX_DIR):
    index_dir.mkdir(parents=True, exist_ok=True)
    with _client_lock:
        _writable_indexes.add(index_dir.resolve())
    return chromadb.PersistentClient(path=str(index_dir))


def _index_fingerprint(index_dir: Path) -> tuple:
    return tuple(
        (path.relative_to(index_dir).as_posix(), path.stat().st_size, path.stat().st_mtime_ns)
        for path in sorted(index_dir.rglob("*"))
        if path.is_file()
    )


def _read_client(index_dir: Path):
    """Open a temporary copy of the index. Chroma rewrites files when it opens them, which
    would dirty the tracked data/index and block the next git pull of a refresh."""
    global _copy_root
    source = index_dir.resolve()
    with _client_lock:
        if source in _writable_indexes or not source.is_dir():
            return get_chroma_client(index_dir)
        fingerprint = _index_fingerprint(source)
        cached = _read_copies.get(source)
        if cached is None or cached[0] != fingerprint:
            if _copy_root is None:
                _copy_root = Path(tempfile.mkdtemp(prefix="faq-index-"))
                atexit.register(shutil.rmtree, _copy_root, ignore_errors=True)
            copy = Path(tempfile.mkdtemp(dir=_copy_root)) / "index"
            shutil.copytree(source, copy)
            cached = (fingerprint, copy)
            _read_copies[source] = cached
        return chromadb.PersistentClient(path=str(cached[1]))


def reset_collection(client, name: str = COLLECTION_NAME):
    existing = {collection.name for collection in client.list_collections()}
    if name in existing:
        client.delete_collection(name)
    return client.create_collection(
        name=name,
        metadata={"hnsw:space": "cosine"},
        embedding_function=None,
    )


def get_collection(index_dir: Path = INDEX_DIR, name: str = COLLECTION_NAME):
    client = _read_client(index_dir)
    return client.get_collection(name)


def index_exists(index_dir: Path = INDEX_DIR, name: str = COLLECTION_NAME) -> bool:
    if not index_dir.exists():
        return False
    try:
        collection = get_collection(index_dir, name)
    except Exception:
        return False
    return collection.count() > 0


def build_index(
    *,
    catalog: SourceCatalog | None = None,
    processed_dir: Path = PROCESSED_DIR,
    index_dir: Path = INDEX_DIR,
    manifest_file: Path = MANIFEST_PATH,
    notes_path: Path = FACT_COVERAGE_PATH,
    embedding_model: str | None = None,
    embed_fn: EmbedFn | None = None,
) -> dict[str, Any]:
    """Embed processed section chunks and rebuild the local Chroma index.

    This job reads allow-listed processed records only. It does not fetch pages.
    """
    catalog = catalog or load_sources()
    model_name = embedding_model or get_embedding_model_name()
    documents = load_processed_documents(catalog=catalog, processed_dir=processed_dir)
    found_ids = {document["doc_id"] for document in documents}
    missing = [doc_id for doc_id in catalog.doc_ids if doc_id not in found_ids]
    if missing:
        raise FileNotFoundError(
            "Processed documents are missing for: " + ", ".join(missing)
        )

    chunks = load_or_build_chunks(catalog=catalog, processed_dir=processed_dir)
    validate_chunks(chunks, catalog)

    if embed_fn is None:
        vectors = embed_chunks(chunks, model_name=model_name)
        dimension = embedding_dimension(model_name)
    else:
        vectors = embed_fn(chunks)
        dimension = len(vectors[0]) if vectors else 0

    if len(vectors) != len(chunks):
        raise ValueError("Embedding count does not match chunk count.")

    client = get_chroma_client(index_dir)
    collection = reset_collection(client)
    collection.add(
        ids=[chunk["chunk_id"] for chunk in chunks],
        embeddings=vectors,
        documents=[chunk["text"] for chunk in chunks],
        metadatas=[chunk_metadata(chunk) for chunk in chunks],
    )

    coverage_report = record_fact_coverage(
        catalog=catalog,
        processed_dir=processed_dir,
        notes_path=notes_path,
        write_notes=True,
    )

    fetch_status = _fetch_status()
    status = "success" if fetch_status in {"success", "unknown"} else fetch_status
    if any(source["chunk_count"] == 0 for source in [
        {"chunk_count": sum(1 for chunk in chunks if chunk["doc_id"] == doc_id)}
        for doc_id in catalog.doc_ids
    ]):
        status = "partial"

    write_manifest(
        catalog=catalog,
        chunks=chunks,
        documents=documents,
        embedding_model=model_name,
        dimension=dimension,
        status=status,
        coverage_report=coverage_report,
        path=manifest_file,
        index_dir=index_dir,
    )
    return json.loads(manifest_file.read_text(encoding="utf-8"))


def main() -> None:
    manifest = build_index()
    print(f"Index status: {manifest['status']}")
    print(f"Embedding model: {manifest['embedding_model']}")
    print(f"Chunks indexed: {manifest['chunk_count']}")
    print(f"Fetched at: {manifest['fetched_at']}")
    for source in manifest["sources"]:
        print(f"- {source['doc_id']}: {source['chunk_count']} chunks @ {source['source_url']}")
    summary = manifest.get("coverage") or {}
    print("Present on all schemes: " + ", ".join(summary.get("present_on_all_schemes") or []))
    print("Absent on all schemes: " + ", ".join(summary.get("absent_on_all_schemes") or []))
    print(f"Wrote {MANIFEST_PATH} and {FACT_COVERAGE_PATH}")


if __name__ == "__main__":
    main()
