"""Phase 7 checks for the daily refresh: the full ingestion entrypoint and the refresh gate."""

import json
import shutil
from datetime import date
from pathlib import Path

import pytest

from src.ingest import run_all
from src.ingest.build_index import build_index
from src.ingest.chunk import chunk_all
from src.ingest.documents import write_corpus_catalog, write_processed_document
from src.ingest.embed import DEFAULT_EMBEDDING_MODEL
from src.ingest.verify import verify_corpus
from src.sources import FROZEN_URLS, load_sources

REAL_PROCESSED = Path(__file__).resolve().parents[1] / "data" / "processed"


def _embed_384(chunks):
    vectors = []
    for index, _chunk in enumerate(chunks):
        vector = [0.0] * 384
        vector[index % 384] = 1.0
        vectors.append(vector)
    return vectors


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    monkeypatch.setattr("src.ingest.build_index._fetch_status", lambda: "success")
    catalog = load_sources()
    processed = tmp_path / "processed"
    processed.mkdir()
    documents = []
    for source in catalog.sources:
        payload = json.loads((REAL_PROCESSED / f"{source.doc_id}.json").read_text(encoding="utf-8"))
        write_processed_document(payload, processed)
        documents.append(payload)
    write_corpus_catalog(documents, catalog=catalog, processed_dir=processed)
    chunk_all(catalog=catalog, processed_dir=processed)

    paths = {
        "processed_dir": processed,
        "index_dir": tmp_path / "index",
        "manifest_file": tmp_path / "manifest.json",
        "fetch_status_file": tmp_path / "fetch_status.json",
    }
    manifest = build_index(
        catalog=catalog,
        processed_dir=processed,
        index_dir=paths["index_dir"],
        manifest_file=paths["manifest_file"],
        notes_path=tmp_path / "fact-coverage.md",
        embedding_model=DEFAULT_EMBEDDING_MODEL,
        embed_fn=_embed_384,
    )
    _write_fetch_status(paths["fetch_status_file"], catalog, ok=True)

    previous = tmp_path / "previous"
    shutil.copytree(processed, previous / "processed")
    return {
        "tmp": tmp_path,
        "paths": paths,
        "previous": previous,
        "today": date.fromisoformat(manifest["fetched_at"]),
    }


def _write_fetch_status(path: Path, catalog, *, ok: bool) -> None:
    results = [
        {
            "doc_id": source.doc_id,
            "ok": ok or index > 0,
            "http_status": 200 if ok or index > 0 else 503,
            "error": None if ok or index > 0 else "HTTP 503",
        }
        for index, source in enumerate(catalog.sources)
    ]
    payload = {"status": "success" if ok else "partial", "results": results}
    path.write_text(json.dumps(payload), encoding="utf-8")


def _verify(corpus, **overrides):
    kwargs = {
        "previous_dir": corpus["previous"],
        "today": corpus["today"],
        "smoke": False,
        **corpus["paths"],
        **overrides,
    }
    return verify_corpus(**kwargs)


def _failed(report) -> set[str]:
    return {check.name for check in report.checks if not check.ok}


def _edit_json(path: Path, edit) -> None:
    payload = json.loads(path.read_text(encoding="utf-8"))
    edit(payload)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_gate_passes_on_a_clean_refresh(corpus):
    report = _verify(corpus)
    assert report.passed, report.to_markdown()
    assert report.baseline
    assert report.fact_changes == {}


def test_partial_fetch_fails_the_gate(corpus):
    _write_fetch_status(corpus["paths"]["fetch_status_file"], load_sources(), ok=False)
    report = _verify(corpus)
    assert _failed(report) == {"Fetch status"}


def test_wrong_chunk_count_fails_the_gate(corpus):
    chunks_file = corpus["paths"]["processed_dir"] / "chunks.json"
    _edit_json(chunks_file, lambda payload: payload["chunks"].pop())
    report = _verify(corpus)
    assert "Corpus shape" in _failed(report)
    assert "Index matches chunks" in _failed(report)


def test_stale_chunks_fail_the_gate(corpus):
    chunks_file = corpus["paths"]["processed_dir"] / "chunks.json"

    def make_stale(payload):
        for chunk in payload["chunks"]:
            if chunk["doc_id"] == "hdfc-mid-cap":
                chunk["fetched_at"] = "2026-01-01"

    _edit_json(chunks_file, make_stale)
    report = _verify(corpus)
    assert "Corpus shape" in _failed(report)


def test_non_allow_listed_url_fails_the_gate(corpus):
    chunks_file = corpus["paths"]["processed_dir"] / "chunks.json"

    def swap_url(payload):
        payload["chunks"][0]["source_url"] = "https://groww.in/mutual-funds/hdfc-flexi-cap-fund-direct-growth"

    _edit_json(chunks_file, swap_url)
    report = _verify(corpus)
    assert "Allow-list" in _failed(report)


def test_lost_required_fact_fails_the_gate(corpus):
    doc_file = corpus["paths"]["processed_dir"] / "hdfc-mid-cap.json"
    _edit_json(doc_file, lambda payload: payload["coverage"].update(expense_ratio="absent"))
    report = _verify(corpus)
    assert _failed(report) == {"Coverage regression"}
    failed = next(check for check in report.checks if check.name == "Coverage regression")
    assert "hdfc-mid-cap: expense_ratio" in failed.detail


def test_changed_fact_value_passes_and_is_reported(corpus):
    current_doc = corpus["paths"]["processed_dir"] / "hdfc-mid-cap.json"
    current = json.loads(current_doc.read_text(encoding="utf-8"))["facts"]["expense_ratio"]
    previous_doc = corpus["previous"] / "processed" / "hdfc-mid-cap.json"
    _edit_json(previous_doc, lambda payload: payload["facts"].update(expense_ratio="9.99%"))
    report = _verify(corpus)
    assert report.passed, report.to_markdown()
    assert report.fact_changes["hdfc-mid-cap"] == [f"expense_ratio: 9.99% → {current}"]
    assert f"expense_ratio: 9.99% → {current}" in report.to_markdown()


def test_old_fetch_date_fails_the_gate(corpus):
    report = _verify(corpus, today=date(2099, 1, 1))
    assert _failed(report) == {"Freshness"}


def test_missing_baseline_skips_comparison(corpus):
    report = _verify(corpus, previous_dir=corpus["tmp"] / "does-not-exist")
    assert report.passed
    assert not report.baseline


def test_smoke_test_failure_is_reported(corpus):
    class WrongRetriever:
        def retrieve(self, question):
            class Result:
                primary = None
                status = "weak"
                citation_url = None

            return Result()

    report = _verify(corpus, smoke=True, retriever=WrongRetriever())
    assert "Retrieval smoke test" in _failed(report)


def test_run_ingestion_always_rechunks_and_can_clear_the_index(monkeypatch, tmp_path):
    calls: list[str] = []
    index_dir = tmp_path / "index"
    (index_dir / "old-segment").mkdir(parents=True)
    (index_dir / ".gitkeep").write_text("", encoding="utf-8")
    monkeypatch.setattr(run_all, "INDEX_DIR", index_dir)
    monkeypatch.setattr(run_all, "fetch_all", lambda: calls.append("fetch") or {"status": "success", "results": []})
    monkeypatch.setattr(run_all, "extract_all", lambda: calls.append("extract") or [])
    monkeypatch.setattr(run_all, "chunk_all", lambda: calls.append("chunk") or [{}] * 65)
    monkeypatch.setattr(
        run_all,
        "build_index",
        lambda: calls.append("index") or {"status": "success", "chunk_count": 65, "fetched_at": "2026-12-27"},
    )

    result = run_all.run_ingestion(fetch=True, clean_index=True)

    assert calls == ["fetch", "extract", "chunk", "index"]
    assert result["chunk_count"] == 65
    assert not (index_dir / "old-segment").exists()
    assert (index_dir / ".gitkeep").exists()


def test_run_all_cli_fails_on_partial_fetch(monkeypatch):
    partial = {
        "status": "partial",
        "results": [{"doc_id": "hdfc-mid-cap", "ok": False, "http_status": 503, "error": "busy"}],
    }
    monkeypatch.setattr(
        run_all,
        "run_ingestion",
        lambda **_: {
            "fetch_status": partial,
            "chunk_count": 65,
            "manifest": {"status": "partial", "chunk_count": 65, "fetched_at": "2026-12-27"},
        },
    )
    assert run_all.main([]) == 1


def test_manifest_urls_match_allow_list(corpus):
    manifest = json.loads(corpus["paths"]["manifest_file"].read_text(encoding="utf-8"))
    assert manifest["urls"] == list(FROZEN_URLS)
