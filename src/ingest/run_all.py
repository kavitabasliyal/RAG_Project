"""Run the full ingestion pipeline: fetch, extract, chunk, embed, index, manifest.

Used by the daily GitHub Actions refresh and by the local POST /api/ingest rebuild.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path
from typing import Any

from src.ingest.build_index import build_index
from src.ingest.chunk import chunk_all
from src.ingest.documents import extract_all
from src.ingest.fetch import fetch_all
from src.ingest.paths import INDEX_DIR


def clear_index_dir(index_dir: Path | None = None) -> None:
    """Empty the index folder. Chroma leaves the old segment folder behind when a collection
    is replaced. Only safe when no Chroma client in this process has opened the index yet."""
    index_dir = index_dir or INDEX_DIR
    if not index_dir.is_dir():
        return
    for child in index_dir.iterdir():
        if child.name == ".gitkeep":
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()


def run_ingestion(*, fetch: bool = True, clean_index: bool = False) -> dict[str, Any]:
    """Rebuild the corpus from the allow-list. Always re-chunks so new facts reach the index."""
    fetch_status = None
    if fetch:
        fetch_status = fetch_all()
        extract_all()
    chunks = chunk_all()
    if clean_index:
        clear_index_dir()
    manifest = build_index()
    return {
        "fetch_status": fetch_status,
        "chunk_count": len(chunks),
        "manifest": manifest,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--skip-fetch",
        action="store_true",
        help="Rebuild chunks and the index from existing processed documents without fetching.",
    )
    parser.add_argument(
        "--clean-index",
        action="store_true",
        help="Delete data/index before rebuilding. Do not use while the API is running.",
    )
    args = parser.parse_args(argv)

    result = run_ingestion(fetch=not args.skip_fetch, clean_index=args.clean_index)
    fetch_status = result["fetch_status"]
    manifest = result["manifest"]

    if fetch_status is not None:
        print(f"Fetch status: {fetch_status['status']}")
        for item in fetch_status["results"]:
            marker = "ok" if item["ok"] else "failed"
            extra = f" ({item['error']})" if item.get("error") else ""
            print(f"- {item['doc_id']}: {marker}, HTTP {item['http_status']}{extra}")
    print(f"Chunks built: {result['chunk_count']}")
    print(f"Index status: {manifest['status']}; chunks indexed: {manifest['chunk_count']}")
    print(f"Fetched at: {manifest['fetched_at']}")

    if fetch_status is not None and fetch_status["status"] != "success":
        print("Fetch was not fully successful. Do not publish this corpus.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
