"""Map a question to one of the five schemes, or mark comparison/unsupported."""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.sources import SourceCatalog, load_sources

SCHEME_ALIASES: dict[str, tuple[str, ...]] = {
    "hdfc-mid-cap": (
        "hdfc mid cap fund direct growth",
        "hdfc mid cap fund",
        "hdfc mid cap",
        "hdfc midcap",
        "mid cap fund",
        "mid cap",
        "midcap",
    ),
    "hdfc-small-cap": (
        "hdfc small cap fund direct growth",
        "hdfc small cap fund",
        "hdfc small cap",
        "hdfc smallcap",
        "small cap fund",
        "small cap",
        "smallcap",
    ),
    "hdfc-large-cap": (
        "hdfc large cap fund direct growth",
        "hdfc large cap fund",
        "hdfc large cap",
        "hdfc largecap",
        "large cap fund",
        "large cap",
        "largecap",
    ),
    "hdfc-silver-etf-fof": (
        "hdfc silver etf fof direct growth",
        "hdfc silver etf fof",
        "hdfc silver etf",
        "hdfc silver fof",
        "hdfc silver",
        "silver etf fof",
        "silver etf",
        "silver fof",
        "silver",
    ),
    "hdfc-multi-cap": (
        "hdfc multi cap fund direct growth",
        "hdfc multi cap fund",
        "hdfc multi cap",
        "hdfc multicap",
        "multi cap fund",
        "multi cap",
        "multicap",
    ),
}

UNSUPPORTED_AMC_PATTERNS = (
    r"\bsbi\b",
    r"\bicici\b",
    r"\baxis\b",
    r"\bnippon\b",
    r"\bkotak\b",
    r"\buti\b",
    r"\bmirae\b",
    r"\bparag parikh\b",
    r"\bppfas\b",
    r"\bquant\b",
    r"\bdsp\b",
    r"\btata\b",
    r"\baditya birla\b",
    r"\bbirla sun life\b",
    r"\bfranklin\b",
    r"\bmotilal\b",
    r"\bcanara\b",
    r"\bhsbc\b",
    r"\bbandhan\b",
    r"\binvesco\b",
    r"\bedelweiss\b",
    r"\blic\b",
    r"\bbaroda\b",
    r"\bmahindra\b",
    r"\bsundaram\b",
    r"\bpgim\b",
    r"\bwhiteoak\b",
    r"\bbajaj\b",
)

UNSUPPORTED_SCHEME_PATTERNS = (
    r"\belss\b",
    r"\bflexi cap\b",
    r"\bflexicap\b",
    r"\bfocused fund\b",
    r"\bvalue fund\b",
    r"\bindex fund\b",
    r"\bliquid fund\b",
    r"\bovernight fund\b",
    r"\bgilt\b",
    r"\barbitrage\b",
    r"\bhybrid fund\b",
    r"\btax saver\b",
    r"\bbalanced advantage\b",
)


@dataclass(frozen=True)
class SchemeResolution:
    status: str
    doc_id: str | None = None
    scheme_name: str | None = None
    matched_ids: tuple[str, ...] = ()
    reason: str = ""


def normalize_question(question: str) -> str:
    text = (question or "").lower().replace("-", " ")
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _alias_pattern(alias: str) -> re.Pattern[str]:
    escaped = re.escape(alias).replace(r"\ ", r"\s+")
    return re.compile(rf"\b{escaped}\b")


def _find_scheme_matches(normalized: str) -> list[str]:
    occupied: list[tuple[int, int]] = []
    matched: list[str] = []

    aliases: list[tuple[int, str, str]] = []
    for doc_id, names in SCHEME_ALIASES.items():
        for alias in names:
            aliases.append((len(alias), doc_id, alias))
    aliases.sort(key=lambda item: item[0], reverse=True)

    for _, doc_id, alias in aliases:
        for found in _alias_pattern(alias).finditer(normalized):
            span = found.span()
            if any(not (span[1] <= start or span[0] >= end) for start, end in occupied):
                continue
            occupied.append(span)
            if doc_id not in matched:
                matched.append(doc_id)
            break
    return matched


def _unsupported_reason(normalized: str) -> str | None:
    for pattern in UNSUPPORTED_AMC_PATTERNS:
        if re.search(pattern, normalized):
            return "Question names an AMC outside the curated HDFC corpus."
    for pattern in UNSUPPORTED_SCHEME_PATTERNS:
        if re.search(pattern, normalized):
            return "Question names a scheme type outside the five provided URLs."
    if re.search(r"\bhdfc\b", normalized):
        supported_tokens = (
            "mid cap",
            "midcap",
            "small cap",
            "smallcap",
            "large cap",
            "largecap",
            "multi cap",
            "multicap",
            "silver",
        )
        if "fund" in normalized and not any(token in normalized for token in supported_tokens):
            return "Question names an HDFC scheme outside the five provided URLs."
    return None


def resolve_scheme(
    question: str,
    catalog: SourceCatalog | None = None,
) -> SchemeResolution:
    """Resolve a question to one supported scheme, or mark comparison/unsupported."""
    catalog = catalog or load_sources()
    names = {source.doc_id: source.scheme_name for source in catalog.sources}
    normalized = normalize_question(question)
    if not normalized:
        return SchemeResolution(status="unnamed", reason="Question is empty.")

    unsupported = _unsupported_reason(normalized)
    if unsupported:
        return SchemeResolution(status="unsupported", reason=unsupported)

    matched = _find_scheme_matches(normalized)
    if len(matched) >= 2:
        return SchemeResolution(
            status="comparison",
            matched_ids=tuple(matched),
            reason="Question names two or more supported schemes.",
        )
    if len(matched) == 1:
        doc_id = matched[0]
        return SchemeResolution(
            status="matched",
            doc_id=doc_id,
            scheme_name=names.get(doc_id),
            matched_ids=(doc_id,),
            reason="One supported scheme matched.",
        )
    return SchemeResolution(status="unnamed", reason="No supported scheme was named.")
