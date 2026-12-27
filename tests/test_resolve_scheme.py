"""Phase 2 checks for scheme resolution and fact-section detection."""

from src.query.detect_section import detect_section, detect_sections
from src.query.resolve_scheme import resolve_scheme


def test_resolves_supported_scheme_aliases():
    cases = {
        "What is the exit load of HDFC Large Cap Fund Direct Growth?": "hdfc-large-cap",
        "expense ratio of hdfc midcap": "hdfc-mid-cap",
        "minimum SIP for HDFC Small Cap": "hdfc-small-cap",
        "benchmark of HDFC Silver ETF FoF": "hdfc-silver-etf-fof",
        "riskometer of HDFC Multi Cap Fund Direct Growth": "hdfc-multi-cap",
    }
    for question, doc_id in cases.items():
        result = resolve_scheme(question)
        assert result.status == "matched"
        assert result.doc_id == doc_id


def test_two_schemes_are_comparison():
    result = resolve_scheme("What is the expense ratio of HDFC Mid Cap and HDFC Large Cap?")
    assert result.status == "comparison"
    assert set(result.matched_ids) == {"hdfc-mid-cap", "hdfc-large-cap"}


def test_unsupported_amc_is_rejected_before_alias_match():
    result = resolve_scheme("What is the exit load of SBI Large Cap Fund?")
    assert result.status == "unsupported"
    assert result.doc_id is None


def test_elss_is_unsupported():
    result = resolve_scheme("What is the ELSS lock-in period?")
    assert result.status == "unsupported"


def test_unnamed_scheme():
    result = resolve_scheme("What is the minimum SIP amount?")
    assert result.status == "unnamed"


def test_detect_section_prefers_specific_cues():
    assert detect_section("What is the exit load of HDFC Large Cap Fund Direct Growth?") == "exit_load"
    assert detect_section("What is the expense ratio of HDFC Mid Cap Fund Direct Growth?") == "expense_ratio"
    assert detect_section("What is the minimum SIP amount for HDFC Small Cap Fund Direct Growth?") == "minimum_investment"
    assert detect_section("What is the ISIN of HDFC Mid Cap Fund Direct Growth?") == "identity"
    assert detect_section("What is the lock-in period of HDFC Large Cap Fund?") == "lock_in"
    assert detect_section("How do I download statements for HDFC Mid Cap Fund?") == "process"
    assert detect_section("What is the NAV of HDFC Small Cap Fund Direct Growth?") == "snapshot"


def test_detect_sections_keeps_every_asked_fact():
    assert detect_sections("What is the exit load and expense ratio of HDFC Mid Cap?") == (
        "expense_ratio",
        "exit_load",
    )
    assert detect_sections("What is the riskometer and benchmark of HDFC Small Cap?") == (
        "riskometer",
        "benchmark",
    )
    # Cues nested inside a longer cue do not add a section of their own.
    assert detect_sections("What is the minimum SIP amount for HDFC Small Cap?") == ("minimum_investment",)
    assert detect_sections("What is the minimum amount to invest in HDFC Small Cap?") == ("minimum_investment",)
