"""Build retrieval chunks from processed scheme sections."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.ingest.documents import corpus_path, load_processed_documents
from src.ingest.paths import CHUNKS_PATH, PROCESSED_DIR
from src.sources import SourceCatalog, load_sources, require_allowed_url

MAX_SECTION_CHARS = 600
REQUIRED_CHUNK_FIELDS = (
    "chunk_id",
    "doc_id",
    "scheme_name",
    "source_url",
    "fetched_at",
    "section",
    "title",
    "text",
)
SECTION_COVERAGE_KEYS = {
    "expense_ratio": ("expense_ratio",),
    "exit_load": ("exit_load",),
    "minimum_investment": ("minimum_sip",),
    "lock_in": ("lock_in",),
    "riskometer": ("riskometer",),
    "benchmark": ("benchmark",),
    "process": ("statement_process", "capital_gains_process"),
}


def chunks_path(processed_dir: Path = PROCESSED_DIR) -> Path:
    if processed_dir == PROCESSED_DIR:
        return CHUNKS_PATH
    return processed_dir / "chunks.json"


def _scheme_line(scheme_name: str) -> str:
    return f"Scheme: {scheme_name}"


def _ensure_scheme_name(text: str, scheme_name: str) -> str:
    scheme_line = _scheme_line(scheme_name)
    stripped = text.strip()
    if stripped.startswith(scheme_line):
        return stripped
    if not stripped:
        return scheme_line
    return f"{scheme_line}\n{stripped}"


def _split_long_section(text: str, scheme_name: str) -> list[str]:
    """Keep short sections intact. Split only oversized sections on labeled lines."""
    normalized = _ensure_scheme_name(text, scheme_name)
    if len(normalized) <= MAX_SECTION_CHARS:
        return [normalized]

    scheme_line = _scheme_line(scheme_name)
    labeled_lines = [line.strip() for line in normalized.splitlines() if line.strip()]
    parts: list[str] = []
    current: list[str] = [scheme_line]

    for line in labeled_lines:
        if line == scheme_line:
            continue
        candidate = "\n".join([*current, line])
        if len(current) > 1 and len(candidate) > MAX_SECTION_CHARS:
            parts.append("\n".join(current))
            current = [scheme_line, line]
        else:
            current.append(line)

    if len(current) > 1 or not parts:
        parts.append("\n".join(current))
    return parts


def _coverage_for_section(section_id: str, coverage: dict[str, Any]) -> str | dict[str, str] | None:
    keys = SECTION_COVERAGE_KEYS.get(section_id)
    if not keys:
        return None
    values = {key: coverage.get(key, "unclear") for key in keys}
    if len(keys) == 1:
        return values[keys[0]]
    return values


def chunk_document(document: dict[str, Any]) -> list[dict[str, Any]]:
    """Turn one processed scheme record into section chunks."""
    source_url = require_allowed_url(document["source_url"])
    doc_id = document["doc_id"]
    scheme_name = document["scheme_name"]
    fetched_at = document["fetched_at"]
    coverage = document.get("coverage") or {}
    sections = document.get("sections") or []
    if not sections:
        raise ValueError(f"Processed document {doc_id} has no sections to chunk.")

    chunks: list[dict[str, Any]] = []
    for section in sections:
        section_id = section["section"]
        title = section.get("title") or section_id
        text = section.get("text") or ""
        if not text.strip():
            raise ValueError(f"Processed document {doc_id} has an empty {section_id} section.")
        if text.strip() == source_url:
            raise ValueError(f"Processed document {doc_id} cannot chunk a source URL as section text.")

        parts = _split_long_section(text, scheme_name)
        for index, part in enumerate(parts, start=1):
            chunk_id = f"{doc_id}:{section_id}" if len(parts) == 1 else f"{doc_id}:{section_id}:{index}"
            chunk: dict[str, Any] = {
                "chunk_id": chunk_id,
                "doc_id": doc_id,
                "scheme_name": scheme_name,
                "source_url": source_url,
                "fetched_at": fetched_at,
                "section": section_id,
                "title": title,
                "text": part,
            }
            section_coverage = _coverage_for_section(section_id, coverage)
            if section_coverage is not None:
                chunk["coverage"] = section_coverage
            chunks.append(chunk)
    return chunks


def chunk_documents(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    for document in documents:
        chunks.extend(chunk_document(document))
    return chunks


def write_chunks(
    chunks: list[dict[str, Any]],
    processed_dir: Path = PROCESSED_DIR,
) -> Path:
    processed_dir.mkdir(parents=True, exist_ok=True)
    path = chunks_path(processed_dir)
    payload = {
        "chunking": "section",
        "source": "data/processed",
        "chunk_count": len(chunks),
        "chunks": chunks,
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def load_chunks(processed_dir: Path = PROCESSED_DIR) -> list[dict[str, Any]]:
    path = chunks_path(processed_dir)
    payload = json.loads(path.read_text(encoding="utf-8"))
    return list(payload.get("chunks") or [])


def mark_corpus_chunked(
    chunk_count: int,
    processed_dir: Path = PROCESSED_DIR,
) -> Path | None:
    path = corpus_path(processed_dir)
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["chunking"] = "complete"
    payload["chunk_count"] = chunk_count
    payload["note"] = (
        "Chunks were built from processed facts and sections. "
        "Raw HTML and source URLs were not chunked."
    )
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def chunk_all(
    *,
    catalog: SourceCatalog | None = None,
    processed_dir: Path = PROCESSED_DIR,
) -> list[dict[str, Any]]:
    """Chunk every allow-listed processed document. Does not read raw HTML."""
    catalog = catalog or load_sources()
    documents = load_processed_documents(catalog=catalog, processed_dir=processed_dir)
    found_ids = {document["doc_id"] for document in documents}
    missing = [doc_id for doc_id in catalog.doc_ids if doc_id not in found_ids]
    if missing:
        raise FileNotFoundError(
            "Processed documents are missing for: " + ", ".join(missing)
        )

    chunks = chunk_documents(documents)
    write_chunks(chunks, processed_dir)
    mark_corpus_chunked(len(chunks), processed_dir)
    return chunks


def main() -> None:
    chunks = chunk_all()
    print(f"Wrote {len(chunks)} section chunks to {chunks_path()}")
    by_doc: dict[str, int] = {}
    for chunk in chunks:
        by_doc[chunk["doc_id"]] = by_doc.get(chunk["doc_id"], 0) + 1
    for doc_id, count in by_doc.items():
        print(f"- {doc_id}: {count} chunks")


if __name__ == "__main__":
    main()
