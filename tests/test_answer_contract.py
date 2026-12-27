"""Phase 4 checks for the full query pipeline and the factual answer contract."""

import json
import re

import httpx
import pytest

from src.ingest.build_index import index_exists
from src.query.groq_client import DEFAULT_GROQ_MODEL, GroqSettings
from src.query.guardrails import EmptyQuestionError
from src.query.pipeline import CorpusUnavailableError, answer_question
from src.query.responses import MISSING_FACT_REPLY, SCHEME_UNCLEAR_REPLY
from src.query.retrieve import HybridRetriever
from src.query.validate import split_sentences
from src.sources import FROZEN_URLS
from tests.corpus import fact, figure

pytestmark = pytest.mark.skipif(not index_exists(), reason="Phase 1 Chroma index is missing")

URLS = {
    "hdfc-mid-cap": "https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth",
    "hdfc-small-cap": "https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth",
    "hdfc-large-cap": "https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth",
    "hdfc-silver-etf-fof": "https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth",
    "hdfc-multi-cap": "https://groww.in/mutual-funds/hdfc-multi-cap-fund-direct-growth",
}
SETTINGS = GroqSettings(api_key="test-key", base_url="https://api.groq.com/openai/v1", model=DEFAULT_GROQ_MODEL)


class FakeGroq:
    """Replays scripted completions and records every request."""

    def __init__(self, *replies, status: int = 200):
        self.replies = list(replies)
        self.status = status
        self.requests: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(json.loads(request.content.decode("utf-8")))
        if self.status != 200:
            return httpx.Response(self.status, json={"error": "scripted"})
        text = self.replies.pop(0) if self.replies else ""
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": text}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            },
        )

    def ask(self, question, tmp_path, **kwargs):
        with httpx.Client(transport=httpx.MockTransport(self.handler)) as client:
            return answer_question(
                question,
                settings=SETTINGS,
                client=client,
                usage_path=tmp_path / "usage.json",
                **kwargs,
            )


def _assert_contract(result, doc_id):
    response = result.response
    assert response.route == "factual"
    assert 1 <= len(split_sentences(response.answer)) <= 3
    assert response.citation_url == URLS[doc_id]
    assert response.citation_url in FROZEN_URLS
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", response.last_updated)
    assert response.last_updated == result.retrieval.primary.fetched_at
    rendered = response.render_text()
    assert re.findall(r"https?://\S+", rendered) == [URLS[doc_id]]
    assert f"Last updated from sources: {response.last_updated}" in rendered
    assert response.disclaimer == "Facts-only. No investment advice."
    assert "https://" not in response.answer


def _expected(doc_id, key):
    # Extractive answers reword the exit-load sentence, so match its figure instead.
    return figure(doc_id, key) if key == "exit_load" else fact(doc_id, key)


@pytest.mark.parametrize(
    ("question", "doc_id", "key"),
    [
        ("What is the expense ratio of HDFC Mid Cap Fund Direct Growth?", "hdfc-mid-cap", "expense_ratio"),
        ("What is the exit load of HDFC Large Cap Fund Direct Growth?", "hdfc-large-cap", "exit_load"),
        ("What is the minimum SIP amount for HDFC Small Cap Fund Direct Growth?", "hdfc-small-cap", "minimum_sip"),
        ("What is the riskometer of HDFC Multi Cap Fund Direct Growth?", "hdfc-multi-cap", "riskometer"),
        ("What is the benchmark of HDFC Silver ETF FoF Direct Growth?", "hdfc-silver-etf-fof", "benchmark"),
        ("What is the ISIN of HDFC Mid Cap Fund Direct Growth?", "hdfc-mid-cap", "isin"),
        ("What is the tax implication of HDFC Mid Cap?", "hdfc-mid-cap", "tax_implication"),
    ],
)
def test_extractive_answers_meet_the_contract(question, doc_id, key):
    result = answer_question(question, use_groq=False)
    assert result.answer_source == "extractive"
    _assert_contract(result, doc_id)
    assert _expected(doc_id, key) in result.response.answer
    assert "Scheme:" not in result.response.answer
    assert "note" not in result.response.answer.lower()


@pytest.mark.parametrize(
    ("question", "doc_id", "keys"),
    [
        ("What is the minimum investment for HDFC Mid Cap Fund?", "hdfc-mid-cap", ["minimum_sip"]),
        ("What is the minimum amount to invest in HDFC Small Cap Fund?", "hdfc-small-cap", ["minimum_sip"]),
        ("When was HDFC Multi Cap Fund launched?", "hdfc-multi-cap", ["launch_date"]),
        ("What does HDFC Large Cap Fund invest in?", "hdfc-large-cap", ["investment_objective"]),
        (
            "What is the exit load and expense ratio of HDFC Mid Cap Fund?",
            "hdfc-mid-cap",
            ["expense_ratio", "exit_load"],
        ),
        (
            "What is the riskometer and benchmark of HDFC Small Cap Fund?",
            "hdfc-small-cap",
            ["riskometer", "benchmark"],
        ),
    ],
)
def test_extractive_answers_cover_every_asked_fact(question, doc_id, keys):
    result = answer_question(question, use_groq=False)
    assert result.answer_source == "extractive"
    _assert_contract(result, doc_id)
    for key in keys:
        assert _expected(doc_id, key) in result.response.answer


def test_absent_fact_does_not_hide_a_present_one():
    result = answer_question("What is the lock-in period and exit load of HDFC Large Cap Fund?", use_groq=False)
    _assert_contract(result, "hdfc-large-cap")
    assert figure("hdfc-large-cap", "exit_load") in result.response.answer
    assert "redeemed within" in result.response.answer
    assert "not stated" in result.response.answer


def test_groq_sees_every_asked_fact_chunk(tmp_path):
    expense = fact("hdfc-mid-cap", "expense_ratio")
    exit_load = figure("hdfc-mid-cap", "exit_load")
    groq = FakeGroq(
        f"For HDFC Mid Cap Fund Direct Growth, the expense ratio is {expense} and the exit load is "
        f"{exit_load} on early redemption."
    )
    result = groq.ask("What is the exit load and expense ratio of HDFC Mid Cap Fund?", tmp_path)
    assert result.answer_source == "groq"
    _assert_contract(result, "hdfc-mid-cap")
    user_content = groq.requests[0]["messages"][1]["content"]
    assert f"Expense ratio: {expense}" in user_content
    assert "Exit load:" in user_content


def test_valid_groq_answer_is_used_once(tmp_path):
    expense = fact("hdfc-mid-cap", "expense_ratio")
    groq = FakeGroq(f"The expense ratio of HDFC Mid Cap Fund Direct Growth is **{expense}**.")
    result = groq.ask("What is the expense ratio of HDFC Mid Cap Fund Direct Growth?", tmp_path)
    assert result.answer_source == "groq"
    assert result.groq_requests == 1
    assert result.response.answer == f"The expense ratio of HDFC Mid Cap Fund Direct Growth is {expense}."
    _assert_contract(result, "hdfc-mid-cap")
    user_content = groq.requests[0]["messages"][1]["content"]
    assert expense in user_content
    assert "https://" not in user_content
    assert groq.requests[0]["model"] == "openai/gpt-oss-120b"


def test_invalid_draft_is_retried_once_with_feedback(tmp_path):
    groq = FakeGroq(
        "The expense ratio is 0.75%. You should invest now.",
        f"The expense ratio of HDFC Mid Cap Fund Direct Growth is {fact('hdfc-mid-cap', 'expense_ratio')}.",
    )
    result = groq.ask("What is the expense ratio of HDFC Mid Cap Fund Direct Growth?", tmp_path)
    assert result.answer_source == "groq"
    assert result.groq_requests == 2
    assert "rejected" in groq.requests[1]["messages"][1]["content"]
    _assert_contract(result, "hdfc-mid-cap")


def test_two_invalid_drafts_fall_back_to_extractive(tmp_path):
    groq = FakeGroq(
        "The expense ratio is 0.73%. Source: https://example.com/hdfc",
        "The expense ratio is 0.73%. See https://example.com/hdfc and buy it.",
    )
    result = groq.ask("What is the expense ratio of HDFC Mid Cap Fund Direct Growth?", tmp_path)
    assert result.groq_requests == 2
    assert result.answer_source == "extractive"
    assert "example.com" not in result.response.render_text()
    _assert_contract(result, "hdfc-mid-cap")


def test_generator_cannot_introduce_a_citation(tmp_path):
    groq = FakeGroq(
        "The exit load is 1% if redeemed within 1 year. Source: https://evil.example.com",
        "The exit load is 1% if redeemed within 1 year. Source: https://evil.example.com",
    )
    result = groq.ask("What is the exit load of HDFC Large Cap Fund Direct Growth?", tmp_path)
    assert result.response.citation_url == URLS["hdfc-large-cap"]
    assert "evil" not in result.response.render_text()


def test_http_429_uses_extractive_without_retry(tmp_path):
    groq = FakeGroq(status=429)
    result = groq.ask("What is the exit load of HDFC Large Cap Fund Direct Growth?", tmp_path)
    assert len(groq.requests) == 1
    assert result.groq_requests == 0
    assert result.answer_source == "extractive"
    _assert_contract(result, "hdfc-large-cap")


def test_missing_key_uses_extractive(tmp_path):
    settings = GroqSettings(api_key="", base_url=SETTINGS.base_url, model=DEFAULT_GROQ_MODEL)
    result = answer_question(
        "What is the exit load of HDFC Large Cap Fund Direct Growth?",
        settings=settings,
        usage_path=tmp_path / "usage.json",
    )
    assert result.answer_source == "extractive"
    _assert_contract(result, "hdfc-large-cap")


@pytest.mark.parametrize(
    "question",
    [
        "What is the lock-in period of HDFC Large Cap Fund?",
        "How do I download statements for HDFC Mid Cap Fund?",
        "How do I download capital gains reports for HDFC Small Cap?",
    ],
)
def test_missing_facts_return_unavailable_without_groq(question, tmp_path):
    groq = FakeGroq("The lock-in period is 3 years.")
    result = groq.ask(question, tmp_path)
    assert groq.requests == []
    assert result.response.route == "unavailable"
    assert result.response.answer == MISSING_FACT_REPLY
    assert result.response.citation_url is None
    assert result.response.last_updated


def test_unnamed_scheme_asks_for_a_scheme_without_groq(tmp_path):
    groq = FakeGroq("The minimum SIP is ₹100.")
    result = groq.ask("What is the minimum SIP amount?", tmp_path)
    assert groq.requests == []
    assert result.response.route == "unavailable"
    assert result.response.answer == SCHEME_UNCLEAR_REPLY
    assert result.response.citation_url is None


def test_model_unavailable_without_known_section_fails_closed(tmp_path):
    groq = FakeGroq("The fund manager is not stated in the provided context.")
    result = groq.ask("Who is the fund manager of HDFC Mid Cap?", tmp_path)
    assert result.response.route == "unavailable"
    assert result.response.answer == MISSING_FACT_REPLY
    assert result.response.citation_url is None


@pytest.mark.parametrize(
    ("question", "route"),
    [
        ("Should I invest in this fund?", "refusal"),
        ("Should I invest in HDFC Mid Cap? What is its expense ratio?", "refusal"),
        ("Which is better, HDFC Mid Cap or HDFC Large Cap?", "refusal"),
        ("My PAN is ABCDE1234F, what is the exit load?", "pii"),
        ("What is the exit load of SBI Large Cap Fund?", "unavailable"),
        ("What returns did HDFC Large Cap Fund give last year?", "performance"),
    ],
)
def test_non_factual_routes_skip_retrieval_and_groq(question, route, tmp_path, monkeypatch):
    def no_retrieval(*args, **kwargs):
        raise AssertionError("retrieval must not run for this route")

    monkeypatch.setattr("src.query.pipeline.retrieve", no_retrieval)
    groq = FakeGroq("The expense ratio is 0.73%.")
    result = groq.ask(question, tmp_path)
    assert groq.requests == []
    assert result.response.route == route
    assert "0.73" not in result.response.answer


def test_performance_reply_has_no_figures_and_one_scheme_url(tmp_path):
    result = answer_question("What is the 3 year CAGR of HDFC Mid Cap?", use_groq=False)
    response = result.response
    assert response.route == "performance"
    assert not re.search(r"\d", response.answer)
    assert re.findall(r"https?://\S+", response.render_text()) == [URLS["hdfc-mid-cap"]]


def test_empty_question_is_rejected():
    with pytest.raises(EmptyQuestionError):
        answer_question("   ", use_groq=False)


def test_missing_index_is_a_corpus_error(tmp_path):
    retriever = HybridRetriever(manifest_file=tmp_path / "missing-manifest.json")
    with pytest.raises(CorpusUnavailableError):
        answer_question(
            "What is the exit load of HDFC Large Cap Fund Direct Growth?",
            retriever=retriever,
            use_groq=False,
        )
