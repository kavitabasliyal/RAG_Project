"""Structured response object and the fixed replies that need no generation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.ingest.paths import MANIFEST_PATH
from src.sources import SourceCatalog, get_source_by_doc_id, load_sources

DISCLAIMER = "Facts-only. No investment advice."

PII_REFUSAL = (
    "I cannot process personal details such as PAN, Aadhaar, account or folio numbers, "
    "OTPs, email addresses, or phone numbers. Please remove them and ask a factual "
    "question about one of the listed HDFC schemes."
)
ADVISORY_REFUSAL = (
    "I can answer factual questions about the listed mutual fund schemes, and I cannot "
    "provide investment advice or say which fund is better. You can ask about one scheme's "
    "expense ratio, exit load, minimum SIP, riskometer, or benchmark."
)
PERFORMANCE_REPLY = (
    "I cannot calculate or compare returns. Please refer to the scheme page for "
    "performance details."
)
PERFORMANCE_REPLY_NO_SCHEME = (
    "I cannot calculate or compare returns. Please name one of the listed HDFC schemes "
    "to get its scheme page for performance details."
)
UNSUPPORTED_REPLY = (
    "I can answer only factual questions about the five listed HDFC Mutual Fund schemes "
    "from the curated corpus. That scheme or topic is not covered."
)
MISSING_FACT_REPLY = "I could not find that fact in the curated corpus for the listed schemes."
SCHEME_UNCLEAR_REPLY = (
    "Please name one of the listed HDFC schemes so I can answer from its scheme page."
)

# Router intents mapped to the `route` values of the response object.
RESPONSE_ROUTES = {
    "pii": "pii",
    "advisory": "refusal",
    "comparison": "refusal",
    "performance": "performance",
    "unsupported": "unavailable",
    "factual": "factual",
}


@dataclass(frozen=True)
class AssistantResponse:
    route: str
    answer: str
    citation_url: str | None = None
    last_updated: str | None = None
    disclaimer: str = DISCLAIMER

    def as_dict(self) -> dict[str, Any]:
        return {
            "route": self.route,
            "answer": self.answer,
            "citation_url": self.citation_url,
            "last_updated": self.last_updated,
            "disclaimer": self.disclaimer,
        }

    def render_text(self) -> str:
        lines = [self.answer]
        footer: list[str] = []
        if self.citation_url:
            footer.append(f"Source: {self.citation_url}")
        if self.last_updated:
            footer.append(f"Last updated from sources: {self.last_updated}")
        if footer:
            lines.extend(["", *footer])
        lines.extend(["", self.disclaimer])
        return "\n".join(lines)


def _load_manifest(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def scheme_fetched_at(doc_id: str, manifest_path: Path = MANIFEST_PATH) -> str | None:
    """Snapshot date for one scheme from the manifest, or None if it is not recorded."""
    for source in _load_manifest(manifest_path).get("sources") or []:
        if isinstance(source, dict) and source.get("doc_id") == doc_id:
            return source.get("fetched_at") or None
    return None


def latest_fetched_at(manifest_path: Path = MANIFEST_PATH) -> str | None:
    """Latest corpus snapshot date from the manifest, or None if it is not recorded."""
    return _load_manifest(manifest_path).get("fetched_at") or None


def pii_response() -> AssistantResponse:
    return AssistantResponse(route="pii", answer=PII_REFUSAL)


def advisory_response() -> AssistantResponse:
    return AssistantResponse(route="refusal", answer=ADVISORY_REFUSAL)


def performance_response(
    doc_id: str | None,
    *,
    catalog: SourceCatalog | None = None,
    manifest_path: Path = MANIFEST_PATH,
) -> AssistantResponse:
    """Point to the matching scheme URL only. Never return a figure or a substitute URL."""
    if doc_id is None:
        return AssistantResponse(route="performance", answer=PERFORMANCE_REPLY_NO_SCHEME)
    source = get_source_by_doc_id(doc_id, catalog or load_sources())
    return AssistantResponse(
        route="performance",
        answer=PERFORMANCE_REPLY,
        citation_url=source.url,
        last_updated=scheme_fetched_at(doc_id, manifest_path),
    )


def unsupported_response(manifest_path: Path = MANIFEST_PATH) -> AssistantResponse:
    return AssistantResponse(
        route="unavailable",
        answer=UNSUPPORTED_REPLY,
        last_updated=latest_fetched_at(manifest_path),
    )


def missing_fact_response(last_updated: str | None = None) -> AssistantResponse:
    return AssistantResponse(
        route="unavailable",
        answer=MISSING_FACT_REPLY,
        last_updated=last_updated or latest_fetched_at(),
    )


def scheme_unclear_response() -> AssistantResponse:
    return AssistantResponse(
        route="unavailable",
        answer=SCHEME_UNCLEAR_REPLY,
        last_updated=latest_fetched_at(),
    )


def factual_response(answer: str, citation_url: str, last_updated: str) -> AssistantResponse:
    return AssistantResponse(
        route="factual",
        answer=answer,
        citation_url=citation_url,
        last_updated=last_updated,
    )
