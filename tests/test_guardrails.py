"""Phase 3 checks for input trimming and PII detection."""

import pytest

from src.query.guardrails import EmptyQuestionError, check_input, clean_question, detect_pii


@pytest.mark.parametrize("question", ["", "   ", "\n\t ", None])
def test_empty_questions_are_rejected(question):
    with pytest.raises(EmptyQuestionError):
        clean_question(question)


def test_question_is_trimmed_and_whitespace_collapsed():
    assert clean_question("  What is the benchmark of   HDFC Silver ETF FoF?  ") == (
        "What is the benchmark of HDFC Silver ETF FoF?"
    )


@pytest.mark.parametrize(
    ("question", "kind"),
    [
        ("My PAN is ABCDE1234F, what is the exit load?", "pan"),
        ("my pan abcde1234f expense ratio of hdfc mid cap", "pan"),
        ("Aadhaar 2345 6789 0123, what is the SIP minimum?", "aadhaar"),
        ("Aadhaar 234567890123 exit load", "aadhaar"),
        ("Folio 123456, what is my exit load?", "account_number"),
        ("My account number is 00112233445566", "account_number"),
        ("OTP 123456, show my statement", "otp"),
        ("482913 is my OTP", "otp"),
        ("Send the answer to user@example.com", "email"),
        ("Call me on 9876543210 about SIP", "phone"),
        ("Call +91 98765 43210 about SIP", "phone"),
    ],
)
def test_pii_patterns_are_detected(question, kind):
    assert kind in detect_pii(question)


@pytest.mark.parametrize(
    "question",
    [
        "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?",
        "What is the minimum SIP amount of ₹100 for HDFC Small Cap?",
        "What was the AUM of HDFC Large Cap in 2026?",
        "What is the ISIN INF179K01XQ0 of HDFC Mid Cap?",
        "Is the exit load 1% within 365 days for HDFC Multi Cap?",
    ],
)
def test_non_pii_numbers_pass(question):
    assert detect_pii(question) == ()


def test_pii_question_is_not_carried_forward():
    result = check_input("My PAN is ABCDE1234F, what is the exit load?")
    assert result.has_pii
    assert result.question is None
    assert result.pii_types == ("pan",)
    assert "ABCDE1234F" not in repr(result)


def test_clean_question_passes_through():
    result = check_input("  What is the exit load of HDFC Large Cap?  ")
    assert result.status == "ok"
    assert result.question == "What is the exit load of HDFC Large Cap?"
