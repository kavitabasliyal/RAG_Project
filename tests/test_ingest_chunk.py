"""Phase 1 checks for section-aware chunking of processed scheme records."""

from pathlib import Path

import pytest

from src.ingest.chunk import chunk_all, chunk_document, load_chunks
from src.ingest.documents import write_corpus_catalog, write_processed_document
from src.sources import FROZEN_URLS, SourceNotAllowedError, load_sources

PROCESSED_DIR = Path(__file__).resolve().parents[1] / "data" / "processed"
EXPECTED_SECTIONS = (
    "identity",
    "expense_ratio",
    "exit_load",
    "minimum_investment",
    "lock_in",
    "riskometer",
    "benchmark",
    "investment_objective",
    "tax_and_stamp_duty",
    "registrar",
    "snapshot",
    "process",
    "performance_reference",
)


def _load_processed(doc_id: str) -> dict:
    import json

    return json.loads((PROCESSED_DIR / f"{doc_id}.json").read_text(encoding="utf-8"))


def test_chunk_document_emits_one_chunk_per_section():
    document = _load_processed("hdfc-mid-cap")
    chunks = chunk_document(document)

    assert len(chunks) == 13
    assert [chunk["section"] for chunk in chunks] == list(EXPECTED_SECTIONS)
    assert chunks[0]["chunk_id"] == "hdfc-mid-cap:identity"
    for chunk, section in zip(chunks, document["sections"], strict=True):
        assert chunk["text"] == section["text"]
        assert chunk["title"] == section["title"]
        assert chunk["scheme_name"] == document["scheme_name"]
        assert chunk["source_url"] == document["source_url"]
        assert chunk["fetched_at"] == document["fetched_at"]
        assert chunk["text"].startswith(f"Scheme: {document['scheme_name']}")
        assert document["source_url"] not in chunk["text"]
        assert "<html" not in chunk["text"].lower()


def test_chunk_keeps_related_facts_and_absent_sections():
    document = _load_processed("hdfc-small-cap")
    chunks = {chunk["section"]: chunk for chunk in chunk_document(document)}

    facts = document["facts"]
    expense = chunks["expense_ratio"]
    assert f"Expense ratio: {facts['expense_ratio']}" in expense["text"]
    assert "Expense ratio note:" in expense["text"]
    assert expense["coverage"] == "present"

    minimums = chunks["minimum_investment"]
    assert f"Minimum SIP: {facts['minimum_sip']}" in minimums["text"]
    assert f"Minimum lumpsum investment: {facts['minimum_lumpsum']}" in minimums["text"]
    assert minimums["coverage"] == "present"

    lock_in = chunks["lock_in"]
    assert "not stated on this page" in lock_in["text"]
    assert lock_in["coverage"] == "absent"

    process = chunks["process"]
    assert "Statement download process: not stated on this page" in process["text"]
    assert process["coverage"] == {
        "statement_process": "absent",
        "capital_gains_process": "absent",
    }

    identity = chunks["identity"]
    assert "coverage" not in identity


def test_chunk_document_rejects_non_allow_listed_url():
    document = _load_processed("hdfc-large-cap")
    document["source_url"] = "https://groww.in/mutual-funds/hdfc-flexi-cap-fund-direct-growth"
    with pytest.raises(SourceNotAllowedError):
        chunk_document(document)


def test_long_section_splits_on_labeled_lines_and_repeats_scheme_name():
    document = _load_processed("hdfc-multi-cap")
    long_lines = [f"Scheme: {document['scheme_name']}"]
    long_lines.extend(f"Fact {index}: {'value ' * 20}".strip() for index in range(12))
    document["sections"] = [
        {
            "section": "identity",
            "title": "Scheme identity",
            "text": "\n".join(long_lines),
        }
    ]

    chunks = chunk_document(document)
    assert len(chunks) > 1
    for index, chunk in enumerate(chunks, start=1):
        assert chunk["chunk_id"] == f"hdfc-multi-cap:identity:{index}"
        assert chunk["text"].startswith(f"Scheme: {document['scheme_name']}")
        assert len(chunk["text"]) <= 600 or chunk["text"].count("\n") == 1


def test_chunk_all_reads_processed_records_and_writes_65_chunks(tmp_path):
    catalog = load_sources()
    processed_dir = tmp_path / "processed"
    processed_dir.mkdir()
    documents = []
    for source in catalog.sources:
        document = _load_processed(source.doc_id)
        write_processed_document(document, processed_dir)
        documents.append(document)
    write_corpus_catalog(documents, catalog=catalog, processed_dir=processed_dir)

    chunks = chunk_all(catalog=catalog, processed_dir=processed_dir)
    stored = load_chunks(processed_dir)

    assert len(chunks) == 65
    assert stored == chunks
    assert {chunk["source_url"] for chunk in chunks} == set(FROZEN_URLS)
    assert {chunk["doc_id"] for chunk in chunks} == set(catalog.doc_ids)
    for doc_id in catalog.doc_ids:
        scheme_chunks = [chunk for chunk in chunks if chunk["doc_id"] == doc_id]
        assert len(scheme_chunks) == 13
        assert [chunk["section"] for chunk in scheme_chunks] == list(EXPECTED_SECTIONS)

    corpus = (processed_dir / "corpus.json").read_text(encoding="utf-8")
    assert '"chunking": "complete"' in corpus
    assert '"chunk_count": 65' in corpus
