"""Record required-fact coverage from processed scheme documents."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.ingest.documents import load_processed_documents, write_fact_coverage_notes
from src.ingest.extract import REQUIRED_FACT_KEYS
from src.ingest.paths import FACT_COVERAGE_PATH, PROCESSED_DIR
from src.sources import SourceCatalog, load_sources, require_allowed_url

PRESENT_ON_CURRENT_SNAPSHOTS = (
    "expense_ratio",
    "exit_load",
    "minimum_sip",
    "riskometer",
    "benchmark",
)
ABSENT_ON_CURRENT_SNAPSHOTS = (
    "lock_in",
    "statement_process",
    "capital_gains_process",
)


def coverage_from_documents(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Copy coverage flags from processed records. Do not infer facts from HTML."""
    records: list[dict[str, Any]] = []
    for document in documents:
        source_url = require_allowed_url(document["source_url"])
        coverage = document.get("coverage") or {}
        records.append(
            {
                "doc_id": document["doc_id"],
                "scheme_name": document["scheme_name"],
                "source_url": source_url,
                "fetched_at": document.get("fetched_at"),
                "coverage": {key: coverage.get(key, "unclear") for key in REQUIRED_FACT_KEYS},
            }
        )
    return records


def summarize_coverage(records: list[dict[str, Any]]) -> dict[str, Any]:
    present_everywhere = []
    absent_everywhere = []
    mixed = []
    for key in REQUIRED_FACT_KEYS:
        values = {record["coverage"].get(key, "unclear") for record in records}
        if values == {"present"}:
            present_everywhere.append(key)
        elif values == {"absent"}:
            absent_everywhere.append(key)
        else:
            mixed.append(key)
    return {
        "present_on_all_schemes": present_everywhere,
        "absent_on_all_schemes": absent_everywhere,
        "mixed_or_unclear": mixed,
    }


def notes_match_coverage(notes: str, records: list[dict[str, Any]]) -> bool:
    for record in records:
        if record["scheme_name"] not in notes:
            return False
        for key, value in record["coverage"].items():
            if key not in notes or value not in notes:
                return False
    return True


def record_fact_coverage(
    *,
    catalog: SourceCatalog | None = None,
    processed_dir: Path = PROCESSED_DIR,
    notes_path: Path = FACT_COVERAGE_PATH,
    write_notes: bool = True,
) -> dict[str, Any]:
    """Write eval/fact-coverage.md from processed coverage flags."""
    catalog = catalog or load_sources()
    documents = load_processed_documents(catalog=catalog, processed_dir=processed_dir)
    found_ids = {document["doc_id"] for document in documents}
    missing = [doc_id for doc_id in catalog.doc_ids if doc_id not in found_ids]
    if missing:
        raise FileNotFoundError(
            "Processed documents are missing for: " + ", ".join(missing)
        )

    records = coverage_from_documents(documents)
    if write_notes:
        write_fact_coverage_notes(documents, notes_path)

    notes = notes_path.read_text(encoding="utf-8") if notes_path.is_file() else ""
    if notes and not notes_match_coverage(notes, records):
        raise ValueError("Fact-coverage notes do not match processed coverage flags.")

    return {
        "source": "processed_coverage_flags",
        "notes_path": str(notes_path),
        "required_facts": list(REQUIRED_FACT_KEYS),
        "schemes": records,
        "summary": summarize_coverage(records),
    }
