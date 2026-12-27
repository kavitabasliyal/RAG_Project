"""Hybrid retrieval over section chunks and the Chroma BGE index."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from src.ingest.build_index import COLLECTION_NAME, get_collection, index_exists
from src.ingest.chunk import load_chunks
from src.ingest.embed import DEFAULT_EMBEDDING_MODEL, embed_query
from src.ingest.paths import INDEX_DIR, MANIFEST_PATH, PROCESSED_DIR
from src.query.detect_section import chunk_contains_section_label, detect_sections
from src.query.resolve_scheme import SchemeResolution, resolve_scheme
from src.sources import is_allowed_url, load_sources, require_allowed_url

SCHEME_NAMED_FLOOR = 0.70
SCHEME_UNNAMED_FLOOR = 0.55
KNOWN_SCHEME_TOP_K = 4
CROSS_SCHEME_TOP_K = 6
EXPECTED_CHUNK_COUNT = 65
EXPECTED_DIMENSION = 384

EmbedQueryFn = Callable[[str], list[float]]


@dataclass
class RetrievedChunk:
    chunk_id: str
    doc_id: str
    scheme_name: str
    source_url: str
    fetched_at: str
    section: str
    title: str
    text: str
    coverage: Any = None
    similarity: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "scheme_name": self.scheme_name,
            "source_url": self.source_url,
            "fetched_at": self.fetched_at,
            "section": self.section,
            "title": self.title,
            "text": self.text,
            "coverage": self.coverage,
            "similarity": self.similarity,
        }


@dataclass
class RetrievalResult:
    status: str
    question: str
    scheme_status: str
    doc_id: str | None = None
    scheme_name: str | None = None
    section: str | None = None
    chunks: list[RetrievedChunk] = field(default_factory=list)
    primary: RetrievedChunk | None = None
    # Chunks of the sections the question names, primary first. Empty when no section was named.
    facts: list[RetrievedChunk] = field(default_factory=list)
    citation_url: str | None = None
    fetched_at: str | None = None
    reason: str = ""

    @property
    def can_generate(self) -> bool:
        return self.status == "ok" and self.primary is not None

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "question": self.question,
            "scheme_status": self.scheme_status,
            "doc_id": self.doc_id,
            "scheme_name": self.scheme_name,
            "section": self.section,
            "citation_url": self.citation_url,
            "fetched_at": self.fetched_at,
            "reason": self.reason,
            "primary_chunk_id": self.primary.chunk_id if self.primary else None,
            "fact_chunk_ids": [chunk.chunk_id for chunk in self.facts],
            "chunks": [chunk.as_dict() for chunk in self.chunks],
        }


def confirm_manifest(path: Path = MANIFEST_PATH) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Corpus manifest not found: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("embedding_model") != DEFAULT_EMBEDDING_MODEL:
        raise ValueError("Manifest embedding model must be BAAI/bge-small-en-v1.5.")
    if int(payload.get("embedding_dimension") or 0) != EXPECTED_DIMENSION:
        raise ValueError("Manifest embedding dimension must be 384.")
    if payload.get("similarity") != "cosine":
        raise ValueError("Manifest similarity must be cosine.")
    if int(payload.get("chunk_count") or 0) != EXPECTED_CHUNK_COUNT:
        raise ValueError("Manifest chunk count must be 65.")
    return payload


def _chunk_from_record(record: dict[str, Any], similarity: float | None = None) -> RetrievedChunk:
    source_url = require_allowed_url(record["source_url"])
    return RetrievedChunk(
        chunk_id=record["chunk_id"],
        doc_id=record["doc_id"],
        scheme_name=record["scheme_name"],
        source_url=source_url,
        fetched_at=record["fetched_at"],
        section=record["section"],
        title=record.get("title") or record["section"],
        text=record["text"],
        coverage=record.get("coverage"),
        similarity=similarity,
    )


def _dot(left: list[float], right: list[float]) -> float:
    return float(sum(a * b for a, b in zip(left, right, strict=True)))


def _coverage_absent(chunk: RetrievedChunk, question: str) -> bool:
    coverage = chunk.coverage
    if coverage == "absent":
        return True
    if isinstance(coverage, str) and coverage.strip().startswith("{"):
        try:
            coverage = json.loads(coverage)
        except json.JSONDecodeError:
            coverage = chunk.coverage
    if isinstance(coverage, dict):
        lowered = question.lower()
        if "capital gain" in lowered:
            return coverage.get("capital_gains_process") == "absent"
        if "statement" in lowered:
            return coverage.get("statement_process") == "absent"
        return all(value == "absent" for value in coverage.values())
    return "not stated on this page" in (chunk.text or "").lower() and chunk.section in {
        "lock_in",
        "process",
    }


def _fact_payload(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if lines and lines[0].lower().startswith("scheme:"):
        lines = lines[1:]
    return "\n".join(lines)


class HybridRetriever:
    def __init__(
        self,
        *,
        processed_dir: Path = PROCESSED_DIR,
        index_dir: Path = INDEX_DIR,
        manifest_file: Path = MANIFEST_PATH,
        embed_query_fn: EmbedQueryFn | None = None,
    ) -> None:
        self.processed_dir = processed_dir
        self.index_dir = index_dir
        self.manifest_file = manifest_file
        self.embed_query_fn = embed_query_fn or embed_query
        self._chunks_by_id: dict[str, dict[str, Any]] | None = None
        self._query_vector: list[float] | None = None

    def _chunks(self) -> dict[str, dict[str, Any]]:
        if self._chunks_by_id is None:
            records = load_chunks(self.processed_dir)
            self._chunks_by_id = {record["chunk_id"]: record for record in records}
        return self._chunks_by_id

    def _ensure_index(self) -> None:
        confirm_manifest(self.manifest_file)
        if not index_exists(self.index_dir, COLLECTION_NAME):
            raise FileNotFoundError(
                "Chroma index is missing. Run python -m src.ingest.build_index."
            )

    def _embed(self, question: str) -> list[float]:
        if self._query_vector is None:
            self._query_vector = self.embed_query_fn(question)
        return self._query_vector

    def _score_chunk(self, question: str, chunk_id: str) -> float | None:
        collection = get_collection(self.index_dir, COLLECTION_NAME)
        stored = collection.get(ids=[chunk_id], include=["embeddings"])
        embeddings = stored.get("embeddings")
        if embeddings is None or len(embeddings) == 0:
            return None
        return _dot(self._embed(question), [float(value) for value in embeddings[0]])

    def _query_index(
        self,
        question: str,
        *,
        n_results: int,
        where: dict[str, Any] | None = None,
    ) -> list[RetrievedChunk]:
        collection = get_collection(self.index_dir, COLLECTION_NAME)
        kwargs: dict[str, Any] = {
            "query_embeddings": [self._embed(question)],
            "n_results": n_results,
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            kwargs["where"] = where
        raw = collection.query(**kwargs)
        records = self._chunks()
        hits: list[RetrievedChunk] = []
        ids = (raw.get("ids") or [[]])[0]
        distances = (raw.get("distances") or [[]])[0]
        metadatas = (raw.get("metadatas") or [[]])[0]
        documents = (raw.get("documents") or [[]])[0]
        for chunk_id, distance, metadata, document in zip(
            ids, distances, metadatas, documents, strict=True
        ):
            record = records.get(chunk_id) or {
                "chunk_id": chunk_id,
                "doc_id": metadata.get("doc_id"),
                "scheme_name": metadata.get("scheme_name"),
                "source_url": metadata.get("source_url"),
                "fetched_at": metadata.get("fetched_at"),
                "section": metadata.get("section"),
                "title": metadata.get("title"),
                "text": document,
                "coverage": metadata.get("coverage"),
            }
            if not is_allowed_url(record["source_url"]):
                continue
            similarity = 1.0 - float(distance)
            hits.append(_chunk_from_record(record, similarity))
        return hits

    def retrieve(self, question: str) -> RetrievalResult:
        self._query_vector = None
        text = (question or "").strip()
        if not text:
            return RetrievalResult(
                status="weak",
                question=question,
                scheme_status="unnamed",
                reason="Question is empty.",
            )

        self._ensure_index()
        catalog = load_sources()
        scheme = resolve_scheme(text, catalog)
        sections = detect_sections(text)
        section = sections[0] if sections else None

        if scheme.status == "unsupported":
            return RetrievalResult(
                status="unsupported",
                question=text,
                scheme_status=scheme.status,
                section=section,
                reason=scheme.reason,
            )
        if scheme.status == "comparison":
            return RetrievalResult(
                status="comparison",
                question=text,
                scheme_status=scheme.status,
                section=section,
                reason=scheme.reason,
            )

        if scheme.status == "matched" and section:
            return self._retrieve_exact(text, scheme, sections)
        if scheme.status == "matched":
            return self._retrieve_scheme(text, scheme)
        if section:
            return self._retrieve_section_across_schemes(text, section)
        return self._retrieve_open(text)

    def _retrieve_exact(
        self,
        question: str,
        scheme: SchemeResolution,
        sections: tuple[str, ...],
    ) -> RetrievalResult:
        section = sections[0]
        chunk_id = f"{scheme.doc_id}:{section}"
        record = self._chunks().get(chunk_id)
        if record is None:
            return RetrievalResult(
                status="weak",
                question=question,
                scheme_status=scheme.status,
                doc_id=scheme.doc_id,
                scheme_name=scheme.scheme_name,
                section=section,
                reason=f"Chunk {chunk_id} is missing from the corpus.",
            )

        facts = [_chunk_from_record(record, self._score_chunk(question, chunk_id))]
        for extra in sections[1:]:
            extra_id = f"{scheme.doc_id}:{extra}"
            extra_record = self._chunks().get(extra_id)
            if extra_record is not None:
                facts.append(_chunk_from_record(extra_record, self._score_chunk(question, extra_id)))
        # A named fact that is on the page leads, so one absent fact does not hide the others.
        present = [chunk for chunk in facts if not _coverage_absent(chunk, question)]
        if present and present[0] is not facts[0]:
            facts.remove(present[0])
            facts.insert(0, present[0])
        primary = facts[0]
        similarity = primary.similarity

        fact_ids = {chunk.chunk_id for chunk in facts}
        supporting = [
            hit
            for hit in self._query_index(
                question,
                n_results=KNOWN_SCHEME_TOP_K,
                where={"doc_id": scheme.doc_id},
            )
            if hit.chunk_id not in fact_ids and hit.doc_id == scheme.doc_id
        ]
        chunks = [*facts, *supporting][: max(KNOWN_SCHEME_TOP_K, len(facts))]
        if _coverage_absent(primary, question):
            return RetrievalResult(
                status="absent",
                question=question,
                scheme_status=scheme.status,
                doc_id=scheme.doc_id,
                scheme_name=scheme.scheme_name,
                section=primary.section,
                chunks=chunks,
                primary=primary,
                facts=facts,
                citation_url=primary.source_url,
                fetched_at=primary.fetched_at,
                reason="The asked fact is not stated on the scheme page.",
            )
        if (
            similarity is not None
            and similarity < SCHEME_NAMED_FLOOR
            and not chunk_contains_section_label(primary.text, primary.section)
        ):
            return RetrievalResult(
                status="weak",
                question=question,
                scheme_status=scheme.status,
                doc_id=scheme.doc_id,
                scheme_name=scheme.scheme_name,
                section=primary.section,
                chunks=chunks,
                primary=primary,
                facts=facts,
                citation_url=primary.source_url,
                fetched_at=primary.fetched_at,
                reason="The matched section chunk is below the similarity floor.",
            )
        return RetrievalResult(
            status="ok",
            question=question,
            scheme_status=scheme.status,
            doc_id=scheme.doc_id,
            scheme_name=scheme.scheme_name,
            section=primary.section,
            chunks=chunks,
            primary=primary,
            facts=facts,
            citation_url=primary.source_url,
            fetched_at=primary.fetched_at,
            reason="Loaded the scheme section chunks by chunk_id.",
        )

    def _retrieve_scheme(self, question: str, scheme: SchemeResolution) -> RetrievalResult:
        hits = [
            hit
            for hit in self._query_index(
                question,
                n_results=KNOWN_SCHEME_TOP_K,
                where={"doc_id": scheme.doc_id},
            )
            if hit.doc_id == scheme.doc_id
            and (hit.similarity or 0) >= SCHEME_NAMED_FLOOR
        ]
        if not hits:
            return RetrievalResult(
                status="weak",
                question=question,
                scheme_status=scheme.status,
                doc_id=scheme.doc_id,
                scheme_name=scheme.scheme_name,
                reason="No scheme chunk met the similarity floor.",
            )
        primary = hits[0]
        status = "absent" if _coverage_absent(primary, question) else "ok"
        return RetrievalResult(
            status=status,
            question=question,
            scheme_status=scheme.status,
            doc_id=scheme.doc_id,
            scheme_name=scheme.scheme_name,
            section=primary.section,
            chunks=hits,
            primary=primary,
            citation_url=primary.source_url,
            fetched_at=primary.fetched_at,
            reason="Ranked chunks inside the resolved scheme.",
        )

    def _retrieve_section_across_schemes(self, question: str, section: str) -> RetrievalResult:
        catalog = load_sources()
        chunks: list[RetrievedChunk] = []
        for doc_id in catalog.doc_ids:
            record = self._chunks().get(f"{doc_id}:{section}")
            if record is None:
                continue
            similarity = self._score_chunk(question, record["chunk_id"])
            if similarity is not None and similarity < SCHEME_UNNAMED_FLOOR:
                continue
            chunks.append(_chunk_from_record(record, similarity))
        chunks.sort(key=lambda item: item.similarity or 0, reverse=True)
        if not chunks:
            return RetrievalResult(
                status="weak",
                question=question,
                scheme_status="unnamed",
                section=section,
                reason="No section chunk met the unnamed-scheme similarity floor.",
            )
        return RetrievalResult(
            status="scheme_unclear",
            question=question,
            scheme_status="unnamed",
            section=section,
            chunks=chunks,
            primary=None,
            reason="No scheme was named, so retrieval keeps the matching section across schemes.",
        )

    def _retrieve_open(self, question: str) -> RetrievalResult:
        hits = [
            hit
            for hit in self._query_index(question, n_results=CROSS_SCHEME_TOP_K)
            if (hit.similarity or 0) >= SCHEME_UNNAMED_FLOOR
        ]
        if not hits:
            return RetrievalResult(
                status="weak",
                question=question,
                scheme_status="unnamed",
                reason="No chunk met the unnamed-scheme similarity floor.",
            )
        doc_ids = {hit.doc_id for hit in hits}
        sections = {hit.section for hit in hits}
        payloads = {_fact_payload(hit.text) for hit in hits}
        if len(doc_ids) == 1 and len(sections) == 1 and len(payloads) == 1:
            primary = hits[0]
            status = "absent" if _coverage_absent(primary, question) else "ok"
            return RetrievalResult(
                status=status,
                question=question,
                scheme_status="unnamed",
                doc_id=primary.doc_id,
                scheme_name=primary.scheme_name,
                section=primary.section,
                chunks=hits,
                primary=primary,
                citation_url=primary.source_url,
                fetched_at=primary.fetched_at,
                reason="Top chunks agreed on one scheme and one fact.",
            )
        return RetrievalResult(
            status="scheme_unclear",
            question=question,
            scheme_status="unnamed",
            chunks=hits,
            reason="No scheme was named and the top chunks do not agree on one scheme.",
        )


def retrieve(question: str, retriever: HybridRetriever | None = None) -> RetrievalResult:
    return (retriever or HybridRetriever()).retrieve(question)
