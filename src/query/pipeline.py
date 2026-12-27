"""Run the full query pipeline.

input check -> route -> resolve scheme -> retrieve -> generate or refuse -> validate -> response
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from src.query.generate import extractive_answer, generate_draft
from src.query.groq_client import USAGE_PATH, GroqSettings
from src.query.responses import (
    AssistantResponse,
    advisory_response,
    factual_response,
    missing_fact_response,
    scheme_unclear_response,
    unsupported_response,
)
from src.query.retrieve import HybridRetriever, RetrievalResult, RetrievedChunk, retrieve
from src.query.router import RouteDecision, fixed_response, route_question
from src.query.validate import says_unavailable, validate_response
from src.sources import SourceCatalog, load_sources

MAX_GROQ_ATTEMPTS = 2


class CorpusUnavailableError(RuntimeError):
    """Raised when the index or manifest is missing or incompatible."""


@dataclass
class PipelineResult:
    response: AssistantResponse
    decision: RouteDecision
    retrieval: RetrievalResult | None = None
    answer_source: str = "fixed"
    groq_requests: int = 0
    failures: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return self.response.as_dict()


def _fail_closed(retrieval: RetrievalResult) -> AssistantResponse | None:
    if retrieval.status == "ok" and retrieval.primary is not None:
        return None
    if retrieval.status == "absent":
        return missing_fact_response(retrieval.fetched_at)
    if retrieval.status == "scheme_unclear":
        return scheme_unclear_response()
    if retrieval.status == "unsupported":
        return unsupported_response()
    if retrieval.status == "comparison":
        return advisory_response()
    return missing_fact_response()


def answer_question(
    question: str | None,
    *,
    retriever: HybridRetriever | None = None,
    use_groq: bool = True,
    settings: GroqSettings | None = None,
    client: httpx.Client | None = None,
    usage_path: Path = USAGE_PATH,
    catalog: SourceCatalog | None = None,
) -> PipelineResult:
    """Answer one question. Raises EmptyQuestionError or CorpusUnavailableError."""
    catalog = catalog or load_sources()
    decision = route_question(question, catalog)
    fixed = fixed_response(decision, catalog)
    if fixed is not None:
        return PipelineResult(response=fixed, decision=decision)

    text = decision.question or ""
    try:
        retrieval = retrieve(text, retriever)
    except (FileNotFoundError, ValueError) as exc:
        raise CorpusUnavailableError(str(exc)) from exc

    result = PipelineResult(
        response=missing_fact_response(),
        decision=decision,
        retrieval=retrieval,
        answer_source="unavailable",
    )
    closed = _fail_closed(retrieval)
    if closed is not None:
        result.response = closed
        result.failures.append(retrieval.reason)
        return result

    primary: RetrievedChunk = retrieval.primary  # type: ignore[assignment]
    section_known = bool(retrieval.facts)
    context = retrieval.facts if section_known else retrieval.chunks
    evidence = [chunk.text for chunk in context]

    def check(answer: str, texts: list[str]):
        response = factual_response(answer, primary.source_url, primary.fetched_at)
        return response, validate_response(
            response,
            texts,
            doc_id=primary.doc_id,
            expected_url=primary.source_url,
            expected_date=primary.fetched_at,
            catalog=catalog,
        )

    if use_groq:
        feedback: str | None = None
        for _ in range(MAX_GROQ_ATTEMPTS):
            draft = generate_draft(
                text,
                context,
                feedback=feedback,
                settings=settings,
                client=client,
                usage_path=usage_path,
            )
            if not draft.used_groq:
                result.failures.append(draft.fallback_reason or "Groq was not used.")
                break
            result.groq_requests += 1
            if says_unavailable(draft.text):
                result.failures.append("Model said the fact is not available.")
                break
            response, validation = check(draft.text, evidence)
            if validation.ok:
                result.response = response
                result.answer_source = "groq"
                return result
            result.failures.extend(validation.failures)
            feedback = validation.describe()

    # The extractive fallback is safe only when the chunks are the asked sections.
    if section_known:
        answer = extractive_answer(text, context)
        if answer:
            response, validation = check(answer, evidence)
            if validation.ok:
                result.response = response
                result.answer_source = "extractive"
                return result
            result.failures.extend(validation.failures)

    result.response = missing_fact_response(primary.fetched_at)
    return result
