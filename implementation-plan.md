# Implementation Plan: Mutual Fund FAQ Assistant

This plan turns `problemStatement.md` and `architecture.md` into a phase-wise build sequence. Each phase has a goal, tasks, outputs, and exit criteria. Later phases start only after the previous phase meets its exit criteria.

**Selected AMC:** HDFC Mutual Fund  
**Corpus:** the five scheme URLs listed in the problem statement  
**Approach:** lightweight RAG with guardrails, citation, and refusal handling

---

## 1. Planning Rules

1. Build the closed corpus and retrieval path before the UI.
2. Route every question before generation.
3. Use only the five URLs already provided. Do not add new source URLs.
4. Fail closed when a fact is missing, retrieval is weak, or validation fails.
5. Keep the product facts-only: no advice, no fund ranking, no return calculation.
6. Do not collect PAN, Aadhaar, account numbers, OTPs, email addresses, or phone numbers.
7. Treat `architecture.md` as the build spec for corpus, routing, answer contract, API, and UI.

### 1.1 Allowed URLs

| Scheme | URL |
|---|---|
| HDFC Mid Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth |
| HDFC Small Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth |
| HDFC Large Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth |
| HDFC Silver ETF FoF Direct Growth | https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth |
| HDFC Multi Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-multi-cap-fund-direct-growth |

### 1.2 Phase Overview

| Phase | Name | Outcome |
|---|---|---|
| 0 | Project foundation | Repo skeleton, config allow-list, and local environment |
| 1 | Corpus ingestion | Five pages fetched, extracted, chunked, embedded, and indexed |
| 2 | Retrieval and scheme resolution | Scheme-filtered, section-aware retrieval of grounded chunks, with Groq `openai/gpt-oss-120b` as the LLM |
| 3 | Guardrails and routing | PII, advisory, comparison, performance, and factual routes |
| 4 | Answer generation and validation | Contract-compliant answers, refusals, and fallbacks |
| 5 | Query API | `POST /api/ask` and `GET /api/health` |
| 6 | Minimal UI | Stitch-designed single page: welcome message, three examples, route-aware answer card, disclaimer |
| 7 | Daily data refresh scheduler | GitHub Actions job that re-fetches the five Groww pages every day, reruns the full ingestion pipeline, and publishes the snapshot only if it passes validation |
| 8 | Testing and compliance | Automated checks for retrieval, routing, citation, refusal, and the refresh gate |
| 9 | Documentation and delivery | README, known limitations, and final success review |

```mermaid
flowchart LR
    P0[Phase 0 Foundation] --> P1[Phase 1 Ingestion]
    P1 --> P2[Phase 2 Retrieval]
    P2 --> P3[Phase 3 Guardrails]
    P3 --> P4[Phase 4 Answers]
    P4 --> P5[Phase 5 API]
    P5 --> P6[Phase 6 UI]
    P6 --> P7[Phase 7 Scheduler]
    P7 --> P8[Phase 8 Testing]
    P8 --> P9[Phase 9 Delivery]
```

---

## 2. Phase 0: Project Foundation

**Goal:** Create a runnable project skeleton and freeze the corpus allow-list.

**Depends on:** `problemStatement.md`, `architecture.md`

### Tasks

1. Create the folder structure from `architecture.md`:
   - `config/`
   - `data/raw/`, `data/processed/`, `data/index/`
   - `src/ingest/`, `src/query/`, `src/api/`, `src/ui/`
   - `tests/`
2. Add `requirements.txt` for the lightweight stack: Python, FastAPI, local embeddings, Chroma or FAISS, and the UI choice.
3. Add `.env.example` for optional model keys. Do not commit secrets.
4. Write `config/sources.json` with HDFC Mutual Fund and the five allowed URLs only.
5. Add a source-loader that rejects any URL not in `config/sources.json`.
6. Add a short local setup note so later phases can run ingest and tests.

### Outputs

- Project skeleton
- `config/sources.json`
- `requirements.txt`
- `.env.example`

### Exit Criteria

- The allow-list contains exactly the five provided URLs.
- A non-allow-listed URL is rejected by the source loader.
- The project can install dependencies and import the source modules.

### Requirement Mapping

- One AMC selected and documented
- Five listed HDFC schemes covered
- Corpus boundary frozen before any fetch

---

## 3. Phase 1: Corpus Ingestion

**Goal:** Build the offline RAG corpus from the five allowed pages.

**Depends on:** Phase 0

### Tasks

1. Implement `src/ingest/fetch.py`:
   - Fetch only allow-listed URLs
   - Save raw HTML under `data/raw/`
   - Record HTTP status and `fetched_at`
   - Keep the previous snapshot if a fetch fails and mark the run partial
2. Implement `src/ingest/extract.py`:
   - Convert HTML to structured scheme facts
   - Keep scheme facts: expense ratio, exit load, minimum SIP, lock-in, riskometer, benchmark, and any process or factsheet text on the page
   - Drop navigation, ads, and login chrome
   - Do not follow links found on the page
   - Record coverage as `present` or `absent` for the required facts
3. Write one processed document per scheme under `data/processed/` with `doc_id`, `scheme_name`, `source_url`, `fetched_at`, `facts`, `sections`, `coverage`, and `content`. Write `data/processed/corpus.json` as the catalog of those five records.
4. Implement `src/ingest/chunk.py` from the processed records. Use the section-per-chunk strategy in Section 3.1. Copy `source_url` and `fetched_at` onto every chunk.
5. Implement `src/ingest/embed.py` and `src/ingest/build_index.py` using the BGE embedding setup in Section 3.2:
   - Embed chunks with the local `BAAI/bge-small-en-v1.5` model
   - Store vectors and metadata in Chroma or FAISS
   - Write `data/manifest.json` with URLs, fetch dates, chunk counts, embedding model, and status
6. Use each processed document’s `coverage` flags and `eval/fact-coverage.md` to record which required facts are present. Current snapshots show expense ratio, exit load, minimum SIP, riskometer, and benchmark present on all five schemes. Lock-in, statement process, and capital-gains process are absent on all five pages.

### 3.1 Chunking strategy

Chunk from `data/processed/`, not from raw HTML, concatenated `content`, or source URL strings. `data/processed/corpus.json` already marks chunking as pending and says to use processed facts and sections.

Each of the five processed scheme files stores the same 13 labeled sections. Every current section is short: 55 to 286 characters. Concatenated `content` is about 1,400 to 1,500 characters, so fixed 400 to 600 character windows would split a label from its value.

Use **one retrieval chunk per processed section**.

| Section | Facts kept together | Retrieval use |
|---|---|---|
| `identity` | Scheme name, fund house, category, plan, option, ISIN, scheme code | Scheme lookup |
| `expense_ratio` | Expense ratio and expense-ratio note | Expense-ratio questions |
| `exit_load` | Exit load | Exit-load questions |
| `minimum_investment` | Minimum SIP, lumpsum, additional investment, and withdrawal | Minimum-amount questions |
| `lock_in` | Lock-in, including `not stated on this page` | Fail closed when absent |
| `riskometer` | Riskometer | Riskometer questions |
| `benchmark` | Benchmark | Benchmark questions |
| `investment_objective` | Investment objective | Scheme-purpose questions |
| `tax_and_stamp_duty` | Stamp duty and tax implication | Tax text; not a return calculation |
| `registrar` | Registrar | Registrar questions |
| `snapshot` | Launch date, AUM, NAV, and NAV date | Snapshot values only |
| `process` | Statement and capital-gains process, including absent text | Fail closed when absent |
| `performance_reference` | Matching scheme-page note | Performance route; no return figures |

Chunking rules:

1. Read `data/processed/<doc_id>.json` for each of the five schemes.
2. Emit one chunk per `sections[]` item and keep that section’s `text` unchanged.
3. Keep the scheme name on every chunk. Each processed section already starts with `Scheme: ...`.
4. Do not split a current section into overlapping windows. All current sections are below 300 characters.
5. Do not merge sections into one document-level chunk.
6. Do not chunk `source_url` as text. Store the URL only in chunk metadata.
7. Keep absent-fact sections. A chunk that says lock-in or statement process is `not stated on this page` lets later retrieval return unavailable instead of guessing.
8. Copy the matching `coverage` flag when the section maps to a required fact.
9. If a later snapshot produces a section longer than 600 characters, split only that section on labeled lines and repeat the scheme name on each part.

Every chunk stores:

- `chunk_id` as `<doc_id>:<section>`
- `doc_id`
- `scheme_name`
- `source_url`
- `fetched_at`
- `section`
- `title`
- `text`
- `coverage` when the section maps to a required fact

Expected corpus size from the current snapshots: 5 schemes × 13 sections = 65 chunks.

### 3.2 Embedding model

Use the local BGE model **`BAAI/bge-small-en-v1.5`** for every chunk and every question.

This corpus has 65 short section chunks, each 55 to 286 characters. BGE-small stays local, fits the lightweight stack, and is strong enough for labeled mutual-fund facts.

Embedding rules:

1. Load the model through `sentence-transformers`.
2. Set `EMBEDDING_MODEL=BAAI/bge-small-en-v1.5` for ingest and query.
3. Embed chunk `text` as passages. Do not embed `source_url` strings.
4. Normalize embeddings and use cosine similarity in the vector store.
5. For retrieval questions, prefix the query with `Represent this sentence for searching relevant passages: `.
6. Use the same model, dimension, and normalization at ingest and query time.
7. Record the model name in `data/manifest.json`.
8. Keep scheme filtering by `doc_id`. Several schemes share similar wording, so embeddings alone are not enough.

### Outputs

- Raw HTML snapshots
- Processed documents with `facts`, `sections`, `coverage`, and `content`
- `data/processed/corpus.json`
- Section chunks, 13 per scheme from the current snapshots
- Vector index built from `BAAI/bge-small-en-v1.5` embeddings
- `data/manifest.json`
- Fact-coverage notes for the five schemes

### Exit Criteria

- All five allow-listed URLs have a successful snapshot, or any failure is recorded as partial.
- Every document and chunk stores one of the five source URLs.
- Each current scheme produces 13 section chunks, or a recorded gap if a section is missing.
- No chunk is built from raw HTML or from a source URL string.
- Chunks and later queries are embedded with `BAAI/bge-small-en-v1.5`.
- The index can be rebuilt from the allow-list without fetching any other URL.
- Coverage notes show whether expense ratio, exit load, SIP minimum, riskometer, and benchmark appear on each page. Absent lock-in and process facts stay recorded as absent.

### Requirement Mapping

- Curated corpus for the five schemes
- Source URL stored for later citation
- `fetched_at` available for `Last updated from sources: <date>`

---

## 4. Phase 2: Retrieval and Scheme Resolution

**Goal:** Return the right scheme section chunks for a factual question, using the Phase 1 corpus and embeddings, and call Groq only with that retrieved evidence.

**Depends on:** Phase 1

Phase 1 already stored the retrieval corpus. Phase 2 reads those artifacts. It does not rebuild chunks or re-embed unless the index is missing.

| Artifact | What retrieval uses |
|---|---|
| `data/processed/chunks.json` | 65 section chunks, 13 per scheme |
| `data/index/` Chroma collection `scheme_chunks` | 65 normalized `BAAI/bge-small-en-v1.5` vectors, dimension 384, cosine space |
| Chunk / vector metadata | `chunk_id`, `doc_id`, `scheme_name`, `source_url`, `fetched_at`, `section`, `title`, and `coverage` when the section maps to a required fact |
| `data/manifest.json` | Confirms model, dimension, cosine similarity, chunk count, and fetch date |

Each current `chunk_id` is `<doc_id>:<section>`. Every chunk text starts with `Scheme: <full scheme name>`. Query the Chroma collection with the precomputed BGE query vector. The collection was built with `embedding_function=None`, so retrieval must pass `query_embeddings` from `embed_query()`.

### 4.1 What the current chunks and embeddings imply

The five schemes share the same 13 section labels. Several payloads are identical or nearly identical across schemes:

| Section | Current corpus pattern | Retrieval consequence |
|---|---|---|
| `expense_ratio` | Different rates: 0.73%, 0.78%, 1.0%, 0.22%, 0.94% | Scheme filter is required so the wrong rate is never returned |
| `exit_load` | Four equity schemes say 1% within 1 year; silver says 1% within 15 days | Unfiltered search ranks the named scheme only slightly above the others |
| `minimum_investment` | All five schemes use ₹100 for SIP, lumpsum, additional investment, and withdrawal | A correct section hit can still belong to the wrong scheme |
| `riskometer` | All five schemes are Very High | Same wrong-scheme risk as minimum investment |
| `lock_in` | All five chunks say `not stated on this page`, coverage `absent` | Retrieve the matching lock-in chunk, then fail closed |
| `process` | All five chunks say statement and capital-gains process are not stated | Retrieve the matching process chunk, then fail closed |
| `benchmark`, `identity`, `investment_objective`, `snapshot` | Values differ by scheme | Scheme filter plus section match |
| `tax_and_stamp_duty` | Equity tax text differs from silver FoF tax text | Scheme filter is required |

Measured BGE cosine behavior on the current index:

- A named-scheme fact question usually scores about 0.80 to 0.92 on the matching chunk.
- The same-section chunk from another scheme often sits within 0.01 to 0.03 of that score. Example: large-cap exit load 0.8701, multi-cap exit load 0.8692.
- Because every chunk repeats the scheme name, other sections of the named scheme often score about 0.75 to 0.83 even when they do not contain the asked fact.
- A question with no scheme name scores lower, about 0.55 to 0.75, even when the section is correct.
- Vector rank alone misses some labeled facts. “What is the ISIN of HDFC Mid Cap Fund Direct Growth?” ranks `identity` 8th inside that scheme. “What is the tax implication of HDFC Silver ETF FoF?” ranks `tax_and_stamp_duty` 2nd.
- “What is the exit load of SBI Large Cap Fund?” still retrieves HDFC large-cap exit-load chunks. Scheme resolution must reject unsupported names before vector search.

Use hybrid retrieval: resolve the scheme, detect the fact section, then use embeddings to confirm or rank inside that candidate set.

### 4.2 Retrieval strategy

Run retrieval in this order.

1. **Resolve the scheme** from names and aliases before searching.
2. **Detect the fact section** from question cues when the asked fact maps to one of the 13 sections.
3. **Fetch by metadata** when both `doc_id` and `section` are known. The primary chunk is `chunk_id = <doc_id>:<section>`.
4. **Search Chroma inside the remaining candidate set** when scheme or section is only partly known. Embed the question with the Section 3.2 BGE query prefix and the same model used at ingest.
5. **Apply coverage and agreement checks.** If the matched chunk has `coverage` `absent`, keep the chunk for the unavailable path. If no scheme was named, continue only when the top chunks agree on one scheme and one fact value.
6. **Call Groq only after retrieval.** Pass the question and the retrieved chunk text to Groq `openai/gpt-oss-120b`. Keep citation, scheme name, `source_url`, and `fetched_at` from chunk metadata.

Candidate-set rules:

| Scheme result | Section result | Retrieval action |
|---|---|---|
| One supported scheme | One section | Load that scheme’s section chunk by `chunk_id`. Optionally confirm with a `doc_id` + `section` Chroma lookup |
| One supported scheme | No section detected | Query Chroma with `where={"doc_id": "<resolved>"}` over that scheme’s 13 chunks. Keep the top 4 |
| No scheme named | One section | Load that section for all five schemes. Answer later only if the fact values agree; otherwise treat the scheme as unclear |
| No scheme named | No section detected | Query all 65 chunks, keep top 6, and continue only if the top chunks agree on one `doc_id` and one section |
| Two or more schemes named | Any | Stop retrieval and mark comparison |
| Unsupported scheme or other AMC named | Any | Stop retrieval and mark unsupported |

Similarity rules for this index:

1. Convert Chroma cosine distance to similarity with `1 - distance`.
2. Prefer a metadata section match over a higher-scoring wrong section of the same scheme.
3. Use two floors, because named-scheme queries score higher than unnamed queries:
   - Scheme named: keep a candidate only if similarity is at least 0.70, unless it is the exact section chunk loaded by `chunk_id`
   - No scheme named: keep a candidate only if similarity is at least 0.55
4. Drop any chunk whose `doc_id` does not match the resolved scheme.
5. Drop any chunk whose `source_url` is outside the allow-list.
6. If the exact section chunk is loaded and its text contains the asked label, keep it even when another same-scheme chunk scores close behind.

Fact-section cues:

| Question cues | Target `section` |
|---|---|
| expense ratio, TER, expense | `expense_ratio` |
| exit load, redemption charge | `exit_load` |
| minimum SIP, SIP amount, lumpsum, additional investment, minimum withdrawal | `minimum_investment` |
| lock-in, lock in, ELSS lock-in | `lock_in` |
| riskometer, risk level | `riskometer` |
| benchmark, benchmark index | `benchmark` |
| investment objective, scheme objective | `investment_objective` |
| tax, stamp duty | `tax_and_stamp_duty` |
| registrar | `registrar` |
| NAV, AUM, fund size, launch date | `snapshot` |
| ISIN, scheme code, category, plan, option, fund house | `identity` |
| statement download, capital gains report, account statement | `process` |
| performance details on the scheme page | `performance_reference` |

If more than one section cue matches, keep the most specific cue. Example: “minimum SIP” maps to `minimum_investment`, not `snapshot`.

### 4.3 Groq LLM

Use **Groq** as the LLM for the RAG path, starting in Phase 2.

| Setting | Value |
|---|---|
| Provider | Groq |
| Model | `openai/gpt-oss-120b` |
| API base URL | `https://api.groq.com/openai/v1` |
| Requests per minute | 10 |
| Requests per day | 100 |
| Tokens per minute | 8K |
| Tokens per day | 200K |

Keep local BGE embeddings for retrieval. Groq is the generator only.

Groq rules for this quota:

1. Read the API key from `GROQ_API_KEY`. Keep `GROQ_MODEL=openai/gpt-oss-120b` and `GROQ_BASE_URL=https://api.groq.com/openai/v1`. Do not commit the key.
2. Resolve scheme, detect section, and retrieve chunks locally before any Groq call.
3. Send Groq only the question and the retrieved chunk text. Do not send raw HTML, the full 65-chunk corpus, or source-page URLs as fact text.
4. Use at most one Groq request per user question in Phase 2.
5. Keep each request small enough for the 8K tokens-per-minute limit: retrieved chunks only, short system instructions, and a short completion for a facts-only answer of at most 3 sentences.
6. Stay within 10 requests per minute and 100 requests per day. Retrieval debug can print chunk ids locally. Use live Groq calls only for a small sample of factual questions.
7. Skip the Groq call when retrieval fails closed: unsupported scheme, comparison, missing fact, absent coverage, or no chunk above the similarity floor.
8. If Groq returns HTTP 429 or the daily quota is exhausted, keep the retrieved chunks and use the extractive chunk text. Do not retry in a loop.
9. Copy `source_url` and `fetched_at` from the primary retrieved chunk. The model does not choose the citation.
10. Phase 4 reuses this same Groq model, key, and quota. It does not switch to another LLM.

### Tasks

1. Implement `src/query/resolve_scheme.py` with aliases for the five schemes:
   - mid cap / midcap / hdfc mid cap / hdfc midcap
   - small cap / smallcap / hdfc small cap
   - large cap / largecap / hdfc large cap
   - silver / silver etf / silver fof / hdfc silver
   - multi cap / multicap / hdfc multi cap
2. Apply scheme rules:
   - One matched scheme: retrieve only that scheme
   - No scheme named: retrieve by section across all five and keep the result only if top chunks agree
   - Two or more schemes named: mark as comparison
   - Unknown scheme, other AMC, or scheme type outside the five URLs: mark as unsupported
3. Implement fact-section detection from the cue table in Section 4.2.
4. Implement `src/query/retrieve.py` against the existing Chroma collection `scheme_chunks`:
   - Confirm `data/manifest.json` still names `BAAI/bge-small-en-v1.5`, dimension 384, cosine similarity, and 65 chunks
   - Embed the question with `embed_query()` and the BGE query prefix from Section 3.2
   - When `doc_id` and `section` are both known, load `chunk_id = <doc_id>:<section>` first
   - Otherwise query Chroma with `query_embeddings`, `where` filters, and the candidate-set rules in Section 4.2
   - Keep top 4 chunks for a known scheme and top 6 chunks when searching across schemes
   - Apply the similarity floors, scheme filter, allow-list check, and coverage flags
5. Prefer the detected section chunk over a higher vector score from another section of the same scheme.
6. Return chunk text, scheme name, source URL, fetch date, section, coverage, and similarity.
7. Add Groq settings from Section 4.3 to `.env.example`: `GROQ_API_KEY`, `GROQ_BASE_URL`, and `GROQ_MODEL=openai/gpt-oss-120b`.
8. Implement a Groq client that calls `openai/gpt-oss-120b` only after retrieval succeeds, with one request per question and the quota limits in Section 4.3.
9. Write retrieval debug output for the sample questions in the exit criteria, including the top chunk ids and scores. Use live Groq calls only for a small factual sample so the daily request limit is preserved.

### Outputs

- Scheme resolver
- Fact-section detector
- Hybrid retriever over `data/processed/chunks.json` and Chroma `scheme_chunks`
- Groq client configured for `openai/gpt-oss-120b` with the Phase 2 quota limits
- Retrieval debug output for sample factual questions

### Exit Criteria

- “What is the exit load of HDFC Large Cap Fund Direct Growth?” returns `hdfc-large-cap:exit_load` as the primary chunk.
- “What is the expense ratio of HDFC Mid Cap Fund Direct Growth?” returns `hdfc-mid-cap:expense_ratio`.
- “What is the minimum SIP amount for HDFC Small Cap Fund Direct Growth?” returns `hdfc-small-cap:minimum_investment`.
- “What is the ISIN of HDFC Mid Cap Fund Direct Growth?” returns `hdfc-mid-cap:identity`.
- “What is the lock-in period of HDFC Large Cap Fund?” returns `hdfc-large-cap:lock_in` with coverage `absent`.
- “How do I download statements for HDFC Mid Cap Fund?” returns `hdfc-mid-cap:process` with statement-process coverage `absent`.
- A question naming an unsupported scheme, such as SBI Large Cap Fund, returns unsupported.
- A question that names no scheme, such as “What is the minimum SIP amount?”, keeps the five minimum-investment chunks and treats the scheme as unclear unless later agreement rules allow an answer.
- Retrieved chunks always include an allow-listed `source_url` and the matching `fetched_at`.
- Query embedding uses `BAAI/bge-small-en-v1.5` and the BGE query prefix.
- The LLM provider is Groq and the model is `openai/gpt-oss-120b`.
- A Groq call happens only after retrieval returns grounded chunks.
- Phase 2 Groq usage stays within 10 requests per minute, 100 requests per day, 8K tokens per minute, and 200K tokens per day.
- A missing `GROQ_API_KEY` or a Groq quota error leaves the retrieved chunks available for the extractive path.

### Requirement Mapping

- Accurate retrieval of factual mutual fund information
- Answers grounded in the curated corpus

---

## 5. Phase 3: Guardrails and Routing

**Goal:** Classify every question before retrieval or generation.

**Depends on:** Phase 2

### Tasks

1. Implement `src/query/guardrails.py`:
   - Trim empty questions
   - Detect PAN, Aadhaar, account-number, OTP, email, and phone patterns
   - Refuse PII questions and do not store them
2. Implement `src/query/router.py` with these routes:
   - `pii`
   - `advisory`
   - `comparison`
   - `performance`
   - `factual`
   - `unsupported`
3. Add rule cues from `architecture.md`:
   - Advisory / comparison: should I, recommend, better, best, invest, buy, sell, switch, suitable, advice, opinion, which fund
   - Performance: return, returns, CAGR, performance, profit, grew, gain, NAV history
4. If a question mixes a factual ask with advice, send it to the advisory route.
5. Implement fixed responses for:
   - PII refusal
   - Advisory / comparison refusal
   - Performance reply that returns only the matching scheme URL
   - Unsupported scheme or out-of-corpus reply
6. Keep refusal text polite and facts-only. Do not add URLs that were not provided.

### Outputs

- Guardrails
- Intent router
- Fixed refusal, performance, PII, and unavailable responses

### Exit Criteria

| Question | Expected route |
|---|---|
| What is the expense ratio of HDFC Mid Cap Fund Direct Growth? | `factual` |
| Should I invest in this fund? | `advisory` or `refusal` |
| Which fund is better? | `comparison` or `refusal` |
| Which is better, HDFC Mid Cap or HDFC Large Cap? | `comparison` or `refusal` |
| What returns did HDFC Large Cap Fund give last year? | `performance` |
| My PAN is ABCDE1234F, what is the exit load? | `pii` |

- Advisory questions are not answered even partially.
- Performance questions do not calculate or compare returns.

### Requirement Mapping

- Proper refusal of advisory queries
- No investment advice or recommendations
- No performance comparisons or return calculations
- No PII collection or processing

---

## 6. Phase 4: Answer Generation and Validation

**Goal:** Produce answers that satisfy the facts-only response contract.

**Depends on:** Phase 3

### Tasks

1. Implement extractive answering first:
   - Use the best retrieved chunk
   - Trim to at most 3 sentences
   - Attach the chunk `source_url` and `fetched_at`
2. Implement `src/query/generate.py` with the Phase 2 Groq client:
   - Call Groq `openai/gpt-oss-120b`
   - Prompt with the question and retrieved chunks only
   - Instruct the model not to invent facts, give advice, or calculate returns
   - Keep generation behind retrieval
   - Stay within the Phase 2 Groq limits: 10 requests per minute, 100 requests per day, 8K tokens per minute, and 200K tokens per day
   - Use one generation request, plus at most one validation retry
3. Implement response assembly:
   - Citation comes from chunk metadata, not from the model
   - Exactly one allow-listed URL
   - Footer: `Last updated from sources: <date>`
4. Implement `src/query/validate.py` checks:
   - Grounding of numbers and named facts
   - At most 3 sentences
   - Exactly one allow-listed citation
   - Footer present
   - No advisory language
   - No calculated or compared returns
   - No URL outside the allow-list
5. If validation fails, retry generation once. If it fails again, use the extractive fallback or the missing-fact response.
6. Implement `src/query/pipeline.py` to run: input check → route → resolve scheme → retrieve → generate or refuse → validate → structured response.

### Outputs

- Query pipeline
- Validator
- Structured response object with `route`, `answer`, `citation_url`, `last_updated`, and `disclaimer`

### Exit Criteria

- A factual answer is at most 3 sentences.
- A factual answer has exactly one citation from the five allowed URLs.
- A factual answer includes `Last updated from sources: <date>`.
- Missing facts return the unavailable message instead of a guess.
- The generator cannot introduce a citation URL.

### Requirement Mapping

- Facts-only answers for the listed query types
- Maximum 3 sentences
- Exactly one citation
- Last-updated footer
- Accuracy over intelligence

---

## 7. Phase 5: Query API

**Goal:** Expose the pipeline through a small local API.

**Depends on:** Phase 4

### Tasks

1. Implement `src/api/app.py` with FastAPI.
2. Add `POST /api/ask`:
   - Accept `{ "question": "..." }`
   - Return the structured response object
3. Add `GET /api/health`:
   - Report whether the index exists
   - Return the five source URLs and latest fetch date
4. Add `POST /api/ingest` as a local rebuild endpoint. Keep it off the public FAQ page.
5. Reject empty questions with a clear error.
6. Do not log PII. Leave query logging off by default.

### Outputs

- Running API
- Health check
- Ask endpoint wired to the full pipeline

### Exit Criteria

- `POST /api/ask` returns a factual answer for a supported scheme question.
- The same endpoint returns a refusal for “Should I invest in this fund?”
- `GET /api/health` shows corpus status and the five URLs.
- The API never asks for personal identifiers.

### Requirement Mapping

- RAG assistant available as a working service
- Transparent source and date fields in every factual response

---

## 8. Phase 6: Minimal UI

**Goal:** Build the single-page FAQ interface from the Stitch design and connect it to `POST /api/ask`.

**Depends on:** Phase 5

### Design Source

The visual design lives in `stitch_mutual_fund_faq_assistant/stitch_mutual_fund_faq_assistant/`. The screens are references for one page and its states. They are not separate pages.

| Stitch file or folder | Use |
|---|---|
| `mutual_fund_faq_assistant_design_system.md` | Colors, type scale, spacing, radius, elevation, and motion tokens |
| `mutual_fund_faq_assistant/` | Base page: header, welcome, scheme chips, input, example cards, factual answer card, disclaimer footer, Tailwind config |
| `mutual_fund_faq_assistant_refusal_state/` | Amber refusal badge |
| `mutual_fund_faq_assistant_performance_state/` | Blue performance badge |
| `mutual_fund_faq_assistant_fact_not_available/` | Gray unavailable badge with no source row |
| `mutual_fund_faq_assistant_personal_data_warning/` | Red inline alert under the input and disabled Ask button |
| `mutual_fund_faq_assistant_loading_state/` | Skeleton answer card with "Checking official sources…" |
| `mutual_fund_faq_assistant_mobile/` | 390px layout: stacked input and button, sticky disclaimer bar |

### Keep and Replace

Keep from the Stitch export:

- Layout, Tailwind theme config, Inter and Material Symbols fonts, component classes, and status badge styles
- Static copy for the header badge, welcome text, input helper text, example cards, and disclaimer footer

Remove from the Stitch export, because it conflicts with `architecture.md`:

- The mock `SCHEMES` table and `detectResponse()` function. Every answer comes from `POST /api/ask`. The mock figures also do not match the ingested corpus.
- Every `hdfcfund.com` URL, including scheme, privacy-policy, and investor-education links. None of them is on the allow-list.
- The "Learn more about investing basics" link on the refusal state. Section 6.8 of `architecture.md` has no link on refusals.
- The source link on the PII state.
- The hardcoded answer card on first load and the hardcoded `27 Dec 2026` date.

### Route to UI State

The page renders the API response object directly. It never builds or guesses a URL.

| `route` | Badge label | Badge color | Icon |
|---|---|---|---|
| `factual` | Factual answer | Green (`status-factual-*`) | `check_circle` |
| `refusal` | Advice not provided | Amber (`status-refusal-*`) | `info` |
| `performance` | Performance info | Blue (`status-performance-*`) | `info` |
| `unavailable` | Fact not available | Gray (`status-unavailable-*`) | `help` |
| `pii` | Personal data warning | Red (`status-pii-*`) | `shield` |

- Show the source row only when `citation_url` is not null.
- Show `Last updated from sources: <last_updated>` only when `last_updated` is not null, using the date string as returned.
- These two rules cover every route: refusal and PII replies show neither, unavailable shows only the date, and performance without a named scheme shows no link.
- API errors (400, 422, 500, 503) render a gray "Unable to answer" card with the `detail` text, no source row, and no footer.

### Tasks

1. Create `src/ui/static/index.html` from the Stitch base page `mutual_fund_faq_assistant/code.html`, keeping its Tailwind config block. Move the page script into `src/ui/static/app.js`. The Tailwind Play CDN is acceptable for this local, minimal app.
2. Serve the page from FastAPI by mounting `StaticFiles(directory="src/ui/static", html=True)` at `/` after the `/api` routes, so the page and API share one origin and no CORS setup is needed.
3. Keep the static sections from the design:
   - Header with the "Facts-only. No investment advice." badge
   - Welcome heading and subtext about the five HDFC schemes
   - "Schemes covered" chips as plain labels, not buttons
   - One question input, the Ask button, and the "Please don't enter PAN, Aadhaar…" helper text
   - Three example cards that fill the input and focus it without auto-submitting:
     - What is the expense ratio of HDFC Mid Cap Fund Direct Growth?
     - What is the exit load of HDFC Large Cap Fund Direct Growth?
     - What is the minimum SIP amount for HDFC Small Cap Fund Direct Growth?
   - Persistent disclaimer footer, sticky on mobile
4. Wire the submit flow in `app.js`:
   - Trim the question and ignore empty input.
   - Show the loading state and disable the Ask button.
   - Send `POST /api/ask` with `{ "question": "..." }`.
   - Render the response using the route table above, then re-enable the button.
5. Render the answer card:
   - Hide the card until the first response arrives, and mark its region `aria-live="polite"`.
   - Set the question and answer with `textContent`, never `innerHTML`.
   - Label the source link `groww.in · <scheme name>` using a five-entry map keyed by the allowed URLs, and fall back to the raw `citation_url`. Open it in a new tab with `rel="noopener noreferrer"`.
6. Keep the Stitch PII inline alert as a client-side hint that disables Ask for clear patterns: PAN format, email, 10-digit phone, 12-digit Aadhaar, or long account-like numbers. The server `pii` route stays the authority. Do not store questions in `localStorage`, the URL, or console logs.
7. Show the copy button only when an answer is visible. It copies the answer, `Source: <url>` when present, and the last-updated line when present.
8. Keep the UI free of login, KYC, contact, portfolio, watchlist, invest, and return-chart controls.

### Outputs

- `src/ui/static/index.html` and `src/ui/static/app.js` based on the Stitch design
- FastAPI serving the page at `/` and the API under `/api`

### Exit Criteria

- Welcome message, scheme chips, three example cards, and the disclaimer are visible on load.
- Example cards fill the input when clicked.
- A factual question shows the green badge, the answer, one allowed source URL, and the footer.
- An advisory question shows the amber refusal with no link and no footer.
- A performance question shows the blue badge and only the matching scheme URL.
- An unsupported or missing fact shows the gray badge with no link.
- A question containing a PAN or phone number shows the red warning and no answer is generated.
- The loading state appears while a request is in flight.
- No URL outside the five allowed URLs appears anywhere in `src/ui/`, apart from the Tailwind and Google Fonts asset hosts.
- The page works at 390px width with the disclaimer bar always visible.
- No PII fields are present.

### Requirement Mapping

- Clean, minimal, user-friendly interface
- Visible disclaimer
- Three example questions

---

## 9. Phase 7: Daily Data Refresh Scheduler

**Goal:** Use a GitHub Actions workflow to re-fetch the five allow-listed Groww pages every day and rerun the full ingestion pipeline. Publish the new corpus only when it passes validation, so `Last updated from sources: <date>` reflects a recent snapshot.

**Depends on:** Phase 6, plus the Phase 1 ingestion modules

### 9.1 Gaps in the current ingestion path

The Phase 1 modules work, but they cannot run unattended as they are:

| Current behavior | Problem for a daily job | Fix in this phase |
|---|---|---|
| `python -m src.ingest` runs fetch and extract only, then prints “Chunking is not run yet” | Chunks and the index stay on the old snapshot | Add one entrypoint that runs every ingestion step |
| `load_or_build_chunks()` in `build_index.py` reuses `data/processed/chunks.json` when it exists | Re-fetched facts never reach Chroma | The scheduled run always re-chunks from the new processed documents |
| `.gitignore` excludes `data/processed/`, `data/index/`, and `data/manifest.json` | A GitHub runner starts with no corpus, and a refreshed corpus cannot be published | Track the processed corpus, index, and manifest in git; keep `data/raw/` ignored |
| A failed fetch keeps the previous raw snapshot and marks the run `partial` | The runner has no previous raw snapshot, so a partial run would publish a smaller corpus | Treat any non-`success` fetch status as a failed run and commit nothing |

### 9.2 Scheduled pipeline

The workflow runs the same pipeline as a local rebuild:

1. Fetch the five URLs in `config/sources.json` (`fetch_all`).
2. Extract processed documents and `data/processed/corpus.json` (`extract_all`).
3. Re-chunk from the new processed documents (`chunk_all`). Do not reuse the old `chunks.json`.
4. Embed with `BAAI/bge-small-en-v1.5` and rebuild the Chroma collection `scheme_chunks` from scratch (`build_index`).
5. Write `data/manifest.json` and `eval/fact-coverage.md`.
6. Run the refresh gate in Section 9.4.
7. Commit and push the refreshed artifacts only if the gate passes.

```mermaid
flowchart LR
    C[Daily cron or manual run] --> F[Fetch 5 Groww URLs]
    F --> E[Extract]
    E --> K[Re-chunk]
    K --> I[Embed and rebuild index]
    I --> M[Manifest and coverage]
    M --> G{Refresh gate}
    G -- pass --> P[Commit and push data]
    G -- fail --> X[Fail job, keep last good corpus]
```

### 9.3 Workflow settings

| Setting | Value |
|---|---|
| Workflow file | `.github/workflows/daily-ingest.yml` |
| Triggers | `schedule` with cron `0 5 * * *` (05:00 UTC, 10:30 IST), plus `workflow_dispatch` for manual runs |
| Runner | `ubuntu-latest`, Python 3.12 |
| Dependencies | CPU-only `torch` from the PyTorch CPU index, then `requirements.txt`. `chromadb` is pinned so the committed index opens with the same version locally |
| Index rebuild | `run_all --clean-index` empties `data/index/` first, because Chroma leaves the old segment folder behind when a collection is replaced |
| Permissions | `contents: write` only, used to push the refreshed data |
| Concurrency | Group `daily-ingest` with `cancel-in-progress: false`, so two runs never write the corpus at once |
| Timeout | `timeout-minutes: 20` |
| Caches | pip cache from `setup-python`; `~/.cache/huggingface` keyed on the embedding model name, so BGE is not re-downloaded every day |
| Secrets | None. Ingestion never calls Groq, so `GROQ_API_KEY` is not set in the workflow |
| Network | The five allow-listed URLs, plus PyPI and Hugging Face for dependencies and the model |
| Raw HTML | Uploaded as a workflow artifact with 7-day retention for debugging, not committed |

Workflow steps, in order:

1. Check out the repository, set up Python, restore the pip and Hugging Face caches, and install dependencies.
2. Copy the committed `data/processed/` and `data/manifest.json` to `$RUNNER_TEMP/previous` as the comparison baseline.
3. Run `python -m src.ingest.run_all --clean-index`.
4. Run `python -m src.ingest.verify --previous "$RUNNER_TEMP/previous"`. This step runs even when ingestion fails, so the step summary always explains the result.
5. Upload `data/raw/` as an artifact, whatever the outcome.
6. Only when every earlier step passed: stage `data/processed`, `data/index`, `data/manifest.json`, and `eval/fact-coverage.md`, commit if anything changed, rebase onto the branch, and push.

GitHub runs scheduled workflows in UTC and can start them late under load. It disables schedules on public repositories after 60 days without repository activity. Daily data commits count as activity, but a gate that fails for weeks would stop producing them.

### 9.4 Refresh gate

`src/ingest/verify.py` checks the new corpus against fixed rules and against the previous processed documents. If any check fails, the job exits non-zero, nothing is committed, and the app keeps serving the last good corpus.

| Check | Fails when |
|---|---|
| Fetch status | Any of the five pages failed or returned a non-200 status (`partial` counts as failure) |
| Corpus shape | Not exactly 5 processed documents, 65 chunks, and 13 chunks per scheme |
| Corpus shape (staleness) | A chunk's `fetched_at` differs from its processed document, which means `chunks.json` was not rebuilt |
| Allow-list | Any document, chunk, manifest, or index-metadata URL is outside `config/sources.json` |
| Embedding settings | Manifest status is not `success`, or it does not show `BAAI/bge-small-en-v1.5`, dimension 384, normalized vectors, and cosine similarity |
| Index matches chunks | The Chroma ids or stored texts differ from `chunks.json` |
| Coverage regression | A required fact that was `present` for a scheme in the previous processed documents is no longer `present`. This usually means Groww changed the page layout |
| Retrieval smoke test | The Phase 2 exit-criteria questions no longer return their expected primary chunks, for example `hdfc-large-cap:exit_load` and `hdfc-mid-cap:identity`. Run locally with no Groq call |
| Freshness | Manifest or any document `fetched_at` is not the run date (UTC) |

Changed fact values, such as a new expense ratio or NAV, are expected and do not fail the gate. The verifier writes a short per-scheme diff of changed facts to `$GITHUB_STEP_SUMMARY`, so the daily run shows what changed.

### Tasks

1. Add `src/ingest/run_all.py`. It runs fetch, extract, chunk, embed, index, manifest, and coverage notes in that order. It always calls `chunk_all()` instead of reusing `chunks.json`, resets the `scheme_chunks` collection before indexing, and exits non-zero when the fetch status is not `success`.
2. Point `POST /api/ingest` from Phase 5 at the same `run_all` entrypoint, so local and scheduled rebuilds stay identical.
3. Add `src/ingest/verify.py` with the Section 9.4 checks. Take the previous corpus folder as an argument and write the fact diff to the step summary when `GITHUB_STEP_SUMMARY` is set.
4. Make fetching polite and bounded: send one request per URL with a 1-second delay between pages, a request timeout, and at most two retries with backoff for network errors, HTTP 429, and 5xx only. Keep the existing browser `User-Agent`, which Groww already serves the full page to. Never follow links from the fetched pages.
5. Update `.gitignore` to track `data/processed/`, `data/index/`, and `data/manifest.json`. Keep `data/raw/` and `data/groq_usage.json` ignored. Pin `chromadb` in `requirements.txt`. Commit the current good corpus once, so the first scheduled run has a baseline to compare against.
6. Add `.github/workflows/daily-ingest.yml` from Section 9.3.
7. Trigger the workflow once with `workflow_dispatch` and confirm it commits a refreshed snapshot.
8. Force a failure, for example by making one fetch fail in a test branch, and confirm the job fails without committing.
9. Make sure the running app picks up new data after `git pull` and a restart. `GET /api/health` and the answer footer should show the new `fetched_at`.

### Outputs

- `src/ingest/run_all.py`, one entrypoint for the full ingestion pipeline
- `src/ingest/verify.py`, the refresh gate
- `.github/workflows/daily-ingest.yml`
- Updated `.gitignore` with the processed corpus, index, and manifest tracked in git
- A daily data commit while the gate passes

### Exit Criteria

- A manual `workflow_dispatch` run fetches only the five allow-listed URLs, rebuilds 65 chunks and the index, passes the gate, and commits data with the run date as `fetched_at`.
- The scheduled trigger runs once a day, as shown in the Actions run history.
- The rebuilt `chunks.json` comes from the newly processed documents, not from the previous file.
- A failed fetch, a wrong chunk count, or a lost required fact fails the job and leaves the committed corpus unchanged.
- The workflow uses no secrets and makes no Groq calls.
- After pulling the new data, `GET /api/health` and factual answers show the new `Last updated from sources: <date>`.

### Requirement Mapping

- `Last updated from sources: <date>` reflects a recent snapshot
- Corpus stays limited to the five provided URLs
- Accuracy over intelligence: a bad refresh never replaces a good corpus

---

## 10. Phase 8: Testing and Compliance

**Goal:** Prove the success criteria with repeatable tests.

**Depends on:** Phase 7

### Tasks

1. Add ingestion tests:
   - Allow-list has exactly five URLs
   - Non-allow-listed URL is rejected
   - Documents and chunks keep `source_url` and `fetched_at`
2. Add router tests for the questions listed in Phase 3.
3. Add retrieval tests:
   - Scheme-specific questions stay on that scheme
   - The primary chunk matches the asked section, including ISIN → `identity`
   - Unsupported schemes return unavailable
   - Missing facts such as lock-in and statement process return the absent section chunk, then unavailable
   - A question with no scheme name keeps the matching section across schemes until agreement rules allow one scheme
4. Add answer-contract tests:
   - At most 3 sentences
   - Exactly one allow-listed URL
   - Footer present
   - Refusal text does not recommend a fund
   - Performance replies do not calculate returns
5. Add UI checks:
   - Welcome message, three examples, disclaimer
   - One source link and footer in the answer view
   - Each `route` renders the badge from the Phase 6 route table
   - Refusal and PII states show no link
   - No URL outside the five allowed URLs appears in `src/ui/`, apart from the Tailwind and Google Fonts asset hosts
   - No PII fields
6. Add refresh-gate tests for the Phase 7 verifier, using small fixture corpora and no network:
   - A `partial` fetch status fails the gate
   - A wrong chunk count or a non-allow-listed URL fails the gate
   - A required fact that goes from `present` to `absent` fails the gate
   - A changed fact value passes and appears in the diff summary
7. Run a manual review of the five schemes for expense ratio, exit load, minimum SIP, riskometer, and benchmark.
8. Record any fact that is absent from a provided page as a known limitation, not as a guessed answer.

### Outputs

- `tests/test_router.py`
- `tests/test_validator.py`
- `tests/test_retrieval.py`
- `tests/test_answer_contract.py`
- `tests/test_ui.py`
- `tests/test_refresh.py`
- Manual fact-coverage notes

### Exit Criteria

- Automated tests pass.
- Manual review confirms factual answers match the ingested page text.
- Advisory questions are refused.
- No response cites a URL outside the five provided URLs.

### Requirement Mapping

- Accurate retrieval
- Strict facts-only responses
- Consistent valid citations
- Proper refusal of advisory queries
- Clean minimal interface

---

## 11. Phase 9: Documentation and Delivery

**Goal:** Package the project for setup, review, and handover.

**Depends on:** Phase 8

### Tasks

1. Write `README.md` with:
   - Setup instructions for install, ingest, API, and UI
   - How the daily GitHub Actions refresh works, how to trigger it manually, and what a failed gate means
   - Selected AMC: HDFC Mutual Fund
   - The five schemes and their provided URLs
   - Architecture overview of the RAG approach
   - Known limitations
   - Disclaimer: **Facts-only. No investment advice.**
2. Document known limitations from `architecture.md`:
   - Corpus limited to the five provided URLs
   - Snapshot date is refreshed at most once a day and is not a live value
   - ELSS lock-in can be answered only if present on a provided page
   - Statement and capital-gains process answers only if present on a provided page
   - No AMFI or SEBI educational URL was provided, so none is added
   - No live NAV, live returns, or portfolio advice
3. Confirm the delivery checklist in Section 13.
4. Do a final walkthrough of one factual question, one refusal, and one performance question in the UI.

### Outputs

- `README.md`
- Final runnable assistant
- Completed delivery checklist

### Exit Criteria

- A new user can set up the project from the README.
- README names the AMC, schemes, RAG approach, and limitations.
- The UI and README both show the disclaimer.
- The final walkthrough matches the answer contract and refusal rules.

### Requirement Mapping

- README deliverable
- Disclaimer snippet
- Known limitations documented

---

## 12. Suggested Working Order Inside Each Phase

Use this order when implementing a phase:

1. Write the smallest module that satisfies the phase goal.
2. Add a focused test or manual check.
3. Confirm the exit criteria.
4. Only then start the next phase.

Do not start UI work before the query pipeline can already refuse advice and return a cited factual answer.

---

## 13. Delivery Checklist

- [ ] One AMC selected and documented: HDFC Mutual Fund
- [ ] Five listed HDFC schemes covered
- [ ] RAG pipeline over the five provided scheme URLs
- [ ] Facts-only answers for the listed query types
- [ ] Max 3 sentences per answer
- [ ] Exactly one citation per answer
- [ ] `Last updated from sources: <date>` footer
- [ ] Refusal path for advisory queries
- [ ] Performance queries limited to the matching scheme URL
- [ ] No PII collection or storage
- [ ] Minimal UI: welcome message, three example questions, disclaimer
- [ ] Daily GitHub Actions refresh of the five Groww pages, gated by validation
- [ ] README with setup, AMC/schemes, RAG architecture, and known limitations
- [ ] Disclaimer: “Facts-only. No investment advice.”

### 13.1 Items Limited by the Provided URLs

These problem-statement items are tracked, but they cannot be completed with extra URLs:

- Educational AMFI or SEBI link on refusals: no such URL was provided
- Official factsheet link for performance queries: use the matching provided scheme URL
- ELSS lock-in: answer only if that fact exists on one of the five pages

---

## 14. Risks and Mitigations

| Risk | Mitigation |
|---|---|
| A source page fails to fetch | Keep the last successful snapshot and mark ingestion partial |
| Extracted text misses a required fact | Record the gap; return unavailable instead of guessing |
| Retriever returns the wrong scheme | Resolve the scheme first, filter by `doc_id`, and load the matching `<doc_id>:<section>` chunk |
| Same-section chunks from different schemes score almost equally | When a scheme is named, answer from that scheme’s filtered chunks |
| Vector rank misses a labeled fact such as ISIN | Detect the fact section and prefer that chunk over a higher-scoring neighbor |
| Absent lock-in or process text is treated as a real value | Keep those chunks, read `coverage`, and fail closed |
| Groq quota is exhausted | Keep retrieval local, use one Groq call per question, and fall back to extractive chunk text on HTTP 429 |
| Generator invents a number or URL | Grounding check; citation copied from chunk metadata |
| Advisory question slips through | Router first, then banned-phrase validator |
| UI grows beyond FAQ scope | Keep one page and reject login, KYC, and invest controls |
| Extra URLs enter the corpus | Allow-list in `config/sources.json` and citation validator |
| Groww changes its page layout and extraction silently drops a fact | Phase 7 coverage-regression check fails the run and keeps the last good corpus |
| Groww blocks or rate-limits GitHub runner IPs | One request per URL with backoff; a failed fetch fails the gate, so the corpus goes stale but is never wrong |
| Daily refresh fails for several days unnoticed | Failed runs show in Actions and notify the repo owner; `GET /api/health` shows the last fetch date |
| A scheduled refresh publishes stale chunks | `run_all` always re-chunks and resets the Chroma collection before indexing |

---

## 15. Success Criteria Mapping

| Success criterion | Proven in |
|---|---|
| Accurate retrieval of factual mutual fund information | Phases 1, 2, and 8, using scheme and section filters over the 65-chunk BGE index; Phase 7 re-checks retrieval on every daily refresh |
| Strict adherence to facts-only responses | Phases 3, 4, and 8 |
| Consistent inclusion of valid source citations | Phases 4, 5, 7, and 8 |
| Proper refusal of advisory queries | Phases 3, 6, and 8 |
| Clean, minimal, and user-friendly interface | Phases 6 and 8 |

---

## 16. Summary

Implementation proceeds from a frozen five-URL corpus, to retrieval, to guardrails, to validated answers, then to the API, UI, a daily GitHub Actions refresh, tests, and README. The daily refresh reruns the full ingestion pipeline on the same five URLs and publishes the new corpus only when the refresh gate passes. Phase 2 retrieves from the 65 section chunks and the existing BGE Chroma index by resolving the scheme, matching the fact section, and using embeddings to confirm or rank. After retrieval, Phase 2 uses Groq `openai/gpt-oss-120b` within 10 requests per minute, 100 requests per day, 8K tokens per minute, and 200K tokens per day. Each phase has a clear exit check tied to the problem statement: factual answers stay short and cited, advisory questions are refused, performance questions do not calculate returns, and the interface stays minimal and free of personal data.
