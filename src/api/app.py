"""FastAPI application: POST /api/ask, GET /api/health, a local-only POST /api/ingest, and the FAQ page at /."""

from __future__ import annotations

import logging
import os
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from src.ingest.build_index import index_exists
from src.ingest.run_all import run_ingestion
from src.query.groq_client import load_groq_settings
from src.query.guardrails import EmptyQuestionError
from src.query.pipeline import CorpusUnavailableError, answer_question
from src.query.responses import scheme_fetched_at
from src.query.retrieve import HybridRetriever, confirm_manifest
from src.sources import load_sources

MAX_QUESTION_LENGTH = 2000
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
UI_DIR = Path(__file__).resolve().parents[1] / "ui" / "static"

logger = logging.getLogger("faq.api")


def _env_flag(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class CorpusLock:
    """Questions read the corpus concurrently; a rebuild needs it exclusively."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._readers = 0
        self._writing = False

    @property
    def rebuilding(self) -> bool:
        return self._writing

    @contextmanager
    def read(self) -> Iterator[bool]:
        with self._cond:
            acquired = not self._writing
            if acquired:
                self._readers += 1
        try:
            yield acquired
        finally:
            if acquired:
                with self._cond:
                    self._readers -= 1
                    self._cond.notify_all()

    @contextmanager
    def write(self) -> Iterator[bool]:
        with self._cond:
            acquired = not self._writing
            if acquired:
                self._writing = True
                while self._readers:
                    self._cond.wait()
        try:
            yield acquired
        finally:
            if acquired:
                with self._cond:
                    self._writing = False
                    self._cond.notify_all()


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    question: StrictStr = Field(max_length=MAX_QUESTION_LENGTH)


class AskResponse(BaseModel):
    route: str
    answer: str
    citation_url: str | None
    last_updated: str | None
    disclaimer: str


class IngestRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    fetch: bool = False


def _error(status_code: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"detail": detail})


def create_app() -> FastAPI:
    app = FastAPI(title="Mutual Fund FAQ Assistant", version="1.0.0")
    corpus_lock = CorpusLock()
    app.state.corpus_lock = corpus_lock

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        # The default handler echoes the submitted input, which could contain PII.
        return _error(
            422,
            "Send JSON with one string field 'question' of at most "
            f"{MAX_QUESTION_LENGTH} characters.",
        )

    @app.post("/api/ask", response_model=AskResponse)
    def ask(payload: AskRequest):
        with corpus_lock.read() as ready:
            if not ready:
                return _error(503, "The corpus is being rebuilt. Please try again shortly.")
            try:
                result = answer_question(
                    payload.question,
                    retriever=HybridRetriever(),
                    use_groq=_env_flag("USE_GROQ", True),
                )
            except EmptyQuestionError:
                return _error(400, "Question is empty. Please type a question.")
            except CorpusUnavailableError:
                return _error(503, "The corpus is unavailable. Run ingestion before asking questions.")
            except Exception as exc:
                logger.error("ask failed: %s", type(exc).__name__)
                return _error(500, "Something went wrong. No answer was generated.")

        if _env_flag("QUERY_LOGGING", False):
            logger.info("route=%s scheme=%s", result.response.route, result.decision.doc_id or "-")
        return result.response.as_dict()

    @app.get("/api/health")
    def health():
        catalog = load_sources()
        manifest: dict = {}
        manifest_error: str | None = None
        try:
            manifest = confirm_manifest()
        except (FileNotFoundError, ValueError) as exc:
            manifest_error = str(exc)
        has_index = index_exists()
        ready = has_index and manifest_error is None and not corpus_lock.rebuilding

        body = {
            "status": "ok" if ready else "unavailable",
            "index_exists": has_index,
            "rebuilding": corpus_lock.rebuilding,
            "manifest_error": manifest_error,
            "corpus_status": manifest.get("status"),
            "amc": catalog.amc,
            "embedding_model": manifest.get("embedding_model"),
            "chunk_count": manifest.get("chunk_count"),
            "last_updated": manifest.get("fetched_at"),
            "groq_configured": load_groq_settings().configured,
            "sources": [
                {
                    "doc_id": source.doc_id,
                    "scheme_name": source.scheme_name,
                    "url": source.url,
                    "fetched_at": scheme_fetched_at(source.doc_id),
                }
                for source in catalog.sources
            ],
        }
        return JSONResponse(status_code=200 if ready else 503, content=body)

    @app.post("/api/ingest", include_in_schema=False)
    def ingest(request: Request, payload: IngestRequest | None = None):
        host = request.client.host if request.client else ""
        if host not in LOOPBACK_HOSTS:
            return _error(403, "Ingest is available from this machine only.")

        refetch = bool(payload and payload.fetch)
        with corpus_lock.write() as acquired:
            if not acquired:
                return _error(409, "A rebuild is already running.")
            try:
                result = run_ingestion(fetch=refetch)
            except Exception as exc:
                logger.error("ingest failed: %s", exc)
                return _error(500, f"Ingest failed: {exc}")

        manifest = result["manifest"]
        fetch_status = result["fetch_status"]
        return {
            "status": manifest.get("status"),
            "fetched": refetch,
            "fetch_status": fetch_status["status"] if fetch_status else None,
            "chunk_count": manifest.get("chunk_count"),
            "last_updated": manifest.get("fetched_at"),
            "embedding_model": manifest.get("embedding_model"),
        }

    # Mounted last so the /api routes keep priority over the catch-all static mount.
    app.mount("/", StaticFiles(directory=UI_DIR, html=True), name="ui")

    return app


app = create_app()
