"""Fetch allow-listed scheme pages and store raw HTML snapshots."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx

from src.ingest.paths import FETCH_STATUS_PATH, RAW_DIR
from src.sources import (
    Source,
    SourceCatalog,
    SourceNotAllowedError,
    load_sources,
    normalize_url,
    require_allowed_url,
)

DEFAULT_TIMEOUT_SECONDS = 30.0
MAX_RETRIES = 2
BACKOFF_SECONDS = 2.0
PAGE_DELAY_SECONDS = 1.0
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


@dataclass(frozen=True)
class FetchResult:
    doc_id: str
    scheme_name: str
    source_url: str
    fetched_at: str | None
    http_status: int | None
    ok: bool
    html_path: str | None
    kept_previous: bool
    error: str | None = None


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def snapshot_html_path(doc_id: str, raw_dir: Path = RAW_DIR) -> Path:
    return raw_dir / f"{doc_id}.html"


def snapshot_meta_path(doc_id: str, raw_dir: Path = RAW_DIR) -> Path:
    return raw_dir / f"{doc_id}.meta.json"


def load_snapshot_meta(doc_id: str, raw_dir: Path = RAW_DIR) -> dict | None:
    path = snapshot_meta_path(doc_id, raw_dir)
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _get_with_retries(
    client: httpx.Client,
    url: str,
    *,
    retries: int,
    backoff_seconds: float,
) -> httpx.Response:
    """GET once, retrying only network errors, HTTP 429, and 5xx with exponential backoff."""
    for attempt in range(retries + 1):
        last_attempt = attempt == retries
        try:
            response = client.get(url)
        except httpx.TransportError:
            if last_attempt:
                raise
        else:
            if response.status_code not in RETRYABLE_STATUS_CODES or last_attempt:
                return response
        time.sleep(backoff_seconds * (2**attempt))
    raise AssertionError("unreachable")


def fetch_url(
    url: str,
    *,
    catalog: SourceCatalog | None = None,
    client: httpx.Client | None = None,
    raw_dir: Path = RAW_DIR,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    retries: int = MAX_RETRIES,
    backoff_seconds: float = BACKOFF_SECONDS,
) -> FetchResult:
    """Fetch one allow-listed URL. Reject every other URL before any network call."""
    catalog = catalog or load_sources()
    allowed = require_allowed_url(url, catalog)
    source = next(item for item in catalog.sources if item.url == allowed)
    return fetch_source(
        source,
        catalog=catalog,
        client=client,
        raw_dir=raw_dir,
        timeout=timeout,
        retries=retries,
        backoff_seconds=backoff_seconds,
    )


def fetch_source(
    source: Source,
    *,
    catalog: SourceCatalog | None = None,
    client: httpx.Client | None = None,
    raw_dir: Path = RAW_DIR,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    retries: int = MAX_RETRIES,
    backoff_seconds: float = BACKOFF_SECONDS,
) -> FetchResult:
    catalog = catalog or load_sources()
    allowed = require_allowed_url(source.url, catalog)
    raw_dir.mkdir(parents=True, exist_ok=True)

    html_path = snapshot_html_path(source.doc_id, raw_dir)
    meta_path = snapshot_meta_path(source.doc_id, raw_dir)
    previous_exists = html_path.is_file()
    owns_client = client is None
    http_client = client or httpx.Client(
        headers=REQUEST_HEADERS,
        follow_redirects=True,
        timeout=timeout,
    )

    try:
        response = _get_with_retries(
            http_client,
            allowed,
            retries=retries,
            backoff_seconds=backoff_seconds,
        )
        final_url = normalize_url(str(response.url))
        if final_url != allowed:
            raise SourceNotAllowedError(
                f"Fetch redirected off the allow-list: {source.url} -> {response.url}"
            )
        if response.status_code != 200 or not response.text.strip():
            raise httpx.HTTPStatusError(
                f"Unexpected fetch response: HTTP {response.status_code}",
                request=response.request,
                response=response,
            )

        fetched_at = utc_now_iso()
        tmp_html = html_path.with_suffix(".html.tmp")
        tmp_html.write_text(response.text, encoding="utf-8")
        tmp_html.replace(html_path)
        _write_json(
            meta_path,
            {
                "doc_id": source.doc_id,
                "scheme_name": source.scheme_name,
                "source_url": allowed,
                "fetched_at": fetched_at,
                "http_status": response.status_code,
                "ok": True,
            },
        )
        return FetchResult(
            doc_id=source.doc_id,
            scheme_name=source.scheme_name,
            source_url=allowed,
            fetched_at=fetched_at,
            http_status=response.status_code,
            ok=True,
            html_path=str(html_path),
            kept_previous=False,
        )
    except Exception as exc:
        previous_meta = load_snapshot_meta(source.doc_id, raw_dir) if previous_exists else None
        return FetchResult(
            doc_id=source.doc_id,
            scheme_name=source.scheme_name,
            source_url=allowed,
            fetched_at=(previous_meta or {}).get("fetched_at"),
            http_status=getattr(getattr(exc, "response", None), "status_code", None),
            ok=False,
            html_path=str(html_path) if previous_exists else None,
            kept_previous=previous_exists,
            error=str(exc),
        )
    finally:
        if owns_client:
            http_client.close()


def fetch_all(
    *,
    catalog: SourceCatalog | None = None,
    client: httpx.Client | None = None,
    raw_dir: Path = RAW_DIR,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    retries: int = MAX_RETRIES,
    backoff_seconds: float = BACKOFF_SECONDS,
    page_delay_seconds: float = PAGE_DELAY_SECONDS,
) -> dict:
    """Fetch the five allow-listed pages once. Keep prior snapshots on failure."""
    catalog = catalog or load_sources()
    raw_dir.mkdir(parents=True, exist_ok=True)
    owns_client = client is None
    http_client = client or httpx.Client(
        headers=REQUEST_HEADERS,
        follow_redirects=True,
        timeout=timeout,
    )

    results: list[FetchResult] = []
    try:
        for index, source in enumerate(catalog.sources):
            if index and page_delay_seconds:
                time.sleep(page_delay_seconds)
            results.append(
                fetch_source(
                    source,
                    catalog=catalog,
                    client=http_client,
                    raw_dir=raw_dir,
                    timeout=timeout,
                    retries=retries,
                    backoff_seconds=backoff_seconds,
                )
            )
    finally:
        if owns_client:
            http_client.close()

    failed = [item for item in results if not item.ok]
    status = {
        "amc": catalog.amc,
        "fetched_at": utc_now_iso(),
        "status": "partial" if failed else "success",
        "urls": [source.url for source in catalog.sources],
        "results": [asdict(item) for item in results],
    }
    status_path = raw_dir / FETCH_STATUS_PATH.name
    _write_json(status_path, status)
    return status
