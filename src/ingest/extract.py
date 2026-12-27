"""Parse fetched HTML into scheme facts. Does not follow links found on the page."""

from __future__ import annotations

import json
import re
from typing import Any

from bs4 import BeautifulSoup

from src.sources import Source, require_allowed_url

CHROME_TAGS = ("script", "style", "noscript", "svg", "iframe", "nav", "header", "footer")
FACT_HEADINGS = (
    "about",
    "investment objective",
    "fund benchmark",
    "exit load",
    "expense ratio",
    "minimum investments",
    "stamp duty",
    "tax",
    "tax implication",
)
LOCK_IN_ABSENT = "not stated on this page"
REQUIRED_FACT_KEYS = (
    "expense_ratio",
    "exit_load",
    "minimum_sip",
    "lock_in",
    "riskometer",
    "benchmark",
    "statement_process",
    "capital_gains_process",
)
CONTENT_LABELS = (
    ("scheme_name", "Scheme"),
    ("fund_house", "Fund house"),
    ("category", "Category"),
    ("sub_category", "Sub-category"),
    ("plan", "Plan"),
    ("option", "Option"),
    ("isin", "ISIN"),
    ("scheme_code", "Scheme code"),
    ("expense_ratio", "Expense ratio"),
    ("expense_ratio_note", "Expense ratio note"),
    ("exit_load", "Exit load"),
    ("minimum_sip", "Minimum SIP"),
    ("minimum_lumpsum", "Minimum lumpsum investment"),
    ("minimum_additional", "Minimum additional investment"),
    ("minimum_withdrawal", "Minimum withdrawal"),
    ("lock_in", "Lock-in"),
    ("riskometer", "Riskometer"),
    ("benchmark", "Benchmark"),
    ("investment_objective", "Investment objective"),
    ("launch_date", "Launch date"),
    ("aum", "Fund size (AUM, Cr)"),
    ("nav", "NAV"),
    ("nav_date", "NAV date"),
    ("stamp_duty", "Stamp duty"),
    ("tax_implication", "Tax implication"),
    ("registrar", "Registrar"),
    ("statement_process", "Statement download process"),
    ("capital_gains_process", "Capital gains report process"),
    ("performance_reference", "Performance reference"),
)
SECTION_SPECS = (
    (
        "identity",
        "Scheme identity",
        ("scheme_name", "fund_house", "category", "sub_category", "plan", "option", "isin", "scheme_code"),
    ),
    ("expense_ratio", "Expense ratio", ("scheme_name", "expense_ratio", "expense_ratio_note")),
    ("exit_load", "Exit load", ("scheme_name", "exit_load")),
    (
        "minimum_investment",
        "Minimum investment",
        ("scheme_name", "minimum_sip", "minimum_lumpsum", "minimum_additional", "minimum_withdrawal"),
    ),
    ("lock_in", "Lock-in", ("scheme_name", "lock_in")),
    ("riskometer", "Riskometer", ("scheme_name", "riskometer")),
    ("benchmark", "Benchmark", ("scheme_name", "benchmark")),
    ("investment_objective", "Investment objective", ("scheme_name", "investment_objective")),
    ("tax_and_stamp_duty", "Tax and stamp duty", ("scheme_name", "stamp_duty", "tax_implication")),
    ("registrar", "Registrar", ("scheme_name", "registrar")),
    (
        "snapshot",
        "Snapshot values",
        ("scheme_name", "launch_date", "aum", "nav", "nav_date"),
    ),
    (
        "process",
        "Statement and capital gains process",
        ("scheme_name", "statement_process", "capital_gains_process"),
    ),
    ("performance_reference", "Performance reference", ("scheme_name", "performance_reference")),
)


def _clean_text(value: str) -> str:
    text = value.replace("\xa0", " ").replace("\u200b", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _as_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = _clean_text(value)
        return cleaned or None
    if isinstance(value, (int, float)):
        return str(value)
    return None


def _format_percent(value: Any) -> str | None:
    text = _as_text(value)
    if text is None:
        return None
    if text.endswith("%"):
        return text
    return f"{text}%"


def _format_rupees(value: Any) -> str | None:
    text = _as_text(value)
    if text is None:
        return None
    if text.startswith("₹") or text.lower().startswith("rs"):
        return text
    return f"₹{text}"


def _lock_in_text(lock_in: Any) -> str:
    if not isinstance(lock_in, dict):
        return LOCK_IN_ABSENT
    parts: list[str] = []
    for unit in ("years", "months", "days"):
        amount = lock_in.get(unit)
        if amount:
            parts.append(f"{amount} {unit}")
    return ", ".join(parts) if parts else LOCK_IN_ABSENT


def _riskometer(mf: dict[str, Any], visible_text: str) -> str | None:
    stats = mf.get("return_stats")
    if isinstance(stats, list):
        for item in stats:
            if isinstance(item, dict):
                risk = _as_text(item.get("risk"))
                if risk:
                    return risk
    match = re.search(r"\b(Low|Low to Moderate|Moderate|Moderately High|High|Very High)\s+Risk\b", visible_text)
    if match:
        return match.group(1)
    nfo_risk = _as_text(mf.get("nfo_risk"))
    if nfo_risk:
        return nfo_risk.replace(" Riskometer", "").strip()
    return None


def parse_next_data(soup: BeautifulSoup) -> dict[str, Any]:
    script = soup.find("script", id="__NEXT_DATA__")
    if script is None or not script.string:
        return {}
    try:
        payload = json.loads(script.string)
    except json.JSONDecodeError:
        return {}
    page_props = payload.get("props", {}).get("pageProps", {})
    mf = page_props.get("mfServerSideData")
    return mf if isinstance(mf, dict) else {}


def visible_text_without_chrome(soup: BeautifulSoup) -> str:
    clone = BeautifulSoup(str(soup), "lxml")
    for tag_name in CHROME_TAGS:
        for tag in clone.find_all(tag_name):
            tag.decompose()
    return _clean_text(clone.get_text("\n", strip=True))


def _sections_after_heading(visible_text: str, heading: str, max_lines: int = 8) -> list[str]:
    lines = [line.strip() for line in visible_text.splitlines() if line.strip()]
    heading_lower = heading.lower()
    stop_headings = set(FACT_HEADINGS) | {
        "holdings",
        "fund management",
        "peer comparison",
        "return calculator",
        "also manages these schemes",
        "check past data",
        "compare similar funds",
        "exit load, stamp duty and tax",
        "stamp duty on investment:",
        "min. for sip",
        "monthly sip",
        "minimum investments",
    }
    matches: list[str] = []
    for index, line in enumerate(lines):
        if line.lower() == heading_lower or line.lower().startswith(heading_lower):
            collected: list[str] = []
            for follow in lines[index + 1 : index + 1 + max_lines]:
                if follow.lower() in stop_headings:
                    break
                collected.append(follow)
            text = _clean_text(" ".join(collected))
            if text:
                matches.append(text)
    return matches


def _section_after_heading(visible_text: str, heading: str, max_lines: int = 8) -> str | None:
    matches = _sections_after_heading(visible_text, heading, max_lines=max_lines)
    return matches[0] if matches else None


def _tax_implication(mf: dict[str, Any], visible_text: str) -> str | None:
    visible_tax = _section_after_heading(visible_text, "Tax implication", max_lines=3)
    if visible_tax and "taxed" in visible_tax.lower():
        return visible_tax
    category_info = mf.get("category_info")
    if isinstance(category_info, dict):
        return _as_text(category_info.get("tax_impact"))
    return None


def _process_text(visible_text: str, needles: tuple[str, ...]) -> str | None:
    lines = [line.strip() for line in visible_text.splitlines() if line.strip()]
    for line in lines:
        lowered = line.lower()
        if any(needle in lowered for needle in needles) and "how to apply for an ipo" not in lowered:
            if len(line) > 40:
                return _clean_text(line)
    return None


def extract_scheme_facts(html: str, source: Source) -> dict[str, str]:
    """Return labeled facts for one scheme from a fetched HTML snapshot."""
    require_allowed_url(source.url)
    soup = BeautifulSoup(html, "lxml")
    mf = parse_next_data(soup)
    visible = visible_text_without_chrome(soup)

    scheme_name = _as_text(mf.get("scheme_name")) or source.scheme_name
    statement_process = _process_text(
        visible,
        ("download statement", "account statement", "consolidated account statement", "cas statement"),
    )
    capital_gains_process = _process_text(
        visible,
        ("download capital gain", "capital gains report", "capital gain statement"),
    )
    facts: dict[str, str] = {
        "scheme_name": scheme_name,
        "fund_house": _as_text(mf.get("fund_house")) or "HDFC Mutual Fund",
        "category": _as_text(mf.get("category")) or "",
        "sub_category": _as_text(mf.get("sub_category")) or "",
        "plan": _as_text(mf.get("plan_type")) or "",
        "option": _as_text(mf.get("scheme_type")) or "",
        "isin": _as_text(mf.get("isin")) or "",
        "scheme_code": _as_text(mf.get("scheme_code")) or "",
        "expense_ratio": _format_percent(mf.get("expense_ratio")) or "",
        "exit_load": _as_text(mf.get("exit_load")) or "",
        "minimum_sip": _format_rupees(mf.get("min_sip_investment")) or "",
        "minimum_lumpsum": _format_rupees(mf.get("min_investment_amount")) or "",
        "minimum_additional": _format_rupees(mf.get("mini_additional_investment")) or "",
        "minimum_withdrawal": _format_rupees(mf.get("min_withdrawal")) or "",
        "lock_in": _lock_in_text(mf.get("lock_in")),
        "riskometer": _riskometer(mf, visible) or "",
        "benchmark": _as_text(mf.get("benchmark_name")) or _as_text(mf.get("benchmark")) or "",
        "investment_objective": _as_text(mf.get("description"))
        or _section_after_heading(visible, "Investment Objective")
        or "",
        "launch_date": _as_text(mf.get("launch_date")) or "",
        "stamp_duty": _as_text(mf.get("stamp_duty")) or "",
        "tax_implication": _tax_implication(mf, visible) or "",
        "registrar": _as_text(mf.get("registrar_agent")) or "",
        "aum": _as_text(mf.get("aum")) or "",
        "nav": _as_text(mf.get("nav")) or "",
        "nav_date": _as_text(mf.get("nav_date")) or "",
        "statement_process": statement_process or "not stated on this page",
        "capital_gains_process": capital_gains_process or "not stated on this page",
        "performance_reference": (
            f"Performance details for {scheme_name} should be read from the scheme page. "
            "This snapshot stores the matching source URL and does not calculate returns."
        ),
    }

    for expense_help in _sections_after_heading(visible, "Expense ratio", max_lines=6):
        if "fee payable" in expense_help.lower():
            facts["expense_ratio_note"] = expense_help
            break

    return {key: value for key, value in facts.items() if value}


def facts_to_content(facts: dict[str, str]) -> str:
    lines = [f"{label}: {facts[key]}" for key, label in CONTENT_LABELS if facts.get(key)]
    return "\n".join(lines)


def facts_to_sections(facts: dict[str, str]) -> list[dict[str, str]]:
    """Build labeled sections that later chunking can use instead of raw HTML."""
    sections: list[dict[str, str]] = []
    for section_id, title, keys in SECTION_SPECS:
        lines = []
        for key, label in CONTENT_LABELS:
            if key in keys and facts.get(key):
                lines.append(f"{label}: {facts[key]}")
        if not lines:
            continue
        sections.append(
            {
                "section": section_id,
                "title": title,
                "text": "\n".join(lines),
            }
        )
    return sections


def fact_coverage(facts: dict[str, str]) -> dict[str, str]:
    coverage: dict[str, str] = {}
    for key in REQUIRED_FACT_KEYS:
        value = facts.get(key, "")
        if not value or value == LOCK_IN_ABSENT or value == "not stated on this page":
            coverage[key] = "absent"
        else:
            coverage[key] = "present"
    return coverage


def extract_document_payload(html: str, source: Source) -> dict[str, Any]:
    """Return structured RAG fields extracted from one HTML snapshot."""
    facts = extract_scheme_facts(html, source)
    content = facts_to_content(facts)
    if not content:
        raise ValueError(f"No scheme facts extracted for {source.doc_id}")
    return {
        "facts": facts,
        "sections": facts_to_sections(facts),
        "coverage": fact_coverage(facts),
        "content": content,
    }


def extract_document_content(html: str, source: Source) -> str:
    """Convert one allow-listed HTML snapshot into plain-text scheme content."""
    return extract_document_payload(html, source)["content"]
