"""Phase 0 checks for the frozen corpus allow-list and source loader."""

from src.sources import (
    FROZEN_AMC,
    FROZEN_URLS,
    SourceNotAllowedError,
    is_allowed_url,
    load_sources,
    require_allowed_url,
)


def test_allow_list_contains_exactly_five_frozen_urls():
    catalog = load_sources()
    assert catalog.amc == FROZEN_AMC
    assert len(catalog.sources) == 5
    assert catalog.urls == FROZEN_URLS


def test_allow_listed_urls_are_accepted():
    for url in FROZEN_URLS:
        assert require_allowed_url(url) == url
        assert is_allowed_url(url)


def test_allow_listed_url_normalization():
    url = FROZEN_URLS[0]
    assert require_allowed_url(f"  {url}/  ") == url


def test_non_allow_listed_url_is_rejected():
    rejected = [
        "https://groww.in/mutual-funds/hdfc-flexi-cap-fund-direct-growth",
        "https://www.amfiindia.com/",
        "https://www.sebi.gov.in/",
        "https://example.com/fund",
        "not-a-url",
        "",
    ]
    for url in rejected:
        assert not is_allowed_url(url)
        try:
            require_allowed_url(url)
        except SourceNotAllowedError:
            continue
        raise AssertionError(f"Expected rejection for {url!r}")
