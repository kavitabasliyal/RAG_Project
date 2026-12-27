"""Current fact values from the committed corpus in data/processed.

The daily refresh rewrites these values, so tests that run against the real corpus compare
with them instead of hard-coding today's figures.
"""

import json
import re
from functools import cache
from pathlib import Path

PROCESSED_DIR = Path(__file__).resolve().parents[1] / "data" / "processed"
FIGURE = re.compile(r"₹\s?[\d,]+(?:\.\d+)?|\d+(?:\.\d+)?%")


@cache
def _facts(doc_id: str) -> dict[str, str]:
    document = json.loads((PROCESSED_DIR / f"{doc_id}.json").read_text(encoding="utf-8"))
    return document["facts"]


def fact(doc_id: str, key: str) -> str:
    return _facts(doc_id)[key]


def figure(doc_id: str, key: str) -> str:
    """First rupee amount or percentage in a fact, e.g. "1%" from the exit-load sentence."""
    match = FIGURE.search(fact(doc_id, key))
    if match is None:
        raise ValueError(f"{doc_id} {key} has no figure: {fact(doc_id, key)!r}")
    return match.group(0)
