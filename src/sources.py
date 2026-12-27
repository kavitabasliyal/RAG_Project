"""Load and enforce the frozen five-URL corpus allow-list."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse, urlunparse

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCES_PATH = PROJECT_ROOT / "config" / "sources.json"

FROZEN_AMC = "HDFC Mutual Fund"
FROZEN_URLS = (
    "https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth",
    "https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth",
    "https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth",
    "https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth",
    "https://groww.in/mutual-funds/hdfc-multi-cap-fund-direct-growth",
)


class SourceConfigError(ValueError):
    """Raised when config/sources.json is missing or does not match the frozen corpus."""


class SourceNotAllowedError(ValueError):
    """Raised when a URL is not on the frozen allow-list."""


@dataclass(frozen=True)
class Source:
    doc_id: str
    scheme_name: str
    url: str


@dataclass(frozen=True)
class SourceCatalog:
    amc: str
    sources: tuple[Source, ...]

    @property
    def urls(self) -> tuple[str, ...]:
        return tuple(source.url for source in self.sources)

    @property
    def doc_ids(self) -> tuple[str, ...]:
        return tuple(source.doc_id for source in self.sources)


def normalize_url(url: str) -> str:
    """Return a comparable form of a URL: stripped, lowercased host, no trailing slash."""
    if not isinstance(url, str):
        raise SourceNotAllowedError("URL must be a string.")

    candidate = url.strip()
    if not candidate:
        raise SourceNotAllowedError("URL is empty.")

    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise SourceNotAllowedError(f"URL is not an absolute http(s) URL: {url!r}")

    path = parsed.path.rstrip("/") or "/"
    normalized = urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            path,
            "",
            "",
            "",
        )
    )
    return normalized


def load_sources(path: Path | str | None = None) -> SourceCatalog:
    """Load config/sources.json and reject any corpus that is not the frozen five URLs."""
    sources_path = Path(path) if path is not None else DEFAULT_SOURCES_PATH
    if not sources_path.is_file():
        raise SourceConfigError(f"Allow-list file not found: {sources_path}")

    try:
        payload = json.loads(sources_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SourceConfigError(f"Allow-list file is not valid JSON: {sources_path}") from exc

    if not isinstance(payload, dict):
        raise SourceConfigError("Allow-list root must be a JSON object.")

    amc = payload.get("amc")
    raw_sources = payload.get("sources")
    if amc != FROZEN_AMC:
        raise SourceConfigError(f"AMC must be {FROZEN_AMC!r}, got {amc!r}.")
    if not isinstance(raw_sources, list):
        raise SourceConfigError("Allow-list 'sources' must be a list.")
    if len(raw_sources) != len(FROZEN_URLS):
        raise SourceConfigError(
            f"Allow-list must contain exactly {len(FROZEN_URLS)} sources, got {len(raw_sources)}."
        )

    sources: list[Source] = []
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()

    for index, item in enumerate(raw_sources):
        if not isinstance(item, dict):
            raise SourceConfigError(f"Source at index {index} must be an object.")
        doc_id = item.get("doc_id")
        scheme_name = item.get("scheme_name")
        url = item.get("url")
        if not isinstance(doc_id, str) or not doc_id.strip():
            raise SourceConfigError(f"Source at index {index} is missing doc_id.")
        if not isinstance(scheme_name, str) or not scheme_name.strip():
            raise SourceConfigError(f"Source at index {index} is missing scheme_name.")
        if not isinstance(url, str) or not url.strip():
            raise SourceConfigError(f"Source at index {index} is missing url.")

        try:
            normalized = normalize_url(url)
        except SourceNotAllowedError as exc:
            raise SourceConfigError(f"Source at index {index} has an invalid URL: {url!r}") from exc
        if doc_id in seen_ids:
            raise SourceConfigError(f"Duplicate doc_id in allow-list: {doc_id}")
        if normalized in seen_urls:
            raise SourceConfigError(f"Duplicate URL in allow-list: {normalized}")

        seen_ids.add(doc_id)
        seen_urls.add(normalized)
        sources.append(Source(doc_id=doc_id.strip(), scheme_name=scheme_name.strip(), url=normalized))

    expected = tuple(normalize_url(url) for url in FROZEN_URLS)
    actual = tuple(source.url for source in sources)
    if actual != expected:
        raise SourceConfigError(
            "Allow-list URLs must match the five frozen scheme URLs in the problem statement."
        )

    return SourceCatalog(amc=amc, sources=tuple(sources))


def allowed_urls(catalog: SourceCatalog | None = None) -> tuple[str, ...]:
    catalog = catalog or load_sources()
    return catalog.urls


def is_allowed_url(url: str, catalog: SourceCatalog | None = None) -> bool:
    catalog = catalog or load_sources()
    try:
        normalized = normalize_url(url)
    except SourceNotAllowedError:
        return False
    return normalized in catalog.urls


def require_allowed_url(url: str, catalog: SourceCatalog | None = None) -> str:
    """Return the normalized URL if it is allow-listed; otherwise raise SourceNotAllowedError."""
    catalog = catalog or load_sources()
    try:
        normalized = normalize_url(url)
    except SourceNotAllowedError as exc:
        raise SourceNotAllowedError(f"URL is not on the corpus allow-list: {url!r}") from exc

    if normalized not in catalog.urls:
        raise SourceNotAllowedError(f"URL is not on the corpus allow-list: {url!r}")
    return normalized


def get_source_by_url(url: str, catalog: SourceCatalog | None = None) -> Source:
    catalog = catalog or load_sources()
    normalized = require_allowed_url(url, catalog)
    for source in catalog.sources:
        if source.url == normalized:
            return source
    raise SourceNotAllowedError(f"URL is not on the corpus allow-list: {url!r}")


def get_source_by_doc_id(doc_id: str, catalog: SourceCatalog | None = None) -> Source:
    catalog = catalog or load_sources()
    for source in catalog.sources:
        if source.doc_id == doc_id:
            return source
    raise SourceConfigError(f"Unknown doc_id: {doc_id!r}")
