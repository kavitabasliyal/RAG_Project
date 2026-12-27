"""Phase 6 checks for the single-page FAQ UI."""

import re

import pytest
from fastapi.testclient import TestClient

from src.api.app import UI_DIR, create_app
from src.sources import FROZEN_URLS

ASSET_HOSTS = ("https://cdn.tailwindcss.com", "https://fonts.googleapis.com")
EXAMPLE_QUESTIONS = (
    "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?",
    "What is the exit load of HDFC Large Cap Fund Direct Growth?",
    "What is the minimum SIP amount for HDFC Small Cap Fund Direct Growth?",
)
ROUTE_LABELS = {
    "factual": "Factual answer",
    "refusal": "Advice not provided",
    "performance": "Performance info",
    "unavailable": "Fact not available",
    "pii": "Personal data warning",
}


@pytest.fixture
def client():
    return TestClient(create_app())


@pytest.fixture
def page(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    return response.text


@pytest.fixture
def script(client):
    response = client.get("/app.js")
    assert response.status_code == 200
    return response.text


def test_page_shows_welcome_disclaimer_and_examples(page):
    assert "Ask factual questions about HDFC mutual funds" in page
    assert page.count("Facts-only. No investment advice.") >= 2
    for question in EXAMPLE_QUESTIONS:
        assert f'data-example-question="{question}"' in page
    assert page.count('class="example-card') == 3


def test_page_has_one_question_input_and_no_pii_fields(page):
    assert len(re.findall(r"<input\b", page)) == 1
    assert 'id="question-input" type="text"' in page
    assert not re.search(r'type="(?:email|tel|password)"', page)
    assert not re.search(r"\b(?:login|sign in|sign up|invest now|start sip|watchlist|portfolio)\b", page, re.I)


def test_answer_card_shows_one_source_link_and_footer(page, script):
    assert page.count('id="answer-source-link"') == 1
    assert 'rel="noopener noreferrer"' in page
    assert "'Last updated from sources: '" in script


def test_every_route_has_a_badge(script):
    for route, label in ROUTE_LABELS.items():
        assert re.search(rf"{route}: \{{\s*label: '{label}'", script), route


def test_answer_text_is_never_injected_as_html(script):
    assert "innerHTML" not in script
    assert "insertAdjacentHTML" not in script


def test_ui_contains_no_url_outside_the_allow_list():
    allowed = set(FROZEN_URLS)
    for path in UI_DIR.iterdir():
        for url in re.findall(r"https?://[^\s'\"<>)]+", path.read_text(encoding="utf-8")):
            assert url in allowed or url.startswith(ASSET_HOSTS), f"{path.name}: {url}"


def test_api_routes_still_take_priority_over_the_page(client):
    response = client.post("/api/ask", json={"question": ""})
    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/json")
