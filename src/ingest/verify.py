"""Refresh gate: decide whether a freshly ingested corpus is safe to publish.

Run after `python -m src.ingest.run_all`. Exits non-zero when any check fails, so the
daily workflow commits nothing and the last good corpus stays in place.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

from src.ingest.build_index import COLLECTION_NAME, get_collection
from src.ingest.chunk import load_chunks
from src.ingest.documents import load_processed_documents, processed_document_path
from src.ingest.extract import REQUIRED_FACT_KEYS
from src.ingest.paths import FETCH_STATUS_PATH, INDEX_DIR, MANIFEST_PATH, PROCESSED_DIR
from src.sources import SourceCatalog, is_allowed_url, load_sources

SECTIONS_PER_SCHEME = 13
SMOKE_CASES: tuple[tuple[str, str | None, str | None], ...] = (
    # (question, expected primary chunk_id, expected retrieval status)
    ("What is the exit load of HDFC Large Cap Fund Direct Growth?", "hdfc-large-cap:exit_load", "ok"),
    ("What is the expense ratio of HDFC Mid Cap Fund Direct Growth?", "hdfc-mid-cap:expense_ratio", "ok"),
    (
        "What is the minimum SIP amount for HDFC Small Cap Fund Direct Growth?",
        "hdfc-small-cap:minimum_investment",
        "ok",
    ),
    ("What is the ISIN of HDFC Mid Cap Fund Direct Growth?", "hdfc-mid-cap:identity", None),
    ("What is the lock-in period of HDFC Large Cap Fund?", "hdfc-large-cap:lock_in", None),
    ("How do I download statements for HDFC Mid Cap Fund?", "hdfc-mid-cap:process", None),
    ("What is the exit load of SBI Large Cap Fund?", None, "unsupported"),
)
MAX_DIFF_VALUE_CHARS = 80


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


@dataclass
class GateReport:
    checks: list[Check] = field(default_factory=list)
    fact_changes: dict[str, list[str]] = field(default_factory=dict)
    baseline: bool = False

    @property
    def passed(self) -> bool:
        return all(check.ok for check in self.checks)

    def to_markdown(self) -> str:
        verdict = "PASSED. Safe to publish." if self.passed else "FAILED. Nothing will be published."
        lines = [f"## Refresh gate: {verdict}", "", "| Check | Result | Detail |", "|---|---|---|"]
        for check in self.checks:
            mark = "pass" if check.ok else "**FAIL**"
            detail = check.detail.replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {check.name} | {mark} | {detail} |")
        lines.extend(["", "### Fact changes since the previous corpus", ""])
        if not self.baseline:
            lines.append("No previous corpus was provided, so changes were not compared.")
        elif not self.fact_changes:
            lines.append("No fact values changed.")
        else:
            for doc_id, changes in self.fact_changes.items():
                lines.append(f"- **{doc_id}**")
                lines.extend(f"  - {change}" for change in changes)
        return "\n".join(lines) + "\n"


class GateFailure(Exception):
    """A refresh-gate check found a problem."""


def _run(name: str, fn: Callable[[], str]) -> Check:
    try:
        return Check(name, True, fn())
    except GateFailure as exc:
        return Check(name, False, str(exc))
    except Exception as exc:
        return Check(name, False, f"{type(exc).__name__}: {exc}")


def _fail_if(problems: list[str]) -> None:
    if problems:
        shown = "; ".join(problems[:5])
        more = f" (+{len(problems) - 5} more)" if len(problems) > 5 else ""
        raise GateFailure(shown + more)


def _short(value: Any) -> str:
    text = str(value)
    return text if len(text) <= MAX_DIFF_VALUE_CHARS else text[: MAX_DIFF_VALUE_CHARS - 1] + "…"


def check_fetch_status(catalog: SourceCatalog, status_file: Path) -> str:
    if not status_file.is_file():
        raise GateFailure(f"{status_file.name} not found; the pages were not fetched in this run.")
    status = json.loads(status_file.read_text(encoding="utf-8"))
    results = status.get("results") or []
    problems = []
    if status.get("status") != "success":
        problems.append(f"fetch status is {status.get('status')!r}")
    fetched_ids = {item.get("doc_id") for item in results}
    problems.extend(f"{doc_id} was not fetched" for doc_id in catalog.doc_ids if doc_id not in fetched_ids)
    for item in results:
        if not item.get("ok") or item.get("http_status") != 200:
            problems.append(f"{item.get('doc_id')}: HTTP {item.get('http_status')} {item.get('error') or ''}".strip())
    _fail_if(problems)
    return f"All {len(results)} pages returned HTTP 200."


def check_corpus_shape(
    catalog: SourceCatalog,
    documents: list[dict[str, Any]],
    chunks: list[dict[str, Any]],
) -> str:
    problems = []
    doc_ids = [document["doc_id"] for document in documents]
    problems.extend(f"processed document missing for {doc_id}" for doc_id in catalog.doc_ids if doc_id not in doc_ids)
    expected_total = len(catalog.doc_ids) * SECTIONS_PER_SCHEME
    if len(chunks) != expected_total:
        problems.append(f"{len(chunks)} chunks, expected {expected_total}")
    chunk_ids = [chunk["chunk_id"] for chunk in chunks]
    if len(set(chunk_ids)) != len(chunk_ids):
        problems.append("duplicate chunk ids")
    fetched_by_doc = {document["doc_id"]: document.get("fetched_at") for document in documents}
    for doc_id in catalog.doc_ids:
        doc_chunks = [chunk for chunk in chunks if chunk["doc_id"] == doc_id]
        if len(doc_chunks) != SECTIONS_PER_SCHEME:
            problems.append(f"{doc_id} has {len(doc_chunks)} chunks, expected {SECTIONS_PER_SCHEME}")
        stale = [chunk["chunk_id"] for chunk in doc_chunks if chunk.get("fetched_at") != fetched_by_doc.get(doc_id)]
        if stale:
            problems.append(f"{doc_id} chunks do not match its processed fetch date (stale chunks.json)")
    _fail_if(problems)
    return f"{len(documents)} documents, {len(chunks)} chunks, {SECTIONS_PER_SCHEME} per scheme."


def check_allow_list(
    catalog: SourceCatalog,
    documents: list[dict[str, Any]],
    chunks: list[dict[str, Any]],
    manifest: dict[str, Any],
    index_metadatas: list[dict[str, Any]],
) -> str:
    urls: list[tuple[str, str]] = []
    urls.extend((f"document {d['doc_id']}", d.get("source_url", "")) for d in documents)
    urls.extend((f"chunk {c['chunk_id']}", c.get("source_url", "")) for c in chunks)
    urls.extend(("manifest urls", url) for url in manifest.get("urls") or [])
    urls.extend((f"manifest source {s.get('doc_id')}", s.get("source_url", "")) for s in manifest.get("sources") or [])
    urls.extend((f"index {m.get('chunk_id')}", m.get("source_url", "")) for m in index_metadatas)
    problems = [f"{where}: {url!r}" for where, url in urls if not is_allowed_url(url, catalog)]
    if tuple(manifest.get("urls") or ()) != catalog.urls:
        problems.append("manifest urls do not match config/sources.json")
    _fail_if(problems)
    return f"{len(urls)} URLs checked; all are in config/sources.json."


def check_embedding_settings(manifest: dict[str, Any], manifest_file: Path) -> str:
    from src.query.retrieve import confirm_manifest

    problems = []
    if manifest.get("status") != "success":
        problems.append(f"manifest status is {manifest.get('status')!r}")
    if manifest.get("embedding_normalized") is not True:
        problems.append("embeddings are not marked normalized")
    _fail_if(problems)
    confirm_manifest(manifest_file)
    return f"{manifest['embedding_model']}, dimension {manifest['embedding_dimension']}, cosine, normalized."


def check_index_matches_chunks(chunks: list[dict[str, Any]], stored: dict[str, Any]) -> str:
    ids = list(stored.get("ids") or [])
    documents = list(stored.get("documents") or [])
    by_id = {chunk["chunk_id"]: chunk for chunk in chunks}
    problems = []
    if set(ids) != set(by_id):
        problems.append(f"index has {len(ids)} ids that do not match the {len(by_id)} chunk ids")
    for chunk_id, text in zip(ids, documents, strict=True):
        chunk = by_id.get(chunk_id)
        if chunk is not None and chunk["text"] != text:
            problems.append(f"{chunk_id} text in the index differs from chunks.json")
    _fail_if(problems)
    return f"Index holds the same {len(ids)} chunks as chunks.json."


def compare_with_previous(
    catalog: SourceCatalog,
    documents: list[dict[str, Any]],
    previous_processed: Path,
) -> tuple[list[str], dict[str, list[str]]]:
    """Return (coverage regressions, changed fact values) against the previous corpus."""
    current = {document["doc_id"]: document for document in documents}
    regressions: list[str] = []
    changes: dict[str, list[str]] = {}
    for doc_id in catalog.doc_ids:
        path = processed_document_path(doc_id, previous_processed)
        if not path.is_file() or doc_id not in current:
            continue
        before = json.loads(path.read_text(encoding="utf-8"))
        after = current[doc_id]
        old_cov = before.get("coverage") or {}
        new_cov = after.get("coverage") or {}
        for key in REQUIRED_FACT_KEYS:
            if old_cov.get(key) == "present" and new_cov.get(key) != "present":
                regressions.append(f"{doc_id}: {key} was present, now {new_cov.get(key, 'missing')}")
        old_facts = before.get("facts") or {}
        new_facts = after.get("facts") or {}
        diff = [
            f"{key}: {_short(old_facts.get(key, '—'))} → {_short(new_facts.get(key, '—'))}"
            for key in sorted(set(old_facts) | set(new_facts))
            if old_facts.get(key) != new_facts.get(key)
        ]
        if diff:
            changes[doc_id] = diff
    return regressions, changes


def check_retrieval_smoke(retriever, catalog: SourceCatalog) -> str:
    problems = []
    for question, expected_chunk, expected_status in SMOKE_CASES:
        result = retriever.retrieve(question)
        primary = result.primary.chunk_id if result.primary else None
        if expected_chunk is not None and primary != expected_chunk:
            problems.append(f"{question!r} → {primary}, expected {expected_chunk}")
        if expected_status is not None and result.status != expected_status:
            problems.append(f"{question!r} → status {result.status}, expected {expected_status}")
        if result.citation_url and not is_allowed_url(result.citation_url, catalog):
            problems.append(f"{question!r} cited {result.citation_url}")
    _fail_if(problems)
    return f"{len(SMOKE_CASES)} retrieval questions returned their expected chunks."


def check_freshness(documents: list[dict[str, Any]], manifest: dict[str, Any], today: date) -> str:
    expected = today.isoformat()
    problems = []
    if manifest.get("fetched_at") != expected:
        problems.append(f"manifest fetched_at is {manifest.get('fetched_at')}, expected {expected}")
    problems.extend(
        f"{document['doc_id']} fetched_at is {document.get('fetched_at')}"
        for document in documents
        if document.get("fetched_at") != expected
    )
    _fail_if(problems)
    return f"All snapshots are dated {expected}."


def verify_corpus(
    *,
    previous_dir: Path | None = None,
    today: date | None = None,
    catalog: SourceCatalog | None = None,
    processed_dir: Path = PROCESSED_DIR,
    index_dir: Path = INDEX_DIR,
    manifest_file: Path = MANIFEST_PATH,
    fetch_status_file: Path = FETCH_STATUS_PATH,
    smoke: bool = True,
    retriever=None,
) -> GateReport:
    catalog = catalog or load_sources()
    today = today or datetime.now(timezone.utc).date()
    report = GateReport()

    documents = load_processed_documents(catalog=catalog, processed_dir=processed_dir)
    chunks = load_chunks(processed_dir) if (processed_dir / "chunks.json").is_file() else []
    manifest: dict[str, Any] = {}
    if manifest_file.is_file():
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    stored: dict[str, Any] = {}
    index_error: str | None = None
    try:
        stored = get_collection(index_dir, COLLECTION_NAME).get(include=["documents", "metadatas"])
    except Exception as exc:
        index_error = f"Index could not be opened: {exc}"

    def require_manifest() -> None:
        if not manifest:
            raise GateFailure(f"{manifest_file.name} not found.")

    def require_index() -> None:
        if index_error:
            raise GateFailure(index_error)

    def allow_list() -> str:
        require_manifest()
        require_index()
        metadatas = list(stored.get("metadatas") or [])
        return check_allow_list(catalog, documents, chunks, manifest, metadatas)

    def embedding_settings() -> str:
        require_manifest()
        return check_embedding_settings(manifest, manifest_file)

    def index_matches_chunks() -> str:
        require_index()
        return check_index_matches_chunks(chunks, stored)

    def retrieval_smoke() -> str:
        require_manifest()
        require_index()
        from src.query.retrieve import HybridRetriever

        active = retriever or HybridRetriever(
            processed_dir=processed_dir,
            index_dir=index_dir,
            manifest_file=manifest_file,
        )
        return check_retrieval_smoke(active, catalog)

    def freshness() -> str:
        require_manifest()
        return check_freshness(documents, manifest, today)

    report.checks.append(_run("Fetch status", lambda: check_fetch_status(catalog, fetch_status_file)))
    report.checks.append(_run("Corpus shape", lambda: check_corpus_shape(catalog, documents, chunks)))
    report.checks.append(_run("Allow-list", allow_list))
    report.checks.append(_run("Embedding settings", embedding_settings))
    report.checks.append(_run("Index matches chunks", index_matches_chunks))

    previous_processed = previous_dir / "processed" if previous_dir else None
    if previous_processed and previous_processed.is_dir():
        report.baseline = True
        regressions, report.fact_changes = compare_with_previous(catalog, documents, previous_processed)

        def coverage_regression() -> str:
            _fail_if(regressions)
            return "No required fact went from present to absent."

        report.checks.append(_run("Coverage regression", coverage_regression))
    else:
        report.checks.append(Check("Coverage regression", True, "Skipped: no previous corpus to compare."))

    if smoke:
        report.checks.append(_run("Retrieval smoke test", retrieval_smoke))
    report.checks.append(_run("Freshness", freshness))
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--previous",
        type=Path,
        help="Folder holding the last published corpus (processed/ and manifest.json) for comparison.",
    )
    parser.add_argument("--today", type=date.fromisoformat, help="Expected fetch date (YYYY-MM-DD). Defaults to today in UTC.")
    parser.add_argument("--skip-smoke", action="store_true", help="Skip the retrieval smoke test.")
    args = parser.parse_args(argv)

    report = verify_corpus(previous_dir=args.previous, today=args.today, smoke=not args.skip_smoke)
    markdown = report.to_markdown()
    sys.stdout.buffer.write(markdown.encode("utf-8"))
    sys.stdout.flush()
    summary_path = os.getenv("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(markdown)
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
