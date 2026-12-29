# Mutual Fund FAQ Assistant

Facts-only RAG assistant for five HDFC Mutual Fund schemes. This note covers local setup for Phase 0. Later phases add ingest, query, API, and UI.

**Disclaimer:** Facts-only. No investment advice.

## Selected AMC and corpus

- AMC: HDFC Mutual Fund
- Corpus: the five scheme URLs in `config/sources.json` only
- Any fetch or citation outside that allow-list is rejected

## Local setup

```bash
python -m venv .venv
```

Activate the environment:

- Windows Git Bash: `source .venv/Scripts/activate`
- Windows Command Prompt: `.venv\Scripts\activate`
- macOS/Linux: `source .venv/bin/activate`

Then install dependencies and copy the example env file:

```bash
pip install -r requirements.txt
cp .env.example .env
```

`.env` is optional for Phase 0. Do not commit secrets.

## Verify Phase 0

```bash
python -c "from src.sources import load_sources, require_allowed_url; c = load_sources(); print(c.amc, len(c.sources))"
pytest tests/test_sources.py
```

The source loader accepts only the five URLs in `config/sources.json`.

## Fetch and parse scheme pages

```bash
python -m src.ingest
pytest tests/test_sources.py tests/test_ingest_fetch_extract.py
```

This fetches only the five allow-listed URLs, stores raw HTML under `data/raw/`, and writes structured RAG records under `data/processed/`. Each scheme file keeps `doc_id`, `scheme_name`, `source_url`, `fetched_at`, labeled `facts`, section text, coverage flags, and `content`. `data/processed/corpus.json` lists the five stored documents. Chunking uses those processed records later. Raw HTML and source URLs are not chunked.

## Chunk, embed, and index

```bash
python -m src.ingest.chunk
python -m src.ingest.build_index
pytest tests/test_ingest_chunk.py tests/test_ingest_index.py tests/test_fact_coverage.py
```

`build_index` reads the processed section chunks, embeds each chunk with the local `BAAI/bge-small-en-v1.5` model, stores vectors and metadata in Chroma under `data/index/`, writes `data/manifest.json`, and records required-fact coverage in `eval/fact-coverage.md`. The index rebuild uses the allow-list and existing snapshots. It does not fetch any other URL.

Current snapshots show expense ratio, exit load, minimum SIP, riskometer, and benchmark present on all five schemes. Lock-in, statement process, and capital-gains process are absent on all five pages.

## Retrieve and resolve schemes

```bash
python -m src.query
pytest tests/test_resolve_scheme.py tests/test_retrieval.py tests/test_groq_client.py
```

Phase 2 resolves the scheme, detects the fact section, and retrieves from `data/processed/chunks.json` plus the Chroma collection `scheme_chunks`. Query embeddings use `BAAI/bge-small-en-v1.5` with the BGE query prefix. When both scheme and section are known, retrieval loads `chunk_id = <doc_id>:<section>` first.

Groq is the LLM after retrieval. Set these in `.env`:

```bash
GROQ_API_KEY=your_key_here
GROQ_BASE_URL=https://api.groq.com/openai/v1
GROQ_MODEL=openai/gpt-oss-120b
```

Keep usage within 10 requests per minute, 100 requests per day, 8K tokens per minute, and 200K tokens per day. To spend a small live Groq sample after retrieval:

```bash
python -m src.query --groq
```

If `GROQ_API_KEY` is missing or Groq returns a quota error, retrieval still returns the grounded chunks for the extractive path.

## Guardrails and routing

```bash
python -m src.query --routes
pytest tests/test_guardrails.py tests/test_router.py
```

Every question is checked and routed before retrieval or generation. `src/query/guardrails.py` trims input, rejects empty questions, and detects PAN, Aadhaar, account or folio numbers, OTPs, email addresses, and phone numbers. A PII question is refused and its text is dropped, so it is never forwarded or stored.

`src/query/router.py` assigns one route, in this order of precedence:

| Route | Trigger | Reply |
|---|---|---|
| `pii` | Personal identifier in the question | Fixed PII refusal, no URL |
| `advisory` | should I, recommend, invest, buy, sell, switch, suitable, advice, opinion, and similar | Fixed facts-only refusal, no URL |
| `comparison` | Two or more schemes named, or compare, vs, better, best, which fund, highest, lowest | Same refusal |
| `unsupported` | Other AMC, HDFC scheme outside the five, Regular or IDCW plan, unknown URL, or off-topic | Out-of-corpus reply |
| `performance` | return, returns, CAGR, performance, profit, grew, gain, NAV history | Matching scheme URL only, no figures |
| `factual` | A listed scheme or a known fact section | Goes on to retrieval |

A question that mixes advice with a factual ask goes to `advisory` and is not answered even partially. Refusals add no URL outside the five provided pages.

## Answer generation and validation

```bash
python -m src.query --ask "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?"
python -m src.query --ask "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?" --groq
pytest tests/test_validator.py tests/test_answer_contract.py
```

`src/query/pipeline.py` runs: input check → route → resolve scheme → retrieve → generate or refuse → validate → structured response. Only the `factual` route reaches retrieval, and Groq is called only after retrieval returns a grounded chunk.

- **Extractive answer:** built from the labeled lines of the asked section chunks, without the `Scheme:` line or definition notes, trimmed to 3 sentences. A question that names several facts of one scheme, such as exit load and expense ratio, gets every one of them; a fact absent from the page is stated as not stated.
- **Groq answer:** one request with the question and retrieved chunk text only, plain text, low reasoning effort. If validation fails, one retry with the failure reason. If that also fails, the extractive answer is used when the chunk is the asked section; otherwise the missing-fact reply.
- **Validation** (`src/query/validate.py`): at most 3 sentences, no URL in the answer text, numbers grounded in the retrieved text, no other scheme named, no advisory language, no calculated or compared returns, exactly one allow-listed citation that matches the chunk, and a footer date equal to the chunk’s `fetched_at`. Wording copied from the page, such as “returns are taxed at 20%”, still passes.
- **Fail closed:** absent facts (lock-in, statement and capital-gains process) return the missing-fact reply without calling Groq. A question with no scheme name asks the user to name one listed scheme.

Every response has `route`, `answer`, `citation_url`, `last_updated`, and `disclaimer`. The citation and date always come from chunk metadata, never from the model.

## Query API

```bash
uvicorn src.api.app:app --port 8000
pytest tests/test_api.py
```

| Endpoint | Purpose |
|---|---|
| `POST /api/ask` | Body `{ "question": "..." }`. Returns the structured response object from the full pipeline. |
| `GET /api/health` | Index and manifest status, the five source URLs with fetch dates, latest fetch date, and whether a Groq key is set. Returns 503 when the corpus is not ready. |
| `POST /api/ingest` | Local rebuild, accepted only from `127.0.0.1` and hidden from the API docs. Rebuilds chunks and the index from existing snapshots; send `{ "fetch": true }` to re-fetch the five allow-listed pages first. |

```bash
curl -X POST http://127.0.0.1:8000/api/ask -H "Content-Type: application/json" \
  -d '{"question": "What is the exit load of HDFC Large Cap Fund Direct Growth?"}'
```

Errors:

- Empty question: 400. Missing, non-string, or over-2,000-character `question`: 422. The error never echoes the submitted text.
- Index or manifest missing: 503 corpus unavailable. No answer is generated.
- Question asked during a rebuild: 503, try again shortly. A second rebuild while one is running: 409.

The API asks for nothing but the question and ignores extra fields. Query logging is off by default (`QUERY_LOGGING=false`); when enabled it records only the route and scheme id. Set `USE_GROQ=false` to serve extractive answers without spending Groq quota.

## Daily data refresh

`.github/workflows/daily-ingest.yml` refreshes the corpus every day at 10:30 IST (05:00 UTC), and can also be started by hand from the Actions tab with **Run workflow**. Each run:

1. Re-fetches the five allow-listed Groww pages.
2. Runs the full ingestion pipeline: extract, re-chunk, embed with BGE, rebuild the Chroma index, and write the manifest and coverage notes.
3. Runs the refresh gate, then commits `data/processed/`, `data/index/`, `data/manifest.json`, and `eval/fact-coverage.md` only if every check passes.

The same pipeline runs locally:

```bash
python -m src.ingest.run_all                  # fetch and rebuild everything
python -m src.ingest.run_all --skip-fetch     # rebuild from existing processed documents
python -m src.ingest.verify --skip-smoke      # run the refresh gate
pytest tests/test_refresh.py
```

Do not pass `--clean-index` while the API is running; it deletes the index folder before rebuilding.

The gate fails, and nothing is published, when any page fails to fetch, the corpus is not 5 documents and 65 chunks, a URL falls outside the allow-list, the index does not match `chunks.json`, a required fact that was present disappears (usually a Groww layout change), the retrieval smoke questions miss their expected chunks, or the snapshot is not dated today. Changed values such as a new expense ratio or NAV pass, and are listed in the run summary. The workflow uses no secrets and never calls Groq. Raw HTML is kept as a 7-day workflow artifact, not committed.

After a refresh lands, `git pull` and restart the API to serve the new snapshot. On Railway the refresh commit redeploys the service automatically.

## Deploy on Railway

The `Dockerfile` builds one service that serves the API and the UI from the committed corpus. The service never fetches pages or rebuilds the index; the daily refresh commit to `main` triggers a redeploy instead.

1. In Railway, create a project from this GitHub repo on the `main` branch. Railway detects the `Dockerfile` automatically.
2. Add `GROQ_API_KEY` as a sealed variable and set `USE_GROQ=true`, `EMBEDDING_MODEL=BAAI/bge-small-en-v1.5`, and `QUERY_LOGGING=false`. Leave out the key and set `USE_GROQ=false` to serve extractive answers only.
3. Set the healthcheck path to `/api/health`, use one replica in Southeast Asia Metal (Singapore), and leave the custom start command empty.
4. Generate a public domain and check `https://<service>.up.railway.app/api/health` for `status: ok` and 65 chunks.

Use the Hobby plan. The API holds about 550 MB once the embedding model loads, which is too much for the 0.5 GB Free plan. The image installs CPU-only torch and includes the BGE model, and it runs with `HF_HUB_OFFLINE=1`, so it never downloads the model at runtime. `src/api/serve.py` loads the model before serving and listens on Railway's `PORT`. It ignores forwarded headers, so `POST /api/ingest` returns 403. Do not attach a volume. The Groq usage counter in `data/groq_usage.json` resets on each deploy. Full steps and checks are in `deployment-plan.md`.

## Later phases

- UI (Phase 6)
- Full test and compliance pass (Phase 8)
