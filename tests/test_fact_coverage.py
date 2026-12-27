"""Phase 1 checks for required-fact coverage notes."""

from pathlib import Path

from src.ingest.coverage import (
    ABSENT_ON_CURRENT_SNAPSHOTS,
    PRESENT_ON_CURRENT_SNAPSHOTS,
    record_fact_coverage,
)
from src.ingest.documents import load_processed_documents
from src.ingest.extract import REQUIRED_FACT_KEYS
from src.sources import load_sources

PROCESSED_DIR = Path(__file__).resolve().parents[1] / "data" / "processed"
NOTES_PATH = Path(__file__).resolve().parents[1] / "eval" / "fact-coverage.md"


def test_processed_coverage_flags_match_current_snapshots():
    documents = load_processed_documents()
    assert len(documents) == 5
    for document in documents:
        coverage = document["coverage"]
        for key in REQUIRED_FACT_KEYS:
            assert coverage[key] in {"present", "absent"}
        for key in PRESENT_ON_CURRENT_SNAPSHOTS:
            assert coverage[key] == "present", f"{document['doc_id']} missing {key}"
        for key in ABSENT_ON_CURRENT_SNAPSHOTS:
            assert coverage[key] == "absent", f"{document['doc_id']} unexpectedly has {key}"


def test_fact_coverage_notes_record_processed_flags(tmp_path):
    catalog = load_sources()
    processed_dir = tmp_path / "processed"
    processed_dir.mkdir()
    for source in catalog.sources:
        document = (PROCESSED_DIR / f"{source.doc_id}.json").read_text(encoding="utf-8")
        (processed_dir / f"{source.doc_id}.json").write_text(document, encoding="utf-8")

    notes_path = tmp_path / "fact-coverage.md"
    report = record_fact_coverage(
        catalog=catalog,
        processed_dir=processed_dir,
        notes_path=notes_path,
    )
    notes = notes_path.read_text(encoding="utf-8")

    assert report["summary"]["present_on_all_schemes"] == list(PRESENT_ON_CURRENT_SNAPSHOTS)
    assert report["summary"]["absent_on_all_schemes"] == list(ABSENT_ON_CURRENT_SNAPSHOTS)
    assert report["summary"]["mixed_or_unclear"] == []
    assert "Coverage is taken from the processed scheme records" in notes
    for source in catalog.sources:
        assert source.scheme_name in notes
        assert source.url not in notes
    for key in PRESENT_ON_CURRENT_SNAPSHOTS:
        assert key in notes
    for key in ABSENT_ON_CURRENT_SNAPSHOTS:
        assert key in notes
    assert "absent" in notes
    assert "present" in notes


def test_repo_fact_coverage_notes_exist_and_match_processed_records():
    report = record_fact_coverage(write_notes=False)
    notes = NOTES_PATH.read_text(encoding="utf-8")
    assert NOTES_PATH.is_file()
    assert report["summary"]["present_on_all_schemes"] == list(PRESENT_ON_CURRENT_SNAPSHOTS)
    assert report["summary"]["absent_on_all_schemes"] == list(ABSENT_ON_CURRENT_SNAPSHOTS)
    for scheme in report["schemes"]:
        assert scheme["scheme_name"] in notes
        for key, value in scheme["coverage"].items():
            assert key in notes
            assert value in notes
