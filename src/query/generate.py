"""Draft a facts-only answer: extractive from the best chunk, or Groq from retrieved chunks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import httpx

from src.query.groq_client import USAGE_PATH, GroqSettings, complete_from_chunks
from src.query.resolve_scheme import normalize_question
from src.query.retrieve import RetrievedChunk
from src.query.validate import limit_sentences

SKIPPED_LABEL_SUFFIXES = (" note",)
SKIPPED_LABELS = {"scheme", "performance reference"}

# Question words that pick one labeled line inside a multi-line section.
LABEL_ALIASES: dict[str, tuple[str, ...]] = {
    "fund size (aum, cr)": ("aum", "fund size"),
    "minimum sip": ("sip",),
    "minimum lumpsum investment": ("lumpsum", "lump sum"),
    "minimum additional investment": ("additional",),
    "minimum withdrawal": ("withdrawal", "redemption"),
    "launch date": ("launch date", "launched"),
    "statement download process": ("statement", "statements"),
    "capital gains report process": ("capital gains",),
    "tax implication": ("tax",),
    "sub-category": ("sub category",),
}

MARKDOWN = (
    (re.compile(r"\*\*(.+?)\*\*"), r"\1"),
    (re.compile(r"__(.+?)__"), r"\1"),
    (re.compile(r"`([^`]*)`"), r"\1"),
    (re.compile(r"(?m)^\s{0,3}#{1,6}\s*"), ""),
    (re.compile(r"(?m)^\s*(?:[-*•]|\d+\.)\s+"), ""),
)


@dataclass
class Draft:
    text: str
    used_groq: bool
    fallback_reason: str | None = None


def fact_lines(chunk_text: str) -> list[tuple[str, str]]:
    """Labeled `Label: value` lines from a chunk, without the scheme line and notes."""
    lines: list[tuple[str, str]] = []
    for raw in (chunk_text or "").splitlines():
        if ":" not in raw:
            continue
        label, value = (part.strip() for part in raw.split(":", 1))
        lowered = label.lower()
        if not value or lowered in SKIPPED_LABELS or lowered.endswith(SKIPPED_LABEL_SUFFIXES):
            continue
        lines.append((label, value))
    return lines


def _label_matches(label: str, normalized_question: str) -> bool:
    aliases = LABEL_ALIASES.get(label.lower(), (normalize_question(label),))
    return any(re.search(rf"\b{re.escape(alias)}\b", normalized_question) for alias in aliases)


def _label_text(label: str) -> str:
    if len(label) > 1 and label[1].islower():
        return label[0].lower() + label[1:]
    return label


def _clause(label: str, value: str) -> str:
    value = value.strip().rstrip(".")
    if value.lower().startswith(label.lower()):
        value = value[len(label) :].lstrip(" :,")
        value = re.sub(r"^(?:of|is)\s+", "", value)
    if re.match(r"(?:The|A|An|If)\b", value):
        return f"the {_label_text(label)} reads: {value}"
    return f"the {_label_text(label)} is {value}"


def extractive_answer(question: str, chunks: Sequence[RetrievedChunk]) -> str | None:
    """Build an answer of at most 3 sentences from the labeled lines of one scheme's fact chunks."""
    normalized = normalize_question(question)
    selected: list[tuple[str, str]] = []
    for chunk in chunks:
        lines = fact_lines(chunk.text)
        asked = [line for line in lines if _label_matches(line[0], normalized)]
        selected.extend(asked or lines)
    if not selected:
        return None
    clauses = "; ".join(_clause(label, value) for label, value in selected)
    return limit_sentences(f"For {chunks[0].scheme_name}, {clauses}.")


def clean_model_text(text: str) -> str:
    cleaned = text or ""
    for pattern, replacement in MARKDOWN:
        cleaned = pattern.sub(replacement, cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def generate_draft(
    question: str,
    chunks: Sequence[RetrievedChunk],
    *,
    feedback: str | None = None,
    settings: GroqSettings | None = None,
    client: httpx.Client | None = None,
    usage_path: Path = USAGE_PATH,
) -> Draft:
    """One Groq request over retrieved chunk text only. Never called without chunks."""
    texts = [chunk.text for chunk in chunks if chunk.text]
    if not texts:
        return Draft(text="", used_groq=False, fallback_reason="No retrieved chunks.")
    result = complete_from_chunks(
        question,
        texts,
        settings=settings,
        client=client,
        usage_path=usage_path,
        feedback=feedback,
    )
    if not result.used_groq:
        return Draft(text="", used_groq=False, fallback_reason=result.fallback_reason)
    return Draft(text=clean_model_text(result.text), used_groq=True)
