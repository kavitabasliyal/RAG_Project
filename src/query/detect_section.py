"""Detect the fact section asked by a question."""

from __future__ import annotations

import re

from src.query.resolve_scheme import normalize_question

# Longer cues are more specific and win when several sections match.
SECTION_CUES: tuple[tuple[str, str], ...] = (
    ("minimum additional investment", "minimum_investment"),
    ("minimum investment", "minimum_investment"),
    ("minimum redemption", "minimum_investment"),
    ("minimum withdrawal", "minimum_investment"),
    ("minimum lumpsum", "minimum_investment"),
    ("minimum amount", "minimum_investment"),
    ("minimum sip amount", "minimum_investment"),
    ("minimum sip", "minimum_investment"),
    ("sip amount", "minimum_investment"),
    ("additional investment", "minimum_investment"),
    ("lump sum", "minimum_investment"),
    ("lumpsum", "minimum_investment"),
    ("capital gains report", "process"),
    ("statement download", "process"),
    ("download statements", "process"),
    ("download statement", "process"),
    ("account statement", "process"),
    ("capital gains", "process"),
    ("investment objective", "investment_objective"),
    ("scheme objective", "investment_objective"),
    ("objective", "investment_objective"),
    ("scheme invest in", "investment_objective"),
    ("fund invest in", "investment_objective"),
    ("fof invest in", "investment_objective"),
    ("etf invest in", "investment_objective"),
    ("it invest in", "investment_objective"),
    ("invests in", "investment_objective"),
    ("performance details", "performance_reference"),
    ("benchmark index", "benchmark"),
    ("redemption charge", "exit_load"),
    ("expense ratio", "expense_ratio"),
    ("exit load", "exit_load"),
    ("stamp duty", "tax_and_stamp_duty"),
    ("risk level", "riskometer"),
    ("scheme code", "identity"),
    ("fund house", "identity"),
    ("fund size", "snapshot"),
    ("launch date", "snapshot"),
    ("plan type", "identity"),
    ("launched", "snapshot"),
    ("lock in", "lock_in"),
    ("lockin", "lock_in"),
    ("riskometer", "riskometer"),
    ("benchmark", "benchmark"),
    ("registrar", "registrar"),
    ("category", "identity"),
    ("option", "identity"),
    ("isin", "identity"),
    ("risk", "riskometer"),
    ("aum", "snapshot"),
    ("nav", "snapshot"),
    ("tax", "tax_and_stamp_duty"),
    ("sip", "minimum_investment"),
    ("ter", "expense_ratio"),
    ("expense", "expense_ratio"),
)

SECTION_LABELS: dict[str, tuple[str, ...]] = {
    "identity": ("isin", "scheme code", "category", "plan", "option", "fund house"),
    "expense_ratio": ("expense ratio",),
    "exit_load": ("exit load",),
    "minimum_investment": ("minimum sip", "minimum lumpsum", "minimum additional", "minimum withdrawal"),
    "lock_in": ("lock-in", "lock in"),
    "riskometer": ("riskometer",),
    "benchmark": ("benchmark",),
    "investment_objective": ("investment objective",),
    "tax_and_stamp_duty": ("tax implication", "stamp duty"),
    "registrar": ("registrar",),
    "snapshot": ("nav", "aum", "fund size", "launch date"),
    "process": ("statement download", "capital gains"),
    "performance_reference": ("performance reference",),
}


def detect_sections(question: str) -> tuple[str, ...]:
    """Every section the question asks about, most specific first.

    A cue that sits inside a longer matched cue does not count on its own.
    """
    normalized = normalize_question(question)
    if not normalized:
        return ()

    matches: list[tuple[int, tuple[int, int], str]] = []
    for cue, section in SECTION_CUES:
        for found in re.finditer(rf"\b{re.escape(cue)}\b", normalized):
            matches.append((len(cue), found.span(), section))
    matches.sort(key=lambda item: item[0], reverse=True)

    occupied: list[tuple[int, int]] = []
    sections: list[str] = []
    for _, (start, end), section in matches:
        if any(start < used_end and end > used_start for used_start, used_end in occupied):
            continue
        occupied.append((start, end))
        if section not in sections:
            sections.append(section)
    return tuple(sections)


def detect_section(question: str) -> str | None:
    """Return the most specific matching section id, or None."""
    sections = detect_sections(question)
    return sections[0] if sections else None


def chunk_contains_section_label(text: str, section: str) -> bool:
    lowered = (text or "").lower()
    labels = SECTION_LABELS.get(section) or (section.replace("_", " "),)
    return any(label in lowered for label in labels)
