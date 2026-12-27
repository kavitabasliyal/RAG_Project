"""Validate a factual answer against the response contract before it is shown."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from src.query.resolve_scheme import _find_scheme_matches, normalize_question
from src.query.responses import DISCLAIMER, AssistantResponse
from src.sources import SourceCatalog, is_allowed_url, load_sources

MAX_SENTENCES = 3
FOOTER_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9₹\"'(])")
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
URL_IN_TEXT = re.compile(
    r"https?://|www\.|\b[a-z0-9-]+\.(?:com|in|org|net|io|co)\b|\]\(",
    re.IGNORECASE,
)

# Each pattern fails validation only when it is absent from the retrieved evidence,
# so grounded page text such as "returns are taxed at 20%" still passes.
ADVISORY_PATTERNS: tuple[str, ...] = (
    r"\brecommend\w*",
    r"\bsuggest\w*",
    r"\bshould\b",
    r"\badvi[cs]\w*",
    r"\bbetter\b",
    r"\bbest\b",
    r"\bsuitab\w*",
    r"\bideal\b",
    r"\bworth\b",
    r"\bgood (?:investment|choice|option|fund|time)\b",
    r"\bconsider (?:investing|buying|selling|switching)\b",
    r"\b(?:buy|sell|switch)\b",
    r"\b(?:safe|safer|safest|risky|riskier)\b",
)
PERFORMANCE_PATTERNS: tuple[str, ...] = (
    r"\breturn(?:ed|s)?\s+(?:of\s+|was\s+|were\s+|is\s+|about\s+|around\s+|approximately\s+)?[+-]?\d",
    r"\b\d+(?:\.\d+)?\s*%\s+(?:return|returns|cagr|gain|gains|growth)\b",
    r"\bcagr\b",
    r"\bxirr\b",
    r"\bannuali[sz]ed\b",
    r"\bgrew\b",
    r"\bgained\b",
    r"\b(?:out|under)perform\w*",
    r"\bcompared (?:to|with)\b",
)
UNAVAILABLE_PATTERNS: tuple[str, ...] = (
    r"\bnot (?:available|stated|provided|mentioned|specified|listed|found|included)\b",
    r"\bdoes not (?:contain|include|mention|provide|specify|state)\b",
    r"\bdoesn't (?:contain|include|mention|provide|specify|state)\b",
    r"\bno information\b",
    r"\bcannot (?:find|determine|answer)\b",
    r"\bunable to\b",
)


@dataclass(frozen=True)
class ValidationResult:
    failures: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.failures

    def describe(self) -> str:
        return "; ".join(self.failures)


def split_sentences(text: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if not cleaned:
        return []
    return [part.strip() for part in SENTENCE_BREAK.split(cleaned) if part.strip()]


def limit_sentences(text: str, limit: int = MAX_SENTENCES) -> str:
    return " ".join(split_sentences(text)[:limit])


def _numbers(text: str) -> set[str]:
    return {token.replace(",", "") for token in NUMBER.findall(text or "")}


def _ungrounded(patterns: Sequence[str], answer: str, evidence: str) -> list[str]:
    lowered_answer = answer.lower()
    lowered_evidence = evidence.lower()
    return [
        pattern
        for pattern in patterns
        if re.search(pattern, lowered_answer) and not re.search(pattern, lowered_evidence)
    ]


def says_unavailable(text: str) -> bool:
    lowered = (text or "").lower()
    return any(re.search(pattern, lowered) for pattern in UNAVAILABLE_PATTERNS)


def validate_answer_text(answer: str, evidence_texts: Sequence[str], doc_id: str | None) -> list[str]:
    """Checks on the answer body only: length, URLs, grounding, advice, and returns."""
    failures: list[str] = []
    text = (answer or "").strip()
    if not text:
        return ["Answer is empty."]

    evidence = "\n".join(evidence_texts)
    if len(split_sentences(text)) > MAX_SENTENCES:
        failures.append(f"Answer has more than {MAX_SENTENCES} sentences.")
    if URL_IN_TEXT.search(text):
        failures.append("Answer text must not contain a URL or link.")

    missing = sorted(_numbers(text) - _numbers(evidence))
    if missing:
        failures.append(f"Numbers not found in the retrieved text: {', '.join(missing)}.")

    answer_schemes = set(_find_scheme_matches(normalize_question(text)))
    evidence_schemes = set(_find_scheme_matches(normalize_question(evidence)))
    other = answer_schemes - evidence_schemes - ({doc_id} if doc_id else set())
    if other:
        failures.append("Answer names a scheme that is not in the retrieved text.")

    if _ungrounded(ADVISORY_PATTERNS, text, evidence):
        failures.append("Answer contains advisory language.")
    if _ungrounded(PERFORMANCE_PATTERNS, text, evidence):
        failures.append("Answer calculates or compares returns.")
    return failures


def validate_response(
    response: AssistantResponse,
    evidence_texts: Sequence[str],
    *,
    doc_id: str | None,
    expected_url: str,
    expected_date: str,
    catalog: SourceCatalog | None = None,
) -> ValidationResult:
    """Full answer-contract check for a factual response."""
    catalog = catalog or load_sources()
    failures = validate_answer_text(response.answer, evidence_texts, doc_id)

    if response.route != "factual":
        failures.append("Route must be factual.")
    if not response.citation_url or not is_allowed_url(response.citation_url, catalog):
        failures.append("Citation must be exactly one allow-listed URL.")
    elif response.citation_url != expected_url:
        failures.append("Citation must match the scheme of the supporting chunk.")
    if not response.last_updated or not FOOTER_DATE.match(response.last_updated):
        failures.append("Footer date is missing.")
    elif response.last_updated != expected_date:
        failures.append("Footer date must match the chunk fetched_at.")

    rendered = response.render_text()
    if len(re.findall(r"https?://\S+", rendered)) != 1:
        failures.append("Rendered answer must contain exactly one URL.")
    if f"Last updated from sources: {response.last_updated}" not in rendered:
        failures.append("Footer is missing from the rendered answer.")
    if response.disclaimer != DISCLAIMER:
        failures.append("Disclaimer is missing.")
    return ValidationResult(failures=tuple(failures))
