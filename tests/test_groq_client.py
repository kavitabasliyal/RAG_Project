"""Phase 2 checks for the Groq client, quota, and extractive fallback."""

import json

import httpx

from src.query.groq_client import (
    DEFAULT_GROQ_MODEL,
    GroqSettings,
    complete_from_chunks,
    load_groq_settings,
)
from src.query.phase2 import run_phase2
from src.query.retrieve import retrieve


def test_default_groq_model(monkeypatch):
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    settings = load_groq_settings()
    assert settings.model == DEFAULT_GROQ_MODEL
    assert settings.model == "openai/gpt-oss-120b"
    assert settings.base_url == "https://api.groq.com/openai/v1"


def test_missing_key_uses_extractive_fallback(tmp_path):
    settings = GroqSettings(api_key="", base_url="https://api.groq.com/openai/v1", model=DEFAULT_GROQ_MODEL)
    result = complete_from_chunks(
        "What is the exit load of HDFC Large Cap Fund Direct Growth?",
        ["Scheme: HDFC Large Cap Fund Direct Growth\nExit load: Exit load of 1% if redeemed within 1 year"],
        settings=settings,
        usage_path=tmp_path / "usage.json",
    )
    assert result.used_groq is False
    assert "Exit load of 1%" in result.text
    assert "GROQ_API_KEY" in (result.fallback_reason or "")


def test_groq_call_sends_chunk_text_without_urls(tmp_path):
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["payload"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "The exit load is 1% if redeemed within 1 year."}}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 16},
            },
        )

    settings = GroqSettings(
        api_key="test-key",
        base_url="https://api.groq.com/openai/v1",
        model=DEFAULT_GROQ_MODEL,
    )
    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        result = complete_from_chunks(
            "What is the exit load of HDFC Large Cap Fund Direct Growth?",
            ["Scheme: HDFC Large Cap Fund Direct Growth\nExit load: Exit load of 1% if redeemed within 1 year"],
            settings=settings,
            client=client,
            usage_path=tmp_path / "usage.json",
        )

    assert result.used_groq is True
    assert captured["payload"]["model"] == "openai/gpt-oss-120b"
    user_content = captured["payload"]["messages"][1]["content"]
    assert "Exit load of 1%" in user_content
    assert "https://" not in user_content
    assert captured["url"].endswith("/chat/completions")


def test_http_429_falls_back_without_retry(tmp_path):
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(429, json={"error": "rate limited"})

    settings = GroqSettings(
        api_key="test-key",
        base_url="https://api.groq.com/openai/v1",
        model=DEFAULT_GROQ_MODEL,
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = complete_from_chunks(
            "What is the exit load?",
            ["Exit load: 1%"],
            settings=settings,
            client=client,
            usage_path=tmp_path / "usage.json",
        )
    assert calls["count"] == 1
    assert result.used_groq is False
    assert result.text == "Exit load: 1%"


def test_phase2_skips_groq_when_retrieval_fails_closed(monkeypatch):
    called = {"count": 0}

    def boom(*args, **kwargs):
        called["count"] += 1
        raise AssertionError("Groq should not be called")

    monkeypatch.setattr("src.query.phase2.complete_from_chunks", boom)
    result = run_phase2("What is the exit load of SBI Large Cap Fund?", use_groq=True)
    assert result.retrieval.status == "unsupported"
    assert result.generation is None
    assert called["count"] == 0


def test_phase2_calls_groq_only_after_successful_retrieval(monkeypatch):
    retrieval = retrieve("What is the exit load of HDFC Large Cap Fund Direct Growth?")
    assert retrieval.can_generate is True

    def fake_complete(question, chunk_texts, **kwargs):
        from src.query.groq_client import GroqResult

        assert chunk_texts
        assert all("https://" not in text for text in chunk_texts)
        return GroqResult(text="The exit load is 1% if redeemed within 1 year.", model=DEFAULT_GROQ_MODEL, used_groq=True)

    monkeypatch.setattr("src.query.phase2.complete_from_chunks", fake_complete)
    result = run_phase2("What is the exit load of HDFC Large Cap Fund Direct Growth?", use_groq=True)
    assert result.generation is not None
    assert result.generation.used_groq is True
    assert result.retrieval.citation_url
