"""Write structured processed documents for later RAG chunking."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from src.ingest.extract import extract_document_payload
from src.ingest.fetch import load_snapshot_meta, snapshot_html_path
from src.ingest.paths import CORPUS_PATH, FACT_COVERAGE_PATH, PROCESSED_DIR, RAW_DIR
from src.sources import Source, SourceCatalog, load_sources, require_allowed_url

REQUIRED_DOCUMENT_FIELDS = (
    "doc_id",
    "scheme_name",
    "source_url",
    "fetched_at",
    "facts",
    "sections",
    "coverage",
    "content",
)


def processed_document_path(doc_id: str, processed_dir: Path = PROCESSED_DIR) -> Path:
    return processed_dir / f"{doc_id}.json"


def corpus_path(processed_dir: Path = PROCESSED_DIR) -> Path:
    if processed_dir == PROCESSED_DIR:
        return CORPUS_PATH
    return processed_dir / "corpus.json"


def fetched_at_date(fetched_at: str) -> str:
    """Return YYYY-MM-DD for the last-updated footer."""
    try:
        return datetime.fromisoformat(fetched_at.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return fetched_at[:10]


def build_document(source: Source, html: str, fetched_at: str) -> dict:
    source_url = require_allowed_url(source.url)
    payload = extract_document_payload(html, source)
    return {
        "doc_id": source.doc_id,
        "scheme_name": source.scheme_name,
        "source_url": source_url,
        "fetched_at": fetched_at_date(fetched_at),
        "facts": payload["facts"],
        "sections": payload["sections"],
        "coverage": payload["coverage"],
        "content": payload["content"],
    }


def write_processed_document(document: dict, processed_dir: Path = PROCESSED_DIR) -> Path:
    processed_dir.mkdir(parents=True, exist_ok=True)
    path = processed_document_path(document["doc_id"], processed_dir)
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def load_processed_document(doc_id: str, processed_dir: Path = PROCESSED_DIR) -> dict:
    path = processed_document_path(doc_id, processed_dir)
    return json.loads(path.read_text(encoding="utf-8"))


def load_processed_documents(
    catalog: SourceCatalog | None = None,
    processed_dir: Path = PROCESSED_DIR,
) -> list[dict]:
    catalog = catalog or load_sources()
    documents: list[dict] = []
    for source in catalog.sources:
        path = processed_document_path(source.doc_id, processed_dir)
        if path.is_file():
            documents.append(json.loads(path.read_text(encoding="utf-8")))
    return documents


def write_corpus_catalog(
    documents: list[dict],
    *,
    catalog: SourceCatalog | None = None,
    processed_dir: Path = PROCESSED_DIR,
) -> Path:
    catalog = catalog or load_sources()
    fetched_dates = sorted({document["fetched_at"] for document in documents if document.get("fetched_at")})
    payload = {
        "amc": catalog.amc,
        "document_count": len(documents),
        "fetched_at": fetched_dates[-1] if fetched_dates else None,
        "chunking": "pending",
        "note": "Chunk later from processed facts and sections. Do not chunk raw HTML or source URLs.",
        "documents": [
            {
                "doc_id": document["doc_id"],
                "scheme_name": document["scheme_name"],
                "source_url": document["source_url"],
                "fetched_at": document["fetched_at"],
                "path": f"data/processed/{document['doc_id']}.json",
                "section_count": len(document.get("sections") or []),
                "coverage": document.get("coverage") or {},
            }
            for document in documents
        ],
    }
    processed_dir.mkdir(parents=True, exist_ok=True)
    path = corpus_path(processed_dir)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def write_fact_coverage_notes(
    documents: list[dict],
    path: Path = FACT_COVERAGE_PATH,
) -> Path:
    headers = (
        "expense_ratio",
        "exit_load",
        "minimum_sip",
        "lock_in",
        "riskometer",
        "benchmark",
        "statement_process",
        "capital_gains_process",
    )
    present_everywhere = []
    absent_everywhere = []
    for key in headers:
        values = {(document.get("coverage") or {}).get(key, "unclear") for document in documents}
        if values == {"present"}:
            present_everywhere.append(key)
        elif values == {"absent"}:
            absent_everywhere.append(key)

    fetched_dates = sorted({document.get("fetched_at") for document in documents if document.get("fetched_at")})
    snapshot_date = fetched_dates[-1] if fetched_dates else "unknown"
    lines = [
        "# Fact coverage",
        "",
        "Coverage is taken from the processed scheme records, not from raw HTML.",
        "Absent facts stay Gaps. The assistant must not invent them later.",
        "",
        f"Current snapshots (`fetched_at` {snapshot_date}):",
        "",
        "- Present on all five schemes: "
        + (", ".join(present_everywhere) if present_everywhere else "none"),
        "- Absent on all five schemes: "
        + (", ".join(absent_everywhere) if absent_everywhere else "none"),
        "",
        "| Scheme | " + " | ".join(headers) + " |",
        "|---| " + " | ".join("---" for _ in headers) + " |",
    ]
    for document in documents:
        coverage = document.get("coverage") or {}
        values = [coverage.get(key, "unclear") for key in headers]
        lines.append(f"| {document['scheme_name']} | " + " | ".join(values) + " |")
    lines.extend(
        [
            "",
            "Notes:",
            "",
            "- Expense ratio, exit load, minimum SIP, riskometer, and benchmark are recorded as present when those labels appear on the scheme page.",
            "- Lock-in is recorded as absent when the page does not state a lock-in period.",
            "- Statement-download and capital-gains report process text is recorded only if it appears on the scheme page.",
            "- Tax implication text is stored as a scheme fact when present. It is not treated as a download process.",
            "- Performance questions should use the matching scheme URL. Return figures are not stored for calculation.",
            "",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def extract_all(
    *,
    catalog: SourceCatalog | None = None,
    raw_dir: Path = RAW_DIR,
    processed_dir: Path = PROCESSED_DIR,
    write_coverage: bool = True,
) -> list[dict]:
    """Extract processed documents from existing raw snapshots only."""
    catalog = catalog or load_sources()
    documents: list[dict] = []
    for source in catalog.sources:
        html_path = snapshot_html_path(source.doc_id, raw_dir)
        meta = load_snapshot_meta(source.doc_id, raw_dir)
        if not html_path.is_file() or not meta or not meta.get("fetched_at"):
            continue
        html = html_path.read_text(encoding="utf-8")
        document = build_document(source, html, meta["fetched_at"])
        write_processed_document(document, processed_dir)
        documents.append(document)
    if documents:
        write_corpus_catalog(documents, catalog=catalog, processed_dir=processed_dir)
        if write_coverage and processed_dir == PROCESSED_DIR:
            write_fact_coverage_notes(documents)
    return documents
