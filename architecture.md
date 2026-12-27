# Architecture: Mutual Fund FAQ Assistant (Facts-Only RAG)

This document describes how to build the facts-only mutual fund FAQ assistant defined in `problemStatement.md`. It is limited to the URLs supplied in that problem statement. No additional source URLs are introduced.

---

## 1. Purpose

Build a lightweight Retrieval-Augmented Generation (RAG) assistant that answers objective, verifiable questions about five HDFC mutual fund schemes.

The system prioritizes accuracy, citation, and compliance over conversational intelligence. It retrieves facts from a curated corpus, generates a short answer from that retrieved text, and refuses advisory or comparative questions.

**Reference product context:** Groww  
**Selected AMC:** HDFC Mutual Fund  
**Answer style:** facts-only, source-backed, maximum 3 sentences

---

## 2. Design Principles

1. **Retrieve, then answer.** The generator may use only retrieved corpus text. Model memory is not an allowed fact source.
2. **One corpus, five URLs.** Ingestion, retrieval, and citation use only the URLs listed in Section 3.
3. **Route before generate.** Advisory, comparative, and performance queries are handled by policy, not by open-ended generation.
4. **Fail closed.** If retrieval is weak, the scheme is unclear, or the fact is missing, the assistant says so. It does not guess.
5. **Short and checkable.** Every factual answer has at most 3 sentences, exactly one citation URL, and a last-updated footer.
6. **No personal data.** The UI and backend never ask for, store, or process PAN, Aadhaar, account numbers, OTPs, email, or phone numbers.
7. **Minimal surface.** One page, one query box, three example questions, and a visible disclaimer.

---

## 3. Corpus Boundary

### 3.1 Allowed URLs

These are the only URLs in scope for this project:

| ID | Scheme | URL |
|---|---|---|
| `hdfc-mid-cap` | HDFC Mid Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth |
| `hdfc-small-cap` | HDFC Small Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth |
| `hdfc-large-cap` | HDFC Large Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth |
| `hdfc-silver-etf-fof` | HDFC Silver ETF FoF Direct Growth | https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth |
| `hdfc-multi-cap` | HDFC Multi Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-multi-cap-fund-direct-growth |

### 3.2 Corpus Rules

- Ingest only these five pages.
- Do not crawl linked pages, search results, blogs, or any URL that is not in the table above.
- Do not add AMC, AMFI, SEBI, or other URLs unless they are later added to the problem statement.
- Store the source URL on every document and every chunk.
- Citations in answers must be one of these five URLs.
- Groww is the reference product context. The five Groww scheme pages are the data sources named by the problem statement.

### 3.3 What the Corpus Must Cover

For each scheme page, extract and index the facts the assistant is expected to answer when they appear on that page:

- Expense ratio
- Exit load
- Minimum SIP amount
- Lock-in period, if stated
- Riskometer classification
- Benchmark index
- Process text for downloading statements or capital gains reports, if present on the page
- Factsheet or performance section text, used only to point the user to the same scheme page for performance questions

If a requested fact is not present on the relevant page, the assistant reports that the fact is not available in the curated corpus.

### 3.4 Known Corpus Limits

- ELSS lock-in is listed as an example query type, but none of the five provided URLs is an ELSS scheme. The assistant answers lock-in only if that fact exists on one of the five pages.
- Statement-download and capital-gains process text is answered only if it appears on the five pages.
- The problem statement asks refusal replies to include an educational AMFI or SEBI link, but no AMFI or SEBI URL was provided. This architecture does not invent those URLs. Refusal replies stay within the provided URL set, or omit a new educational URL and record this as a known limitation.

---

## 4. High-Level Architecture

The system has two pipelines:

1. **Offline ingestion:** fetch the five pages, extract text, chunk, embed, and store.
2. **Online query:** classify the question, retrieve chunks, generate or refuse, then validate the response contract.

```mermaid
flowchart LR
    subgraph Offline["Offline ingestion"]
        U[Five allowed URLs] --> F[Fetcher]
        F --> X[Extractor]
        X --> C[Chunker]
        C --> E[Embedder]
        E --> V[(Vector store)]
        X --> M[(Document metadata)]
    end

    subgraph Online["Online query"]
        UI[Minimal UI] --> API[Query API]
        API --> G[Guardrails]
        G --> R[Retriever]
        V --> R
        M --> R
        R --> P[Prompt builder]
        P --> L[Generator]
        L --> Q[Response validator]
        Q --> UI
    end
```

### 4.1 Runtime Components

| Component | Responsibility |
|---|---|
| Minimal UI | Welcome message, query input, three example questions, answer display, disclaimer |
| Query API | Accepts a question, returns a structured answer or refusal |
| Guardrails | Detects PII, advisory intent, comparison intent, and performance intent |
| Scheme resolver | Maps the question to one of the five schemes when possible |
| Retriever | Fetches top-k chunks, filtered by scheme when the scheme is known |
| Prompt builder | Builds a facts-only prompt from the question and retrieved chunks |
| Generator | Produces a short draft answer from retrieved text only |
| Response validator | Enforces sentence limit, one citation, footer, and banned language |
| Ingestion job | Rebuilds the corpus from the five allowed URLs |
| Vector store | Stores chunk embeddings and metadata |
| Document store | Stores raw extracted text, source URL, scheme ID, and fetch date |

---

## 5. Offline Ingestion Pipeline

Ingestion is a repeatable job. It is the only path that writes to the corpus.

```mermaid
flowchart TD
    A[Load allow-list of 5 URLs] --> B[Fetch page HTML]
    B --> C{Fetch succeeded?}
    C -->|No| D[Record failure and skip URL]
    C -->|Yes| E[Extract visible scheme text]
    E --> F[Normalize whitespace and labels]
    F --> G[Attach metadata]
    G --> H[Split into overlapping chunks]
    H --> I[Create embeddings]
    I --> J[Upsert vectors and metadata]
    J --> K[Write corpus manifest with fetch date]
```

### 5.1 Fetch

- Read the allow-list from config. Reject any URL not on that list.
- Fetch each of the five pages once per ingestion run.
- Store HTTP status, fetch timestamp, and raw HTML for debugging.
- If a page fails, keep the previous successful snapshot for that scheme and mark the run as partial.

### 5.2 Extract

- Convert HTML to plain text.
- Keep scheme facts: name, category, expense ratio, exit load, minimum SIP, lock-in, riskometer, benchmark, and any process or factsheet text present on the page.
- Drop navigation, ads, login prompts, and unrelated page chrome.
- Do not follow links found on the page.

### 5.3 Document Record

Each ingested page becomes one document:

```json
{
  "doc_id": "hdfc-mid-cap",
  "scheme_name": "HDFC Mid Cap Fund Direct Growth",
  "source_url": "https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth",
  "fetched_at": "2026-12-27",
  "content": "extracted plain text"
}
```

`fetched_at` is the date later shown in `Last updated from sources: <date>`.

### 5.4 Chunking

- Chunk by section where the page has clear labels such as expense ratio, exit load, or benchmark.
- Otherwise use fixed-size chunks of about 400 to 600 characters with overlap.
- Every chunk stores:
  - `chunk_id`
  - `doc_id`
  - `scheme_name`
  - `source_url`
  - `fetched_at`
  - `section` when known
  - `text`

Section-aware chunks improve retrieval for short factual questions such as “What is the exit load of HDFC Large Cap Fund?”

### 5.5 Embedding and Index

- Embed each chunk with a sentence-embedding model.
- Store vectors in a local vector index suitable for a lightweight app, such as Chroma or FAISS.
- Keep metadata next to each vector so retrieval can filter by `doc_id` or `scheme_name`.
- Write `data/manifest.json` with the five URLs, fetch dates, chunk counts, and ingestion status.

### 5.6 Rebuild Policy

- Rebuild on demand during development.
- Rebuild when a source page is re-fetched.
- The online assistant never fetches live pages during a user query. Answers come from the last successful ingestion snapshot.

---

## 6. Online Query Pipeline

```mermaid
flowchart TD
    A[User question] --> B{Contains PII?}
    B -->|Yes| C[Refuse and ask the user to remove personal data]
    B -->|No| D{Advisory, opinion, or comparison?}
    D -->|Yes| E[Polite facts-only refusal]
    D -->|No| F{Performance or returns?}
    F -->|Yes| G[Return the matching scheme URL only]
    F -->|No| H[Resolve scheme if named]
    H --> I[Retrieve top-k chunks]
    I --> J{Relevant chunks found?}
    J -->|No| K[Say the fact is not in the corpus]
    J -->|Yes| L[Generate draft from chunks only]
    L --> M[Validate answer contract]
    M --> N{Valid?}
    N -->|Yes| O[Return answer, one URL, footer]
    N -->|No| P[Repair once or fall back to extractive answer]
```

### 6.1 Input Handling

- Accept one free-text question.
- Trim whitespace and reject empty input.
- Do not accept file uploads, account identifiers, or login.
- If the question contains PAN, Aadhaar, account-number, OTP, email, or phone patterns, refuse processing and do not store the question.

### 6.2 Intent Router

Classify each question into one route before retrieval:

| Route | Trigger examples | System action |
|---|---|---|
| `pii` | Question includes PAN, Aadhaar, OTP, email, or phone | Refuse; do not store |
| `advisory` | “Should I invest in this fund?” | Polite refusal |
| `comparison` | “Which fund is better?” | Polite refusal |
| `performance` | Returns, NAV growth, “how has this fund performed?” | Return the matching scheme URL only; no return calculation |
| `factual` | Expense ratio, exit load, SIP minimum, lock-in, riskometer, benchmark, statement process | Retrieve and answer |
| `unsupported` | Question is outside the five schemes or not a factual FAQ | Say the assistant can answer only facts from the curated corpus |

Routing can start with rules and keyword patterns. A small classifier is optional. Rules are enough for the required refusal examples and keep behavior predictable.

**Advisory and comparison cues include:** should I, recommend, better, best, invest, buy, sell, switch, suitable, advice, opinion, which fund.

**Performance cues include:** return, returns, CAGR, performance, profit, grew, gain, NAV history.

If a question mixes a factual ask with advice, the advisory route wins.

### 6.3 Scheme Resolution

Map the question to a scheme using names and aliases:

| Scheme ID | Match terms |
|---|---|
| `hdfc-mid-cap` | mid cap, midcap, hdfc mid cap |
| `hdfc-small-cap` | small cap, smallcap, hdfc small cap |
| `hdfc-large-cap` | large cap, largecap, hdfc large cap |
| `hdfc-silver-etf-fof` | silver, silver etf, silver fof |
| `hdfc-multi-cap` | multi cap, multicap, hdfc multi cap |

Rules:

- If exactly one scheme matches, retrieve only that scheme’s chunks.
- If no scheme is named, retrieve across all five schemes and answer only if the top chunks agree on one scheme and one fact.
- If two or more schemes are named, treat the question as a comparison and refuse.
- If the user names a scheme outside the five URLs, say that scheme is not in the curated corpus.

### 6.4 Retrieval

- Embed the question with the same model used at ingestion.
- Retrieve top `k` chunks, typically 4 to 6.
- Filter by `doc_id` when the scheme is known.
- Drop chunks below a similarity threshold.
- Pass only chunk text, scheme name, source URL, and fetch date to the generator.

Retrieval success criteria:

- At least one chunk is above threshold.
- The chunk text actually contains the requested fact type when that fact type is detectable, for example “expense ratio” or “exit load”.

### 6.5 Generation

The generator writes a draft answer from retrieved chunks only.

Prompt constraints:

- Use only the supplied context.
- If the context does not contain the answer, say it is not available.
- Do not give advice, rankings, or recommendations.
- Do not calculate or compare returns.
- Maximum 3 sentences.
- Do not invent numbers, dates, or scheme attributes.

The generator does not choose the citation. The citation is taken from the retrieved chunk metadata so the model cannot invent a URL.

### 6.6 Response Assembly

A successful factual response is assembled as:

```text
<answer sentence 1> <answer sentence 2> <answer sentence 3>

Source: <one URL from the five allowed URLs>
Last updated from sources: <fetched_at date>
```

Assembly rules:

- Use the `source_url` of the highest-ranked supporting chunk.
- Use that chunk’s `fetched_at` date in the footer.
- If supporting chunks come from more than one URL, keep only the primary scheme URL and drop unsupported sentences.
- The citation count is always exactly one for a factual answer.

### 6.7 Validation

Before the answer is shown, the validator checks:

| Check | Pass condition |
|---|---|
| Grounding | Numbers and named facts appear in the retrieved chunks |
| Length | At most 3 sentences |
| Citation | Exactly one URL, and that URL is on the allow-list |
| Footer | `Last updated from sources: <date>` is present |
| Advice filter | No recommend, should invest, better, best, or similar advisory language |
| Performance filter | No calculated or compared returns |
| URL filter | No URL other than the five allowed URLs |

If validation fails, retry generation once with the failure reason. If it fails again, return a short extractive fallback built from the best chunk, or a “fact not available” message.

### 6.8 Refusal Response

Advisory and comparison questions receive a fixed refusal, for example:

```text
I can answer factual questions about the listed mutual fund schemes, and I cannot provide investment advice or say which fund is better.

Facts-only. No investment advice.
```

Refusal rules:

- Be polite and clear.
- Restate the facts-only limit.
- Do not answer the advisory question even partially.
- Do not add URLs that were not provided in the problem statement.

### 6.9 Performance Response

For returns or performance questions:

- Do not calculate, compare, or interpret performance.
- Identify the scheme if possible.
- Return that scheme’s provided URL and state that performance details should be read from that page.
- Include the last-updated footer for that scheme’s snapshot.

Example:

```text
I cannot calculate or compare returns. Please refer to the scheme page for performance details.

Source: https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth
Last updated from sources: 2026-12-27
```

### 6.10 Missing-Fact Response

If retrieval cannot support the asked fact:

```text
I could not find that fact in the curated corpus for the listed schemes.

Last updated from sources: <latest corpus date>
```

This path still avoids guessing.

---

## 7. Answer Contract

### 7.1 Factual Answer

A factual answer is valid only when all of the following are true:

1. The text is grounded in retrieved chunks from the five-URL corpus.
2. The answer is at most 3 sentences.
3. Exactly one citation URL is present.
4. The citation URL is one of the five allowed URLs.
5. The footer `Last updated from sources: <date>` is present.
6. The answer contains no advice, opinion, ranking, or recommendation.

### 7.2 Supported Factual Question Types

- Expense ratio of a scheme
- Exit load details
- Minimum SIP amount
- Lock-in period, when present on a provided page
- Riskometer classification
- Benchmark index
- Process to download statements or capital gains reports, when present on a provided page

### 7.3 UI Response Object

The API returns a structured object so the UI can render the contract consistently:

```json
{
  "route": "factual",
  "answer": "The expense ratio of HDFC Mid Cap Fund Direct Growth is ...",
  "citation_url": "https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth",
  "last_updated": "2026-12-27",
  "disclaimer": "Facts-only. No investment advice."
}
```

`route` is one of: `factual`, `refusal`, `performance`, `unavailable`, `pii`.

---

## 8. User Interface

The UI is a single page.

### 8.1 Required Elements

- Welcome message explaining that the assistant answers facts-only questions about the five listed HDFC schemes
- One question input and a submit control
- Three example questions that fill the input when clicked
- Answer area showing the response, one source URL, and the last-updated footer
- Visible disclaimer: **Facts-only. No investment advice.**

### 8.2 Suggested Example Questions

1. What is the expense ratio of HDFC Mid Cap Fund Direct Growth?
2. What is the exit load of HDFC Large Cap Fund Direct Growth?
3. What is the minimum SIP amount for HDFC Small Cap Fund Direct Growth?

These examples stay inside the factual route and the five-scheme corpus.

### 8.3 UI Constraints

- No login, account, KYC, or contact form
- No PAN, Aadhaar, OTP, email, or phone fields
- No portfolio, watchlist, or invest buttons
- No charts that compute or compare returns
- Source URL is shown as a single link

### 8.4 Suggested Layout

```text
-------------------------------------------------
Mutual Fund FAQ Assistant
Facts-only answers for five HDFC schemes

[ What is the expense ratio of HDFC Mid Cap Fund? ] [Ask]

Examples:
- What is the expense ratio of HDFC Mid Cap Fund Direct Growth?
- What is the exit load of HDFC Large Cap Fund Direct Growth?
- What is the minimum SIP amount for HDFC Small Cap Fund Direct Growth?

Answer
...
Source: <one allowed URL>
Last updated from sources: <date>

Facts-only. No investment advice.
-------------------------------------------------
```

---

## 9. Suggested Project Structure

```text
RAG Project/
  ProblemStatement.txt
  problemStatement.md
  architecture.md
  README.md
  requirements.txt
  .env.example
  config/
    sources.json          # the five allowed URLs only
  data/
    raw/                  # fetched HTML snapshots
    processed/            # extracted documents
    index/                # vector store files
    manifest.json         # fetch dates and ingestion status
  src/
    ingest/
      fetch.py
      extract.py
      chunk.py
      embed.py
      build_index.py
    query/
      guardrails.py
      router.py
      resolve_scheme.py
      retrieve.py
      generate.py
      validate.py
      pipeline.py
    api/
      app.py
    ui/
      static pages or Streamlit app
  tests/
    test_router.py
    test_validator.py
    test_retrieval.py
    test_answer_contract.py
```

`config/sources.json` is the allow-list. Any fetch or citation outside that file is rejected.

---

## 10. Suggested Lightweight Stack

The problem statement asks for a lightweight RAG assistant. A practical stack:

| Layer | Choice | Reason |
|---|---|---|
| Language | Python | Simple ingestion, retrieval, and API code |
| API | FastAPI | Small query endpoint |
| UI | HTML/CSS/JS or Streamlit | Enough for a minimal FAQ page |
| Embeddings | Local sentence-transformer model | Avoids sending the corpus to extra services |
| Vector store | Chroma or FAISS | Local, lightweight, metadata filtering |
| Generator | Small LLM with a strict prompt | Used only after retrieval |
| Config | JSON + environment variables | Keep the URL allow-list explicit |

The generator is optional for the first working version. An extractive fallback can quote the matching chunk, then the validator can trim it to 3 sentences. Generation can be added after retrieval and citation already work.

Secrets such as model API keys stay in environment variables and are never shown in the UI.

---

## 11. Data Stores

### 11.1 `config/sources.json`

```json
{
  "amc": "HDFC Mutual Fund",
  "sources": [
    {
      "doc_id": "hdfc-mid-cap",
      "scheme_name": "HDFC Mid Cap Fund Direct Growth",
      "url": "https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth"
    },
    {
      "doc_id": "hdfc-small-cap",
      "scheme_name": "HDFC Small Cap Fund Direct Growth",
      "url": "https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth"
    },
    {
      "doc_id": "hdfc-large-cap",
      "scheme_name": "HDFC Large Cap Fund Direct Growth",
      "url": "https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth"
    },
    {
      "doc_id": "hdfc-silver-etf-fof",
      "scheme_name": "HDFC Silver ETF FoF Direct Growth",
      "url": "https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth"
    },
    {
      "doc_id": "hdfc-multi-cap",
      "scheme_name": "HDFC Multi Cap Fund Direct Growth",
      "url": "https://groww.in/mutual-funds/hdfc-multi-cap-fund-direct-growth"
    }
  ]
}
```

### 11.2 What Is Stored

| Store | Contents | Retention |
|---|---|---|
| Raw snapshots | HTML of the five pages | Until next successful ingest |
| Processed documents | Extracted text and metadata | Current corpus version |
| Vector index | Chunk embeddings and metadata | Current corpus version |
| Manifest | URLs, fetch dates, status | Current corpus version |
| Query logs | Optional, question text and route only | Off by default |

### 11.3 What Is Never Stored

- PAN or Aadhaar numbers
- Account numbers
- OTPs
- Email addresses
- Phone numbers
- User profiles or chat accounts

If query logging is enabled later, strip PII first and store only route, scheme ID, and timestamp.

---

## 12. API Design

### 12.1 `POST /api/ask`

Request:

```json
{
  "question": "What is the exit load of HDFC Large Cap Fund Direct Growth?"
}
```

Response:

```json
{
  "route": "factual",
  "answer": "The exit load of HDFC Large Cap Fund Direct Growth is ...",
  "citation_url": "https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth",
  "last_updated": "2026-12-27",
  "disclaimer": "Facts-only. No investment advice."
}
```

### 12.2 `GET /api/health`

Returns corpus status: whether the index exists, the five source URLs, and the latest fetch date.

### 12.3 `POST /api/ingest`

Local or admin-only rebuild of the corpus from the allow-list. This endpoint is not part of the public FAQ UI.

---

## 13. Guardrails and Compliance Controls

| Risk | Control |
|---|---|
| Hallucinated facts | Retrieve first; validate numbers against chunks; fail closed |
| Advisory answers | Intent router plus banned-phrase validator |
| Fund comparison | Multi-scheme detection and refusal |
| Return calculations | Performance route returns the scheme URL only |
| Wrong or extra citation | Citation copied from chunk metadata; allow-list check |
| Extra URLs | Fetcher and validator reject any URL not in `sources.json` |
| Stale facts | Footer date comes from ingestion `fetched_at` |
| PII collection | No identity fields; PII detector on input; no required logging |
| Overlong answers | Sentence counter in the validator |

Compliance priority order, matching the problem statement:

1. Accurate retrieved facts
2. Facts-only language
3. Valid single citation
4. Correct refusal of advisory queries
5. No personal-data collection
6. Simple usable interface

---

## 14. Testing Strategy

### 14.1 Ingestion Tests

- Allow-list contains exactly the five provided URLs
- A non-allow-listed URL is rejected
- Each successful fetch produces a document with `source_url` and `fetched_at`
- Chunks inherit the parent document URL

### 14.2 Router Tests

| Question | Expected route |
|---|---|
| What is the expense ratio of HDFC Mid Cap Fund Direct Growth? | `factual` |
| What is the exit load of HDFC Large Cap Fund Direct Growth? | `factual` |
| What is the minimum SIP for HDFC Small Cap Fund Direct Growth? | `factual` |
| What is the riskometer of HDFC Multi Cap Fund Direct Growth? | `factual` |
| What is the benchmark of HDFC Silver ETF FoF Direct Growth? | `factual` |
| Should I invest in this fund? | `refusal` |
| Which fund is better? | `refusal` |
| Which is better, HDFC Mid Cap or HDFC Large Cap? | `refusal` |
| What returns did HDFC Large Cap Fund give last year? | `performance` |
| My PAN is ABCDE1234F, what is the exit load? | `pii` |

### 14.3 Answer-Contract Tests

- Factual answers have at most 3 sentences
- Factual answers have exactly one URL
- That URL is one of the five allowed URLs
- Footer matches `Last updated from sources: <date>`
- Refusal answers do not recommend a fund
- Performance answers do not include calculated returns

### 14.4 Retrieval Tests

- A scheme-specific question retrieves chunks from that scheme
- An unsupported scheme name returns unavailable, not a guessed answer
- A fact missing from the snapshot returns unavailable

### 14.5 UI Tests

- Welcome message is visible
- Three example questions are visible and clickable
- Disclaimer **Facts-only. No investment advice.** is visible
- Answer view shows one source link and the last-updated footer
- No PII fields are present

---

## 15. Build Sequence

1. Freeze the five-URL allow-list in `config/sources.json`.
2. Implement fetch, extract, chunk, embed, and index build.
3. Inspect extracted text for expense ratio, exit load, SIP minimum, riskometer, and benchmark on each scheme.
4. Implement retrieval with scheme filtering.
5. Implement the intent router and refusal path.
6. Implement answer assembly and the validator.
7. Add the generator, with extractive fallback if generation fails validation.
8. Build the minimal UI.
9. Add tests for routing, citation, sentence limit, and refusal.
10. Write `README.md` with setup, selected AMC and schemes, RAG overview, and known limitations.

This order gets a citation-backed factual path working before UI polish.

---

## 16. README Requirements Supported by This Architecture

The README should document:

- Setup instructions for ingestion, API, and UI
- Selected AMC: HDFC Mutual Fund
- The five schemes and their provided URLs
- Architecture overview: offline ingest, online retrieve-and-answer, guardrails
- Known limitations from Section 17
- Disclaimer: **Facts-only. No investment advice.**

---

## 17. Known Limitations

- The corpus is limited to the five provided URLs. Facts that are not on those pages cannot be answered.
- Pages can change after ingestion. The footer date shows the snapshot date, not a live value.
- ELSS lock-in is an example query type, but no ELSS scheme URL was provided.
- Statement and capital-gains process answers are possible only if that text exists on the five pages.
- The problem statement requests an AMFI or SEBI educational link on refusals, but no such URL was provided. This architecture does not add one.
- The assistant does not provide live NAV, live returns, or portfolio advice.
- Scheme resolution depends on the user naming a supported scheme clearly enough to match.
- A lightweight generator can still draft awkward sentences; the validator and extractive fallback are the safety net.

---

## 18. Success Mapping

| Success criterion | Architectural support |
|---|---|
| Accurate retrieval of factual mutual fund information | Five-page corpus, scheme-filtered retrieval, grounding checks |
| Strict facts-only responses | Intent router, refusal path, banned-phrase validator |
| Consistent valid source citations | Citation copied from chunk metadata; allow-list enforcement |
| Proper refusal of advisory queries | Dedicated refusal route for advice and comparison questions |
| Clean, minimal, user-friendly interface | Single page with welcome text, three examples, and disclaimer |

---

## 19. Summary

The system is a small RAG application with a closed corpus of five scheme URLs. Offline ingestion snapshots those pages. Online queries are classified first: advisory questions are refused, performance questions receive only the matching scheme URL, and factual questions are answered from retrieved chunks. Every factual answer is limited to 3 sentences, carries exactly one allowed citation URL, and ends with `Last updated from sources: <date>`. The UI stays minimal and never collects personal financial identifiers.
