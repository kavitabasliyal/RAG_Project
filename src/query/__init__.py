"""Online query pipeline: guardrails, routing, retrieval, generation, and validation."""

from src.query.detect_section import detect_section
from src.query.groq_client import complete_from_chunks, load_groq_settings
from src.query.guardrails import EmptyQuestionError, check_input, detect_pii
from src.query.phase2 import run_phase2
from src.query.pipeline import CorpusUnavailableError, PipelineResult, answer_question
from src.query.resolve_scheme import resolve_scheme
from src.query.responses import AssistantResponse
from src.query.retrieve import retrieve
from src.query.router import RouteDecision, fixed_response, route_question
from src.query.validate import validate_response

__all__ = [
    "AssistantResponse",
    "CorpusUnavailableError",
    "EmptyQuestionError",
    "PipelineResult",
    "RouteDecision",
    "answer_question",
    "check_input",
    "complete_from_chunks",
    "detect_pii",
    "detect_section",
    "fixed_response",
    "load_groq_settings",
    "resolve_scheme",
    "retrieve",
    "route_question",
    "run_phase2",
    "validate_response",
]
