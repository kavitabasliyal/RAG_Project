"""Phase 2 checks for hybrid retrieval over the section-chunk index."""

import pytest

from src.ingest.build_index import index_exists
from src.ingest.embed import QUERY_PREFIX, query_text_for_embedding
from src.query.retrieve import HybridRetriever, retrieve
from src.sources import FROZEN_URLS
from tests.corpus import fact

pytestmark = pytest.mark.skipif(not index_exists(), reason="Phase 1 Chroma index is missing")


def test_query_embedding_still_uses_bge_prefix():
    question = "What is the exit load of HDFC Large Cap Fund Direct Growth?"
    assert query_text_for_embedding(question).startswith(QUERY_PREFIX)


def test_large_cap_exit_load_returns_matching_section_chunk():
    result = retrieve("What is the exit load of HDFC Large Cap Fund Direct Growth?")
    assert result.status == "ok"
    assert result.primary is not None
    assert result.primary.chunk_id == "hdfc-large-cap:exit_load"
    assert result.citation_url in FROZEN_URLS
    assert result.fetched_at
    assert all(chunk.doc_id == "hdfc-large-cap" for chunk in result.chunks)
    assert all(chunk.source_url in FROZEN_URLS for chunk in result.chunks)


def test_mid_cap_expense_ratio_stays_on_mid_cap():
    result = retrieve("What is the expense ratio of HDFC Mid Cap Fund Direct Growth?")
    assert result.primary is not None
    assert result.primary.chunk_id == "hdfc-mid-cap:expense_ratio"
    assert f"Expense ratio: {fact('hdfc-mid-cap', 'expense_ratio')}" in result.primary.text


def test_small_cap_minimum_sip_returns_minimum_investment():
    result = retrieve("What is the minimum SIP amount for HDFC Small Cap Fund Direct Growth?")
    assert result.primary is not None
    assert result.primary.chunk_id == "hdfc-small-cap:minimum_investment"


def test_isin_question_returns_identity_chunk():
    result = retrieve("What is the ISIN of HDFC Mid Cap Fund Direct Growth?")
    assert result.primary is not None
    assert result.primary.chunk_id == "hdfc-mid-cap:identity"
    assert f"ISIN: {fact('hdfc-mid-cap', 'isin')}" in result.primary.text


def test_lock_in_returns_absent_coverage():
    result = retrieve("What is the lock-in period of HDFC Large Cap Fund?")
    assert result.status == "absent"
    assert result.primary is not None
    assert result.primary.chunk_id == "hdfc-large-cap:lock_in"
    assert result.primary.coverage == "absent"
    assert result.can_generate is False


def test_statement_process_returns_absent_coverage():
    result = retrieve("How do I download statements for HDFC Mid Cap Fund?")
    assert result.status == "absent"
    assert result.primary is not None
    assert result.primary.chunk_id == "hdfc-mid-cap:process"


def test_unsupported_scheme_does_not_return_hdfc_chunks():
    result = retrieve("What is the exit load of SBI Large Cap Fund?")
    assert result.status == "unsupported"
    assert result.chunks == []
    assert result.primary is None


def test_unnamed_minimum_sip_keeps_all_scheme_chunks():
    result = retrieve("What is the minimum SIP amount?")
    assert result.status == "scheme_unclear"
    assert result.primary is None
    assert {chunk.chunk_id for chunk in result.chunks} == {
        "hdfc-mid-cap:minimum_investment",
        "hdfc-small-cap:minimum_investment",
        "hdfc-large-cap:minimum_investment",
        "hdfc-silver-etf-fof:minimum_investment",
        "hdfc-multi-cap:minimum_investment",
    }


def test_retriever_uses_injected_query_embeddings():
    calls: list[str] = []

    def fake_embed(question: str) -> list[float]:
        calls.append(question)
        return [0.0] * 384

    retriever = HybridRetriever(embed_query_fn=fake_embed)
    result = retriever.retrieve("What is the benchmark of HDFC Silver ETF FoF Direct Growth?")
    assert calls == ["What is the benchmark of HDFC Silver ETF FoF Direct Growth?"]
    assert result.primary is not None
    assert result.primary.chunk_id == "hdfc-silver-etf-fof:benchmark"
