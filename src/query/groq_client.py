"""Groq client for facts-only generation after retrieval."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Sequence

import httpx
from dotenv import load_dotenv

from src.sources import PROJECT_ROOT

DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
DEFAULT_GROQ_BASE_URL = "https://api.groq.com/openai/v1"
REQUESTS_PER_MINUTE = 10
REQUESTS_PER_DAY = 100
TOKENS_PER_MINUTE = 8_000
TOKENS_PER_DAY = 200_000
MAX_COMPLETION_TOKENS = 256
REASONING_EFFORT = "low"
USAGE_PATH = PROJECT_ROOT / "data" / "groq_usage.json"

SYSTEM_PROMPT = (
    "You answer facts-only questions about listed mutual fund schemes. "
    "Use only the supplied context. If the context does not contain the answer, "
    "say that the fact is not available. Do not give advice, rankings, or recommendations. "
    "Do not calculate or compare returns. Do not invent numbers, dates, or scheme attributes. "
    "Name the scheme. Do not include URLs. Write plain text without markdown, "
    "in at most 3 sentences."
)


class GroqError(RuntimeError):
    """Raised when Groq cannot complete a request."""


class GroqQuotaError(GroqError):
    """Raised when a local or remote Groq quota would be exceeded."""


@dataclass(frozen=True)
class GroqSettings:
    api_key: str
    base_url: str
    model: str

    @property
    def configured(self) -> bool:
        return bool(self.api_key)


@dataclass
class GroqResult:
    text: str
    model: str
    used_groq: bool
    prompt_tokens: int = 0
    completion_tokens: int = 0
    fallback_reason: str | None = None


def load_groq_settings() -> GroqSettings:
    load_dotenv()
    return GroqSettings(
        api_key=(os.getenv("GROQ_API_KEY") or "").strip(),
        base_url=(os.getenv("GROQ_BASE_URL") or DEFAULT_GROQ_BASE_URL).strip().rstrip("/"),
        model=(os.getenv("GROQ_MODEL") or DEFAULT_GROQ_MODEL).strip() or DEFAULT_GROQ_MODEL,
    )


def estimate_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4)


def _today() -> str:
    return date.today().isoformat()


def _empty_usage() -> dict[str, Any]:
    return {
        "day": _today(),
        "day_requests": 0,
        "day_tokens": 0,
        "minute_started": time.time(),
        "minute_requests": 0,
        "minute_tokens": 0,
    }


def load_usage(path: Path = USAGE_PATH) -> dict[str, Any]:
    if not path.is_file():
        return _empty_usage()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty_usage()
    if payload.get("day") != _today():
        fresh = _empty_usage()
        fresh["minute_started"] = payload.get("minute_started") or time.time()
        return fresh
    return payload


def save_usage(payload: dict[str, Any], path: Path = USAGE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _refresh_minute(usage: dict[str, Any]) -> dict[str, Any]:
    started = float(usage.get("minute_started") or 0)
    if time.time() - started >= 60:
        usage["minute_started"] = time.time()
        usage["minute_requests"] = 0
        usage["minute_tokens"] = 0
    return usage


def check_quota(estimated_tokens: int, path: Path = USAGE_PATH) -> dict[str, Any]:
    usage = _refresh_minute(load_usage(path))
    if int(usage.get("day_requests") or 0) >= REQUESTS_PER_DAY:
        raise GroqQuotaError("Groq daily request limit of 100 has been reached.")
    if int(usage.get("minute_requests") or 0) >= REQUESTS_PER_MINUTE:
        raise GroqQuotaError("Groq request limit of 10 per minute has been reached.")
    if int(usage.get("day_tokens") or 0) + estimated_tokens > TOKENS_PER_DAY:
        raise GroqQuotaError("Groq daily token limit of 200K would be exceeded.")
    if int(usage.get("minute_tokens") or 0) + estimated_tokens > TOKENS_PER_MINUTE:
        raise GroqQuotaError("Groq token limit of 8K per minute would be exceeded.")
    return usage


def record_usage(prompt_tokens: int, completion_tokens: int, path: Path = USAGE_PATH) -> None:
    usage = _refresh_minute(load_usage(path))
    total = max(0, prompt_tokens) + max(0, completion_tokens)
    usage["day_requests"] = int(usage.get("day_requests") or 0) + 1
    usage["day_tokens"] = int(usage.get("day_tokens") or 0) + total
    usage["minute_requests"] = int(usage.get("minute_requests") or 0) + 1
    usage["minute_tokens"] = int(usage.get("minute_tokens") or 0) + total
    save_usage(usage, path)


def build_messages(
    question: str,
    chunk_texts: Sequence[str],
    feedback: str | None = None,
) -> list[dict[str, str]]:
    context = "\n\n".join(text.strip() for text in chunk_texts if text and text.strip())
    if not context:
        raise GroqError("Groq calls require retrieved chunk text.")
    user = f"Context:\n{context}\n\nQuestion: {question.strip()}"
    if feedback:
        user += f"\n\nYour previous answer was rejected: {feedback.strip()} Answer again."
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def extractive_fallback(chunk_texts: Sequence[str], reason: str) -> GroqResult:
    text = next((item.strip() for item in chunk_texts if item and item.strip()), "")
    return GroqResult(
        text=text,
        model=load_groq_settings().model,
        used_groq=False,
        fallback_reason=reason,
    )


def complete_from_chunks(
    question: str,
    chunk_texts: Sequence[str],
    *,
    settings: GroqSettings | None = None,
    client: httpx.Client | None = None,
    usage_path: Path = USAGE_PATH,
    feedback: str | None = None,
) -> GroqResult:
    """Call Groq once with retrieved chunk text. Fall back to extractive text on quota/key errors."""
    settings = settings or load_groq_settings()
    if not settings.configured:
        return extractive_fallback(chunk_texts, "GROQ_API_KEY is missing.")

    messages = build_messages(question, chunk_texts, feedback)
    estimated = estimate_tokens(SYSTEM_PROMPT + messages[1]["content"]) + MAX_COMPLETION_TOKENS
    try:
        check_quota(estimated, usage_path)
    except GroqQuotaError as exc:
        return extractive_fallback(chunk_texts, str(exc))

    payload = {
        "model": settings.model,
        "messages": messages,
        "temperature": 0,
        "max_tokens": MAX_COMPLETION_TOKENS,
        "reasoning_effort": REASONING_EFFORT,
    }
    headers = {
        "Authorization": f"Bearer {settings.api_key}",
        "Content-Type": "application/json",
    }
    url = f"{settings.base_url}/chat/completions"
    owns_client = client is None
    http = client or httpx.Client(timeout=30.0)
    try:
        response = http.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        return extractive_fallback(chunk_texts, f"Groq request failed: {exc}")
    finally:
        if owns_client:
            http.close()

    if response.status_code == 429:
        return extractive_fallback(chunk_texts, "Groq returned HTTP 429.")
    if response.status_code >= 400:
        return extractive_fallback(chunk_texts, f"Groq returned HTTP {response.status_code}.")

    body = response.json()
    choices = body.get("choices") or []
    message = (choices[0].get("message") if choices else {}) or {}
    text = (message.get("content") or "").strip()
    usage = body.get("usage") or {}
    prompt_tokens = int(usage.get("prompt_tokens") or estimate_tokens(messages[1]["content"]))
    completion_tokens = int(usage.get("completion_tokens") or estimate_tokens(text or " "))
    record_usage(prompt_tokens, completion_tokens, usage_path)
    if not text:
        return extractive_fallback(chunk_texts, "Groq returned an empty completion.")
    return GroqResult(
        text=text,
        model=settings.model,
        used_groq=True,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
    )
