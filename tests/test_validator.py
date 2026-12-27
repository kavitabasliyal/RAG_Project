"""Phase 4 checks for the answer-contract validator."""

import pytest

from src.query.responses import factual_response
from src.query.validate import (
    limit_sentences,
    says_unavailable,
    split_sentences,
    validate_answer_text,
    validate_response,
)

MID_CAP_URL = "https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth"
LARGE_CAP_URL = "https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth"
EXPENSE_CHUNK = "Scheme: HDFC Mid Cap Fund Direct Growth\nExpense ratio: 0.73%"
TAX_CHUNK = (
    "Scheme: HDFC Mid Cap Fund Direct Growth\nStamp duty: 0.005% (from July 1st, 2020)\n"
    "Tax implication: If you redeem within one year, returns are taxed at 20%. If you redeem "
    "after one year, returns exceeding Rs 1.25 lakh in a financial year are taxed at 12.5%."
)


def _validate(answer, evidence=EXPENSE_CHUNK, url=MID_CAP_URL, date="2026-12-27"):
    response = factual_response(answer, url, date)
    return validate_response(
        response,
        [evidence],
        doc_id="hdfc-mid-cap",
        expected_url=MID_CAP_URL,
        expected_date="2026-12-27",
    )


def test_sentence_split_keeps_decimals_together():
    text = "The expense ratio is 0.73%. The exit load is 1%. Tax is 12.5%. Extra sentence."
    assert len(split_sentences(text)) == 4
    assert limit_sentences(text) == "The expense ratio is 0.73%. The exit load is 1%. Tax is 12.5%."


def test_grounded_answer_passes():
    result = _validate("The expense ratio of HDFC Mid Cap Fund Direct Growth is 0.73%.")
    assert result.ok, result.failures


def test_four_sentences_fail():
    answer = "The expense ratio is 0.73%. It is 0.73%. Again 0.73%. And 0.73%."
    assert "more than 3 sentences" in _validate(answer).describe()


@pytest.mark.parametrize(
    "answer",
    [
        "The expense ratio is 0.73%. Source: https://example.com/fund",
        "The expense ratio is 0.73%, see groww.in for details.",
        "The expense ratio is 0.73% ([source](https://groww.in/x)).",
    ],
)
def test_url_in_answer_text_fails(answer):
    assert "URL" in _validate(answer).describe()


def test_ungrounded_number_fails():
    result = _validate("The expense ratio of HDFC Mid Cap Fund Direct Growth is 0.75%.")
    assert "0.75" in result.describe()


def test_other_scheme_name_fails():
    result = _validate("The expense ratio of HDFC Large Cap Fund Direct Growth is 0.73%.")
    assert "scheme" in result.describe()


@pytest.mark.parametrize(
    "answer",
    [
        "The expense ratio is 0.73%, so you should invest.",
        "At 0.73%, this is the best fund to buy.",
        "I recommend this fund because the expense ratio is 0.73%.",
    ],
)
def test_advisory_language_fails(answer):
    assert "advisory" in _validate(answer).describe()


@pytest.mark.parametrize(
    "answer",
    [
        "The fund returned 0.73% more than its benchmark.",
        "The fund has a CAGR of 0.73%.",
        "It outperformed with an expense ratio of 0.73%.",
    ],
)
def test_calculated_or_compared_returns_fail(answer):
    assert "returns" in _validate(answer).describe()


def test_grounded_tax_text_mentioning_returns_passes():
    answer = (
        "For HDFC Mid Cap Fund Direct Growth, if you redeem within one year, returns are taxed "
        "at 20%. If you redeem after one year, returns exceeding Rs 1.25 lakh are taxed at 12.5%."
    )
    result = _validate(answer, evidence=TAX_CHUNK)
    assert result.ok, result.failures


def test_citation_outside_allow_list_fails():
    result = _validate("The expense ratio is 0.73%.", url="https://example.com/fund")
    assert "allow-listed" in result.describe()


def test_citation_for_another_scheme_fails():
    result = _validate("The expense ratio is 0.73%.", url=LARGE_CAP_URL)
    assert "scheme of the supporting chunk" in result.describe()


def test_footer_date_must_match_fetched_at():
    assert "Footer date must match" in _validate("The expense ratio is 0.73%.", date="2026-01-01").describe()
    assert "Footer date is missing" in _validate("The expense ratio is 0.73%.", date="").describe()


def test_rendered_answer_has_one_url_and_footer():
    response = factual_response("The expense ratio is 0.73%.", MID_CAP_URL, "2026-12-27")
    rendered = response.render_text()
    assert rendered.count("https://") == 1
    assert "Last updated from sources: 2026-12-27" in rendered
    assert "Facts-only. No investment advice." in rendered


def test_empty_answer_fails():
    assert validate_answer_text("   ", [EXPENSE_CHUNK], "hdfc-mid-cap") == ["Answer is empty."]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("The fund manager is not stated in the provided context.", True),
        ("The context does not contain this information.", True),
        ("The exit load is 1% if redeemed within 1 year.", False),
    ],
)
def test_says_unavailable(text, expected):
    assert says_unavailable(text) is expected
