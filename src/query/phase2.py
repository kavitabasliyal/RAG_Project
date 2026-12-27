"""Phase 2 retrieval runner: resolve, retrieve, then optionally call Groq."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.query.groq_client import GroqResult, complete_from_chunks, load_groq_settings
from src.query.retrieve import RetrievalResult, retrieve

SAMPLE_QUESTIONS = (
    "What is the exit load of HDFC Large Cap Fund Direct Growth?",
    "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?",
    "What is the minimum SIP amount for HDFC Small Cap Fund Direct Growth?",
    "What is the ISIN of HDFC Mid Cap Fund Direct Growth?",
    "What is the lock-in period of HDFC Large Cap Fund?",
    "How do I download statements for HDFC Mid Cap Fund?",
    "What is the exit load of SBI Large Cap Fund?",
    "What is the minimum SIP amount?",
)

GROQ_SAMPLE_QUESTIONS = (
    "What is the exit load of HDFC Large Cap Fund Direct Growth?",
    "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?",
)


@dataclass
class Phase2Result:
    retrieval: RetrievalResult
    generation: GroqResult | None = None

    def as_dict(self) -> dict[str, Any]:
        payload = self.retrieval.as_dict()
        if self.generation is None:
            payload["generation"] = None
        else:
            payload["generation"] = {
                "used_groq": self.generation.used_groq,
                "model": self.generation.model,
                "text": self.generation.text,
                "fallback_reason": self.generation.fallback_reason,
            }
        return payload


def run_phase2(question: str, *, use_groq: bool = False) -> Phase2Result:
    """Retrieve grounded chunks, then call Groq only when retrieval succeeds."""
    retrieval = retrieve(question)
    if not use_groq or not retrieval.can_generate:
        return Phase2Result(retrieval=retrieval)

    chunk_texts = [chunk.text for chunk in retrieval.chunks]
    generation = complete_from_chunks(question, chunk_texts)
    return Phase2Result(retrieval=retrieval, generation=generation)


def format_debug(result: Phase2Result) -> str:
    retrieval = result.retrieval
    lines = [
        f"Q: {retrieval.question}",
        f"status: {retrieval.status}",
        f"scheme: {retrieval.scheme_status} {retrieval.doc_id or '-'}",
        f"section: {retrieval.section or '-'}",
        f"primary: {retrieval.primary.chunk_id if retrieval.primary else '-'}",
        f"citation: {retrieval.citation_url or '-'}",
        f"fetched_at: {retrieval.fetched_at or '-'}",
        f"reason: {retrieval.reason}",
    ]
    for chunk in retrieval.chunks:
        score = "-" if chunk.similarity is None else f"{chunk.similarity:.4f}"
        lines.append(f"  {score} {chunk.chunk_id} {chunk.source_url}")
    if result.generation is not None:
        source = "groq" if result.generation.used_groq else "extractive"
        lines.append(f"generation ({source}, {result.generation.model}): {result.generation.text}")
        if result.generation.fallback_reason:
            lines.append(f"fallback: {result.generation.fallback_reason}")
    settings = load_groq_settings()
    lines.append(f"groq_model: {settings.model}")
    return "\n".join(lines)
