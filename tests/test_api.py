"""Phase 5 checks for the query API."""

import re

import pytest
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.ingest.build_index import index_exists
from src.query.retrieve import HybridRetriever
from src.sources import FROZEN_URLS
from tests.corpus import figure

pytestmark = pytest.mark.skipif(not index_exists(), reason="Phase 1 Chroma index is missing")

LARGE_CAP_URL = "https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth"
RESPONSE_KEYS = {"route", "answer", "citation_url", "last_updated", "disclaimer"}


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("USE_GROQ", "false")
    return create_app()


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def local_client(app):
    return TestClient(app, client=("127.0.0.1", 50000))


def test_ask_returns_a_factual_answer(client):
    response = client.post(
        "/api/ask",
        json={"question": "What is the exit load of HDFC Large Cap Fund Direct Growth?"},
    )
    assert response.status_code == 200
    body = response.json()
    assert set(body) == RESPONSE_KEYS
    assert body["route"] == "factual"
    assert figure("hdfc-large-cap", "exit_load") in body["answer"]
    assert body["citation_url"] == LARGE_CAP_URL
    assert body["citation_url"] in FROZEN_URLS
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", body["last_updated"])
    assert body["disclaimer"] == "Facts-only. No investment advice."
    assert "https://" not in body["answer"]


def test_ask_refuses_advice(client):
    body = client.post("/api/ask", json={"question": "Should I invest in this fund?"}).json()
    assert body["route"] == "refusal"
    assert body["citation_url"] is None
    assert "cannot provide investment advice" in body["answer"]


def test_ask_performance_returns_only_scheme_url(client):
    body = client.post(
        "/api/ask",
        json={"question": "What returns did HDFC Large Cap Fund give last year?"},
    ).json()
    assert body["route"] == "performance"
    assert body["citation_url"] == LARGE_CAP_URL
    assert not re.search(r"\d", body["answer"])


def test_ask_pii_is_refused_and_not_echoed(client):
    response = client.post(
        "/api/ask",
        json={"question": "My PAN is ABCDE1234F, what is the exit load?"},
    )
    assert response.status_code == 200
    assert response.json()["route"] == "pii"
    assert "ABCDE1234F" not in response.text


@pytest.mark.parametrize("question", ["", "    "])
def test_empty_question_is_rejected(client, question):
    response = client.post("/api/ask", json={"question": question})
    assert response.status_code == 400
    assert "empty" in response.json()["detail"].lower()


@pytest.mark.parametrize(
    "payload",
    [{}, {"question": 123}, {"question": None}, {"text": "What is the exit load?"}],
)
def test_malformed_requests_get_a_clear_4xx(client, payload):
    response = client.post("/api/ask", json=payload)
    assert response.status_code == 422
    assert "question" in response.json()["detail"]


def test_validation_errors_do_not_echo_input(client):
    response = client.post("/api/ask", json={"question": "PAN ABCDE1234F " + "x" * 2100})
    assert response.status_code == 422
    assert "ABCDE1234F" not in response.text


def test_extra_fields_are_ignored(client):
    response = client.post(
        "/api/ask",
        json={"question": "What is the riskometer of HDFC Multi Cap?", "email": "user@example.com"},
    )
    assert response.status_code == 200
    assert response.json()["route"] == "factual"


def test_ask_request_schema_has_only_question(client):
    schema = client.get("/openapi.json").json()
    ask_request = schema["components"]["schemas"]["AskRequest"]
    assert set(ask_request["properties"]) == {"question"}
    assert "/api/ingest" not in schema["paths"]


def test_missing_corpus_returns_503(client, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.api.app.HybridRetriever",
        lambda: HybridRetriever(manifest_file=tmp_path / "missing.json"),
    )
    response = client.post(
        "/api/ask",
        json={"question": "What is the exit load of HDFC Large Cap Fund Direct Growth?"},
    )
    assert response.status_code == 503
    assert "corpus" in response.json()["detail"].lower()


def test_unexpected_error_is_safe(client, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("internal detail ABCDE1234F")

    monkeypatch.setattr("src.api.app.answer_question", boom)
    response = client.post("/api/ask", json={"question": "What is the exit load of HDFC Large Cap?"})
    assert response.status_code == 500
    assert "ABCDE1234F" not in response.text
    assert "No answer was generated" in response.json()["detail"]


def test_ask_waits_out_a_rebuild(app, client):
    with app.state.corpus_lock.write():
        response = client.post("/api/ask", json={"question": "What is the exit load of HDFC Large Cap?"})
    assert response.status_code == 503
    assert "rebuilt" in response.json()["detail"]


def test_health_reports_corpus_and_five_urls(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["index_exists"] is True
    assert body["amc"] == "HDFC Mutual Fund"
    assert body["chunk_count"] == 65
    assert body["embedding_model"] == "BAAI/bge-small-en-v1.5"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", body["last_updated"])
    assert [source["url"] for source in body["sources"]] == list(FROZEN_URLS)
    assert all(source["fetched_at"] for source in body["sources"])
    assert isinstance(body["groq_configured"], bool)
    assert "gsk_" not in response.text


def test_health_fails_when_manifest_is_missing(client, monkeypatch):
    def missing():
        raise FileNotFoundError("Corpus manifest not found")

    monkeypatch.setattr("src.api.app.confirm_manifest", missing)
    response = client.get("/api/health")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unavailable"
    assert len(body["sources"]) == 5


@pytest.fixture
def fake_ingest(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr("src.ingest.run_all.fetch_all", lambda: calls.append("fetch") or {"status": "success"})
    monkeypatch.setattr("src.ingest.run_all.extract_all", lambda: calls.append("extract") or [])
    monkeypatch.setattr("src.ingest.run_all.chunk_all", lambda: calls.append("chunk") or [])
    monkeypatch.setattr(
        "src.ingest.run_all.build_index",
        lambda: calls.append("index")
        or {
            "status": "success",
            "chunk_count": 65,
            "fetched_at": "2026-12-27",
            "embedding_model": "BAAI/bge-small-en-v1.5",
        },
    )
    return calls


def test_ingest_is_refused_from_other_hosts(client, fake_ingest):
    response = client.post("/api/ingest")
    assert response.status_code == 403
    assert fake_ingest == []


def test_ingest_rebuilds_from_snapshots_by_default(local_client, fake_ingest):
    response = local_client.post("/api/ingest")
    assert response.status_code == 200
    assert fake_ingest == ["chunk", "index"]
    assert response.json()["chunk_count"] == 65
    assert response.json()["fetched"] is False


def test_ingest_can_refetch_the_allow_list(local_client, fake_ingest):
    response = local_client.post("/api/ingest", json={"fetch": True})
    assert response.status_code == 200
    assert fake_ingest == ["fetch", "extract", "chunk", "index"]
    assert response.json()["fetch_status"] == "success"


def test_second_ingest_during_rebuild_is_rejected(app, local_client, fake_ingest):
    with app.state.corpus_lock.write():
        response = local_client.post("/api/ingest")
    assert response.status_code == 409
    assert fake_ingest == []
