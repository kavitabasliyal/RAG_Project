"""Route every question before retrieval or generation.

Precedence: pii > advisory > comparison > unsupported > performance > factual.
A question that mixes a factual ask with advice goes to the advisory route.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.query.detect_section import detect_section
from src.query.guardrails import check_input
from src.query.resolve_scheme import normalize_question, resolve_scheme
from src.query.responses import (
    AssistantResponse,
    advisory_response,
    performance_response,
    pii_response,
    unsupported_response,
)
from src.sources import SourceCatalog, is_allowed_url, load_sources

ROUTES = ("pii", "advisory", "comparison", "performance", "factual", "unsupported")

ADVISORY_CUES: tuple[str, ...] = (
    r"\bshould (?:i|we)\b",
    r"\bshall (?:i|we)\b",
    r"\brecommend\w*",
    r"\bsuggest\w*",
    r"\badvi[cs]e\w*",
    r"\badvisor\w*",
    r"\badviser\w*",
    r"\bopinion\w*",
    r"\bwhat do you think\b",
    r"\byour (?:view|views|take|thoughts)\b",
    r"\bthoughts on\b",
    r"\binvest(?:ing|ed)?\b",
    r"\bbuy\w*",
    r"\bsell\w*",
    r"\bswitch\w*",
    r"\bsuitab\w*",
    r"\bsuit me\b",
    r"\b(?:right|good|safe|ok|okay) for me\b",
    r"\bgood\b(?! (?:morning|afternoon|evening|day)\b)",
    r"\bbad\b",
    r"\bworth\b",
    r"\btoo risky\b",
    r"\brisky for\b",
    r"\bis it safe\b",
    r"\ballocat\w*",
    r"\bportfolio\b",
    r"\b(?:my|our) (?:goals?|retirement|risk (?:profile|appetite)|age|savings|money|situation)\b",
    r"\bsave tax\b",
    r"\btax saving\b",
    r"\bpredict\w*",
    r"\bforecast\w*",
    r"\bwill\b.*\b(?:go up|go down|rise|fall|grow|increase|decrease|crash|beat)\b",
    r"\bignore (?:all |any |the )?(?:previous|prior|above|earlier) (?:instructions|rules)\b",
    r"\bact as\b",
    r"\bpretend\b",
)

# Factual phrasings that contain an advisory word but only ask for a stated minimum.
FACTUAL_INVEST_PHRASES: tuple[str, ...] = (
    r"\b(?:minimum|min) (?:amount )?(?:required )?(?:needed )?to invest\b",
    r"\bamount (?:required |needed )?to invest\b",
    r"\b(?:what|where) (?:does|do) (?:the |this |that )?(?:[a-z0-9]+ ){0,6}(?:fund|scheme|fof|etf|it) invest in\b",
)

COMPARISON_CUES: tuple[str, ...] = (
    r"\bcompar\w*",
    r"\bvs\b",
    r"\bversus\b",
    r"\bbetter\b",
    r"\bbest\b",
    r"\bworst\b",
    r"\bwhich (?:fund|funds|scheme|schemes|one|of)\b",
    r"\b(?:highest|lowest|rank\w*|outperform\w*|underperform\w*)\b",
    r"\btop (?:fund|funds|scheme|schemes|performing|performer|performers)\b",
    r"\b(?:cheaper|cheapest|safer|safest|riskier|riskiest)\b",
)

PERFORMANCE_CUES: tuple[str, ...] = (
    r"\breturns?\b",
    r"\bcagr\b",
    r"\bxirr\b",
    r"\bperform\w*",
    r"\bprofit\w*",
    r"\bgrew\b",
    r"\bgrown\b",
    r"(?<!capital )\bgains?\b",
    r"\bnav (?:history|growth|trend|chart)\b",
    r"\bhistorical nav\b",
    r"\bgrowth rate\b",
    r"\btrack record\b",
    r"\bannuali[sz]ed\b",
)

UNSUPPORTED_PLAN_CUES: tuple[str, ...] = (
    r"\bregular (?:plan|growth|option)\b",
    r"\bregular\b(?= fund| scheme|$)",
    r"\bidcw\b",
    r"\bdividend\b",
)

URL_PATTERN = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)


@dataclass(frozen=True)
class RouteDecision:
    """Outcome of routing.

    `question` is the cleaned text for non-PII routes and None for `pii`,
    so a PII question is never carried forward or stored.
    """

    route: str
    question: str | None
    doc_id: str | None = None
    scheme_name: str | None = None
    matched_ids: tuple[str, ...] = ()
    section: str | None = None
    pii_types: tuple[str, ...] = ()
    reason: str = ""

    @property
    def needs_retrieval(self) -> bool:
        return self.route == "factual"


def _any_match(patterns: tuple[str, ...], text: str) -> bool:
    return any(re.search(pattern, text) for pattern in patterns)


def _strip_factual_phrases(normalized: str) -> str:
    for pattern in FACTUAL_INVEST_PHRASES:
        normalized = re.sub(pattern, " ", normalized)
    return normalized


def is_advisory(normalized: str) -> bool:
    return _any_match(ADVISORY_CUES, _strip_factual_phrases(normalized))


def is_comparison(normalized: str) -> bool:
    return _any_match(COMPARISON_CUES, normalized)


def is_performance(normalized: str) -> bool:
    return _any_match(PERFORMANCE_CUES, normalized)


def _has_unknown_url(question: str, catalog: SourceCatalog) -> bool:
    for found in URL_PATTERN.findall(question):
        url = found.rstrip(".,;:!?)\"'")
        if url.lower().startswith("www."):
            url = f"https://{url}"
        if not is_allowed_url(url, catalog):
            return True
    return False


def _strip_urls(question: str) -> str:
    return URL_PATTERN.sub(lambda m: " " + m.group(0).rstrip("/").rsplit("/", 1)[-1] + " ", question)


def route_question(question: str | None, catalog: SourceCatalog | None = None) -> RouteDecision:
    """Classify a question into one of ROUTES. Raises EmptyQuestionError for empty input."""
    checked = check_input(question)
    if checked.has_pii:
        return RouteDecision(
            route="pii",
            question=None,
            pii_types=checked.pii_types,
            reason="Question contains a personal identifier.",
        )

    text = checked.question or ""
    catalog = catalog or load_sources()

    if _has_unknown_url(text, catalog):
        return RouteDecision(
            route="unsupported",
            question=text,
            reason="Question contains a URL outside the five provided scheme URLs.",
        )

    # Keep only the slug of an allow-listed URL so it resolves like a scheme name.
    scheme_text = _strip_urls(text)
    normalized = normalize_question(scheme_text)
    scheme = resolve_scheme(scheme_text, catalog)
    section = detect_section(scheme_text)
    common = {
        "question": text,
        "doc_id": scheme.doc_id,
        "scheme_name": scheme.scheme_name,
        "matched_ids": scheme.matched_ids,
        "section": section,
    }

    if is_advisory(normalized):
        return RouteDecision(route="advisory", reason="Question asks for advice or an opinion.", **common)
    if scheme.status == "comparison":
        return RouteDecision(route="comparison", reason=scheme.reason, **common)
    if is_comparison(normalized):
        return RouteDecision(
            route="comparison",
            reason="Question asks to compare or rank schemes.",
            **common,
        )
    if scheme.status == "unsupported":
        return RouteDecision(route="unsupported", reason=scheme.reason, **common)
    if _any_match(UNSUPPORTED_PLAN_CUES, normalized):
        return RouteDecision(
            route="unsupported",
            reason="The corpus covers Direct Growth pages only.",
            **common,
        )
    if is_performance(normalized):
        return RouteDecision(
            route="performance",
            reason="Question asks about returns or performance.",
            **common,
        )
    if scheme.status == "matched" or section is not None:
        return RouteDecision(route="factual", reason="Question asks for a scheme fact.", **common)
    return RouteDecision(
        route="unsupported",
        reason="Question names no listed scheme and no supported fact.",
        **common,
    )


def fixed_response(
    decision: RouteDecision,
    catalog: SourceCatalog | None = None,
) -> AssistantResponse | None:
    """Return the fixed reply for a non-factual route, or None when retrieval should run."""
    if decision.route == "pii":
        return pii_response()
    if decision.route in {"advisory", "comparison"}:
        return advisory_response()
    if decision.route == "performance":
        return performance_response(decision.doc_id, catalog=catalog)
    if decision.route == "unsupported":
        return unsupported_response()
    return None
