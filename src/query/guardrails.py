"""Input checks that run before routing: empty input and PII detection."""

from __future__ import annotations

import re
from dataclasses import dataclass

PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", re.compile(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", re.IGNORECASE)),
    ("pan", re.compile(r"\b[a-z]{5}\d{4}[a-z]\b", re.IGNORECASE)),
    ("aadhaar", re.compile(r"(?<!\d)[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")),
    (
        "otp",
        re.compile(
            r"\b(?:otp|one[\s-]?time[\s-]?password|verification\s+code)\b\D{0,20}\d{4,8}(?!\d)"
            r"|(?<!\d)\d{4,8}\s+is\s+(?:my|the)\s+(?:otp|one[\s-]?time[\s-]?password)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "phone",
        re.compile(r"(?<![\d+])(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)"),
    ),
    (
        "account_number",
        re.compile(
            r"(?:\b(?:folio|account|acct|a/c|demat|dp\s+id|client\s+id|customer\s+id|crn)\b)"
            r"(?:\s*(?:number|no\.?|num|id|#))?\s*(?:is\s+)?[:#-]?\s*\d{4,}"
            r"|(?<!\d)\d{9,18}(?!\d)",
            re.IGNORECASE,
        ),
    ),
)


class EmptyQuestionError(ValueError):
    """Raised when a question is empty or whitespace only."""


@dataclass(frozen=True)
class InputCheck:
    """Result of the input check.

    `question` is None when PII was found, so callers cannot store or forward it.
    `pii_types` names the identifier kinds only, never the matched values.
    """

    status: str
    question: str | None
    pii_types: tuple[str, ...] = ()

    @property
    def has_pii(self) -> bool:
        return self.status == "pii"


def clean_question(question: str | None) -> str:
    """Trim and collapse whitespace. Raise EmptyQuestionError for empty input."""
    if not isinstance(question, str):
        raise EmptyQuestionError("Question must be a non-empty string.")
    cleaned = re.sub(r"\s+", " ", question).strip()
    if not cleaned:
        raise EmptyQuestionError("Question is empty.")
    return cleaned


def detect_pii(text: str) -> tuple[str, ...]:
    """Return the PII kinds found in the text, in a stable order."""
    return tuple(kind for kind, pattern in PII_PATTERNS if pattern.search(text or ""))


def check_input(question: str | None) -> InputCheck:
    """Trim the question, then refuse it if it carries a personal identifier."""
    cleaned = clean_question(question)
    pii_types = detect_pii(cleaned)
    if pii_types:
        return InputCheck(status="pii", question=None, pii_types=pii_types)
    return InputCheck(status="ok", question=cleaned)
