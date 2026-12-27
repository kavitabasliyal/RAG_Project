"""Phase 1 checks for allow-listed fetch, HTML parsing, and processed documents."""

from pathlib import Path

import httpx
import pytest

from src.ingest.documents import build_document, extract_all, write_processed_document
from src.ingest.extract import extract_document_content, extract_document_payload, extract_scheme_facts
from src.ingest.fetch import fetch_all, fetch_url, snapshot_html_path, snapshot_meta_path
from src.sources import FROZEN_URLS, SourceNotAllowedError, get_source_by_doc_id, load_sources

FIXTURE_HTML = (Path(__file__).parent / "fixtures" / "sample_scheme.html").read_text(encoding="utf-8")


def test_fetch_rejects_non_allow_listed_url():
    with pytest.raises(SourceNotAllowedError):
        fetch_url("https://groww.in/mutual-funds/hdfc-flexi-cap-fund-direct-growth")


def test_fetch_saves_snapshot_and_metadata(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) in FROZEN_URLS
        return httpx.Response(200, text=FIXTURE_HTML, request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    result = fetch_url(FROZEN_URLS[0], client=client, raw_dir=tmp_path)
    client.close()

    assert result.ok
    assert result.http_status == 200
    assert result.fetched_at
    html_path = snapshot_html_path("hdfc-mid-cap", tmp_path)
    meta_path = snapshot_meta_path("hdfc-mid-cap", tmp_path)
    assert html_path.is_file()
    assert meta_path.is_file()
    assert "HDFC Mid Cap Fund Direct Growth" in html_path.read_text(encoding="utf-8")


def test_failed_fetch_keeps_previous_snapshot(tmp_path):
    html_path = snapshot_html_path("hdfc-mid-cap", tmp_path)
    meta_path = snapshot_meta_path("hdfc-mid-cap", tmp_path)
    html_path.write_text("previous snapshot", encoding="utf-8")
    meta_path.write_text(
        '{"doc_id":"hdfc-mid-cap","fetched_at":"2026-12-01T00:00:00+00:00","http_status":200,"ok":true}',
        encoding="utf-8",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    status = fetch_all(client=client, raw_dir=tmp_path, backoff_seconds=0, page_delay_seconds=0)
    client.close()

    assert status["status"] == "partial"
    assert html_path.read_text(encoding="utf-8") == "previous snapshot"
    mid_cap = next(item for item in status["results"] if item["doc_id"] == "hdfc-mid-cap")
    assert mid_cap["ok"] is False
    assert mid_cap["kept_previous"] is True


def test_fetch_retries_transient_errors_then_succeeds(tmp_path):
    attempts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        if len(attempts) < 3:
            return httpx.Response(503, text="busy", request=request)
        return httpx.Response(200, text=FIXTURE_HTML, request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    result = fetch_url(FROZEN_URLS[0], client=client, raw_dir=tmp_path, backoff_seconds=0)
    client.close()

    assert result.ok
    assert len(attempts) == 3


def test_fetch_does_not_retry_client_errors(tmp_path):
    attempts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        return httpx.Response(404, text="missing", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    result = fetch_url(FROZEN_URLS[0], client=client, raw_dir=tmp_path, backoff_seconds=0)
    client.close()

    assert not result.ok
    assert result.http_status == 404
    assert len(attempts) == 1


def test_parser_keeps_scheme_facts_and_drops_chrome():
    source = get_source_by_doc_id("hdfc-mid-cap")
    facts = extract_scheme_facts(FIXTURE_HTML, source)
    content = extract_document_content(FIXTURE_HTML, source)

    assert facts["expense_ratio"] == "0.73%"
    assert "1% if redeemed within 1 year" in facts["exit_load"]
    assert facts["minimum_sip"] == "₹100"
    assert facts["riskometer"] == "Very High"
    assert "NIFTY Midcap 150" in facts["benchmark"]
    assert facts["lock_in"] == "not stated on this page"

    assert "Expense ratio: 0.73%" in content
    assert "Minimum SIP: ₹100" in content
    assert "Invest in Stocks" not in content
    assert "SIP calculator" not in content
    assert "Login" not in content
    assert "Invesco India Mid Cap Fund Direct Growth" not in content
    assert "https://www.hdfcfund.com" not in content
    assert "10,01,290" not in content
    assert "<html" not in content.lower()
    assert "return1y" not in content


def test_processed_document_stores_structured_rag_fields(tmp_path):
    source = get_source_by_doc_id("hdfc-mid-cap")
    payload = extract_document_payload(FIXTURE_HTML, source)
    document = build_document(source, FIXTURE_HTML, "2026-12-27T10:00:00+00:00")
    path = write_processed_document(document, tmp_path)

    assert path.is_file()
    assert document["doc_id"] == "hdfc-mid-cap"
    assert document["scheme_name"] == "HDFC Mid Cap Fund Direct Growth"
    assert document["source_url"] == source.url
    assert document["fetched_at"] == "2026-12-27"
    assert document["source_url"] in load_sources().urls
    assert "Expense ratio" in document["content"]
    assert document["facts"]["expense_ratio"] == "0.73%"
    assert document["facts"]["minimum_sip"] == "₹100"
    assert document["coverage"]["expense_ratio"] == "present"
    assert document["coverage"]["lock_in"] == "absent"
    assert document["coverage"]["statement_process"] == "absent"
    assert {section["section"] for section in document["sections"]} >= {
        "expense_ratio",
        "exit_load",
        "minimum_investment",
        "riskometer",
        "benchmark",
    }
    assert payload["content"] == document["content"]
    stored = path.read_text(encoding="utf-8")
    assert "<html" not in stored.lower()
    assert "Invest in Stocks" not in stored


def test_extract_all_reads_snapshots_without_network(tmp_path):
    catalog = load_sources()
    raw_dir = tmp_path / "raw"
    processed_dir = tmp_path / "processed"
    raw_dir.mkdir()
    for source in catalog.sources:
        snapshot_html_path(source.doc_id, raw_dir).write_text(FIXTURE_HTML, encoding="utf-8")
        snapshot_meta_path(source.doc_id, raw_dir).write_text(
            (
                '{"doc_id":"%s","source_url":"%s","fetched_at":"2026-12-27T10:00:00+00:00",'
                '"http_status":200,"ok":true}'
            )
            % (source.doc_id, source.url),
            encoding="utf-8",
        )

    documents = extract_all(catalog=catalog, raw_dir=raw_dir, processed_dir=processed_dir)
    assert len(documents) == 5
    assert {doc["source_url"] for doc in documents} == set(catalog.urls)
    corpus = processed_dir / "corpus.json"
    assert corpus.is_file()
    catalog_payload = corpus.read_text(encoding="utf-8")
    assert "Do not chunk raw HTML" in catalog_payload
    for document in documents:
        assert document["facts"]["scheme_name"]
        assert document["sections"]
        assert document["coverage"]["benchmark"] == "present"
