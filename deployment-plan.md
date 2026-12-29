# Deployment Plan: Mutual Fund FAQ Assistant on Railway

This plan deploys the FastAPI app and its static UI as one Railway service. The daily refresh stays on GitHub Actions: each refresh commits a new corpus, and that commit triggers a Railway deploy. No step here changes the answer pipeline, the allow-list, or the refresh gate.

**Service:** one Railway service built from a `Dockerfile`, running `src.api.app:app` under uvicorn  
**Repository:** `kavitabasliyal/RAG_Project`, branch `main`  
**Corpus at runtime:** the committed `data/processed/`, `data/index/`, and `data/manifest.json`, baked into the image  
**Refresh:** `.github/workflows/daily-ingest.yml` commits the corpus, and Railway autodeploys that commit

---

## 1. Deployment Rules

1. The deployed service only serves the corpus. It never fetches Groww pages or rebuilds the index.
2. The corpus reaches Railway through git. A refresh is live only after the refresh gate passes and the commit deploys.
3. `GROQ_API_KEY` is stored only as a sealed Railway variable. It is never committed and never written into the `Dockerfile`.
4. Run one replica with one process. The corpus lock and the Groq usage counter are per process.
5. `POST /api/ingest` must stay unreachable from the internet.
6. Query logging stays off (`QUERY_LOGGING=false`). If it is turned on, it records only the route and scheme id.
7. Do not attach a Railway volume. A volume mounted on `/app/data` would hide the new corpus in every later image, and any volume adds downtime to each deploy.

### 1.1 Target Architecture

```mermaid
flowchart LR
    GA[GitHub Actions daily-ingest 05:00 UTC] -->|commit data/ if gate passes| GH[GitHub repo main]
    Dev[Developer push] --> GH
    GH -->|autodeploy on commit| B[Railway build from Dockerfile]
    B -->|image with CPU torch, BGE model, corpus| R[Railway service, Singapore]
    U[User browser] -->|HTTPS| E[Railway edge]
    E --> R
    R -->|optional, after retrieval| Groq[Groq API]
```

### 1.2 What the Service Reads and Writes

| Path in the container | Source | At runtime |
|---|---|---|
| `/app/config/sources.json` | git | Read |
| `/app/data/processed/` | git (refresh commit) | Read |
| `/app/data/index/` | git (refresh commit) | Copied to `/tmp/faq-index-*`, and Chroma reads that copy |
| `/app/data/manifest.json` | git (refresh commit) | Read by `/api/health` and retrieval |
| `/app/src/ui/static/` | git | Served at `/` |
| `/app/data/groq_usage.json` | created at runtime | Written by the Groq quota guard; reset on every deploy or restart |
| `/opt/huggingface/` | downloaded at build time | BGE model weights, about 130 MB |

`data/raw/` is not committed and is not used when serving.

---

## 2. Sizing and Railway Plan

The local API process measured about **550 MB resident memory after answering questions** (peak about 615 MB). Almost all of that is PyTorch plus the `BAAI/bge-small-en-v1.5` model loaded by `sentence-transformers`. Expect a similar figure on Linux with CPU-only torch.

| Railway plan | Max RAM per service | Fit |
|---|---|---|
| Free | 0.5 GB | Not suitable. Below the measured footprint |
| Trial | 1 GB | Usable for a short test only. Little headroom, and the $5 credit is one-time |
| Hobby | 48 GB | **Recommended.** $5 per month, which includes $5 of usage |
| Pro | 1 TB | Only needed for team collaboration |

**Expected cost:** Railway bills for what the service uses. RAM is $10 per GB per month and CPU is $20 per vCPU per month. At about 0.55 GB held all month, RAM alone is about $5.50, and CPU for this traffic should be small. Budget roughly **$6 to $8 per month** for an always-on service. Builds are free, so the daily rebuild adds no cost.

Check current prices at [Railway pricing](https://docs.railway.com/pricing/plans) before you create the service.

**Region:** Southeast Asia Metal (Singapore), the closest Railway region to users in India.

**Workers and replicas:** one replica and one uvicorn worker. FastAPI runs the sync endpoints in a thread pool, which is enough for this traffic. More workers would load the model once per worker and split the corpus lock and quota counter.

**Serverless:** leave it off at launch. It puts the service to sleep after 5 to 10 idle minutes and can lower the bill, but the first request after a sleep waits for the container and the model to load and may return a 502. Turn it on later if cost matters more than that delay.

**Optional cost reduction:** query embedding could move off PyTorch, for example to an ONNX runtime build of the same BGE model, to cut memory. That is a code change that needs a full re-index and a rerun of the retrieval evals. It is out of scope for the first deployment.

---

## 3. Phase A: Prepare the Repository

**Goal:** Add a `Dockerfile` so Railway builds a predictable image, and retire the Render setup.

### Tasks

1. Pull the latest corpus and confirm the working tree is clean:
   ```bash
   git checkout main
   git pull
   git status
   ```
2. Confirm that `.env`, `.venv/`, `data/raw/*`, and `data/groq_usage.json` are ignored in `.gitignore`, and that `.gitattributes` marks `data/index/**` as binary. Both are already in place.
3. Run the full test suite: `pytest -q`.
4. Add `Dockerfile` at the repo root (done; section 3.1). The name must start with a capital `D` for Railway to detect it.
5. Add `.dockerignore` at the repo root (done; section 3.2).
6. Remove `render.yaml`, and update the Render references in `README.md`, `.gitignore`, and `.gitattributes` (done).
7. If Docker is available locally, build and smoke-test the image (section 3.3).
8. Commit and push to `main`.

Do not add `railway.toml` or `railway.json`. Railway has deprecated that config format and new services cannot use it. Service settings go in the Railway dashboard (section 4).

### 3.1 Dockerfile

A `Dockerfile` is used instead of Railway's default Railpack builder because Railpack would install `requirements.txt` directly and pull in the CUDA build of torch.

```dockerfile
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/opt/huggingface \
    HF_HUB_DISABLE_TELEMETRY=1 \
    ANONYMIZED_TELEMETRY=False \
    OMP_NUM_THREADS=2 \
    MKL_NUM_THREADS=2

WORKDIR /app
RUN useradd --create-home --uid 10001 app

# CPU-only torch first: the default Linux wheel pulls several GB of CUDA packages.
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu
COPY requirements.txt .
RUN pip install -r requirements.txt

# Bake the embedding model into the image.
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-en-v1.5')" \
    && chown -R app:app /opt/huggingface

# Runtime only: a missing model cache fails loudly instead of downloading.
ENV HF_HUB_OFFLINE=1

COPY --chown=app:app config ./config
COPY --chown=app:app src ./src
# Copied last so the daily refresh only rebuilds this layer.
COPY --chown=app:app data/processed ./data/processed
COPY --chown=app:app data/index ./data/index
COPY --chown=app:app data/manifest.json ./data/manifest.json
# The Groq quota guard writes data/groq_usage.json here.
RUN chown app:app /app/data

USER app

CMD ["python", "-m", "src.api.serve"]
```

`src/api/serve.py` loads the embedding model and then starts uvicorn on `0.0.0.0:$PORT` with one worker and `proxy_headers=False`.

Why each setting:

| Setting | Reason |
|---|---|
| `python:3.12-slim` | Matches the local `.venv` and the workflow's Python 3.12 |
| CPU-only torch first | Avoids several GB of CUDA packages. This matches the daily refresh workflow |
| Model download in the build | The service never depends on Hugging Face at runtime |
| `HF_HUB_OFFLINE=1` after the download | The build can still download the model, and the running container cannot |
| `chromadb==1.5.9` (from `requirements.txt`) | The committed index must open with the same Chroma version that built it |
| `data/` copied last | The daily refresh changes only the corpus, so Docker reuses the cached dependency and model layers |
| Non-root `app` user owning `/app/data` | Limits what the process can touch while still letting the quota guard write `data/groq_usage.json` |
| `OMP_NUM_THREADS=2` | Stops torch from starting a thread for every CPU it sees on the host |
| Model loaded before serving | `/api/health` does not load the model by itself. Loading it first means a broken model cache fails the deploy, and the first question is answered quickly |
| `PORT` read from the environment | Railway injects `PORT` and sends traffic and healthchecks to it |
| `proxy_headers=False` | uvicorn uses the real connection address, which is Railway's proxy, so `POST /api/ingest` returns 403 |

### 3.2 .dockerignore

```gitignore
.git
.github
.venv
venv
.env
.cache
.pytest_cache
**/__pycache__
**/*.py[cod]
data/raw
data/groq_usage.json
tests
stitch_mutual_fund_faq_assistant
```

The `Dockerfile` only copies what it needs. This file is a second guard that keeps secrets and local files out of the build context.

### 3.3 Optional Local Image Test

```bash
docker build -t mf-faq-assistant .
docker run --rm -p 8000:8000 -e PORT=8000 -e USE_GROQ=false mf-faq-assistant
```

In a second terminal, `curl -s http://localhost:8000/api/health` should return `status: ok` and `chunk_count: 65`.

### Outputs

- `Dockerfile` and `.dockerignore` committed on `main`
- Render configuration removed

### Exit Criteria

- `git ls-files` lists `Dockerfile`, `data/index/`, `data/processed/`, and `data/manifest.json`, and no `.env`
- `pytest -q` passes
- The latest Daily corpus refresh run on GitHub is green

---

## 4. Phase B: Create the Railway Service

**Goal:** A running service built from the `Dockerfile` and linked to GitHub.

### Tasks

1. In Railway, create a new project and choose to deploy from a GitHub repo. Grant the Railway GitHub App access to `kavitabasliyal/RAG_Project` and select it.
2. Rename the service to `mf-faq-assistant`.
3. Open the **Variables** tab and add the values in section 4.1. Seal `GROQ_API_KEY` from its three-dot menu.
4. Apply the settings in section 4.2 under **Settings**.
5. Review the staged changes and deploy them.
6. Watch the build log for:
   - `Using detected Dockerfile!`
   - CPU-only torch installed from `download.pytorch.org`
   - `chromadb==1.5.9` installed
   - BGE model downloaded into `/opt/huggingface`
7. Wait for the deploy to become active after `/api/health` returns 200.
8. Under **Settings → Networking → Public Networking**, click **Generate Domain**. If Railway asks for a target port, use the same port the app listens on.
9. Add the edge rule in section 4.3.
10. On the workspace **Usage** page, set a compute email alert (for example $8) and a hard limit (for example $15). Reaching the hard limit takes the service offline.

### 4.1 Variables

| Variable | Value |
|---|---|
| `GROQ_API_KEY` | Your key, sealed |
| `GROQ_BASE_URL` | `https://api.groq.com/openai/v1` |
| `GROQ_MODEL` | `openai/gpt-oss-120b` |
| `USE_GROQ` | `true` |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` |
| `QUERY_LOGGING` | `false` |

To launch without Groq, leave out `GROQ_API_KEY` and set `USE_GROQ=false`. Answers are then extractive only.

Railway may suggest variables from `.env.example`. Skip `CHROMA_PATH` and `CORPUS_MANIFEST`; the code uses fixed paths. Do not set `HF_HOME`, `HF_HUB_OFFLINE`, or `PORT` as variables, because the `Dockerfile` and Railway already provide them.

### 4.2 Service Settings

| Setting | Value | Reason |
|---|---|---|
| Source branch | `main` | The refresh workflow commits here |
| Autodeploy | Enabled | Each refresh commit goes live on its own |
| Wait for CI | Off | The refresh workflow has no `push` trigger, and its gate already runs before the commit |
| Watch paths | Empty | A narrow pattern such as `src/**` would skip the daily `data/` commits |
| Builder | Dockerfile | Detected automatically |
| Custom start command | Empty | Railway uses the `CMD` in the `Dockerfile` |
| Pre-deploy command | Empty | Nothing to migrate or rebuild |
| Healthcheck | HTTP, path `/api/health`, timeout 300 seconds | Returns 503 until the index and manifest load, so Railway only switches traffic to a ready instance |
| Restart policy | On Failure, 10 retries | Recovers from a crash |
| Region | Southeast Asia Metal (Singapore) | Closest to users in India |
| Replicas | 1 | One model in memory and one quota counter |
| Replica limits | 2 GB RAM, 2 vCPU | Caps runaway usage with headroom above the measured peak |
| Serverless | Off | Avoids cold starts |
| Volume | None | Keeps the corpus coming from git and deploys free of downtime |

### 4.3 Edge Rule for Ingest

Under **Settings → Edge → Edge Rules**, add a rule that matches **Path** `matches` `/api/ingest*` and uses the **Block** action with status 403. This stops ingest requests at Railway's edge, before they reach the app. The app's own loopback check remains as a second layer.

If your plan has no edge-rule allowance, the loopback check alone still returns 403.

### 4.4 Optional: Infrastructure as Code

Once the service works, you can record its settings in the repo with the Railway CLI:

```bash
railway login
railway link
railway config pull
railway config plan
```

This writes `.railway/railway.ts`. Variable values are imported as `preserve()`, so the Groq key stays on Railway. Do not pass `--include-variables`.

### Outputs

- Live service at `https://<service>.up.railway.app`

### Exit Criteria

- The deployment is active and healthy
- Build time and image size are recorded for later comparison

---

## 5. Phase C: Verify the Deployment

**Goal:** Prove the deployed service behaves like the local one.

### Tasks

Run these against the public URL (`BASE=https://<service>.up.railway.app`):

| Check | Command or action | Expected |
|---|---|---|
| Health | `curl -s $BASE/api/health` | 200, `status: ok`, `chunk_count: 65`, five sources, `last_updated` equal to the committed manifest, `groq_configured` matches the key you set |
| Factual answer | `curl -s -X POST $BASE/api/ask -H "Content-Type: application/json" -d '{"question":"What is the exit load of HDFC Mid Cap Fund Direct Growth?"}'` | `route: factual`, one allow-listed `citation_url`, `last_updated` set |
| Advisory refusal | Ask "Should I invest in HDFC Small Cap Fund?" | `route: refusal`, no URL |
| Performance | Ask "What are the returns of HDFC Large Cap Fund?" | `route: performance`, scheme URL only, no figures |
| PII refusal | Ask a question containing a PAN-like string | `route: pii`, question text not echoed |
| Empty and oversized input | `{"question": ""}` and a 2,001-character question | 400 and 422, input not echoed |
| Ingest locked | `curl -s -o /dev/null -w "%{http_code}" -X POST $BASE/api/ingest` | 403 |
| Ingest locked with a spoofed header | Repeat the ingest check with `-H "X-Forwarded-For: 127.0.0.1"` | 403 |
| UI | Open `$BASE/` on desktop and mobile widths | Welcome message, three examples, disclaimer; an example question renders an answer card |
| Memory | Railway **Metrics** after about 20 questions | Steady below 1 GB, no out-of-memory restarts |
| Logs | Railway **Deploy Logs** | No question text logged; no Hugging Face download at startup |

### Exit Criteria

- Every check in the table passes
- The first question after a deploy answers within a few seconds

---

## 6. Phase D: Connect the Daily Refresh

**Goal:** A passing refresh goes live without manual steps.

The local instruction "git pull and restart the API" becomes automatic: the workflow commits to `main`, and Railway autodeploys that commit. The workflow only commits when the corpus changes and the gate passes, so a failed refresh never reaches Railway. The workflow itself needs no changes.

### Tasks

1. In GitHub **Settings → Actions → General**, confirm that workflows can write to the repo. The existing `chore(data): refresh Groww snapshot` commits show this already works.
2. Start the workflow by hand: **Actions → Daily corpus refresh → Run workflow**.
3. Confirm the run commits `chore(data): refresh Groww snapshot <date>`, or logs "Corpus unchanged".
4. Confirm Railway starts a deploy for that commit and that it becomes active.
5. Check `$BASE/api/health`: `last_updated` should match the new manifest date.
6. Leave the 05:00 UTC (10:30 IST) schedule on. Expect about one deploy per day, because the snapshot date changes daily.

If the commit lands and no deploy starts, open the **Deployments** tab and click **Show Skipped**. Then check that watch paths are empty and that the Railway GitHub App still has access to the repo.

### Exit Criteria

- One scheduled run commits and deploys with no manual steps
- A run that fails the gate leaves the live service unchanged

---

## 7. Operations

### 7.1 Rollback

- **Bad code deploy:** In **Deployments**, open the three-dot menu on the previous good deployment and choose **Rollback**. Then revert the commit on `main` so the next refresh does not bring it back. Rollback restores that deployment's variables too, so check them afterward.
- **Bad corpus that passed the gate:** `git revert` the data commit on `main`. Railway redeploys the previous snapshot. Then fix the extractor before the next scheduled run.
- **Older deployments:** On Hobby, Railway keeps removed images for 72 hours. After that, use **Redeploy**, which rebuilds from the original commit.

### 7.2 Known Limits on Railway

| Limit | Effect | Handling |
|---|---|---|
| Ephemeral filesystem | `data/groq_usage.json` resets on every deploy and restart, so the local quota guard can undercount after a redeploy | Groq still enforces its own limits, and a quota error falls back to the extractive answer. Keeping the counter would need an env override for `USAGE_PATH` and a volume outside `/app/data`. Not needed at launch |
| Daily redeploy | About one build per day from the refresh commit | Zero-downtime deploys behind the healthcheck; cached Docker layers keep the rebuild short |
| Single replica | No redundancy | Acceptable for an FAQ demo; add replicas only after moving the quota counter to shared storage |
| Groq quota | 100 requests per day on the current tier | If traffic outgrows the quota, set `USE_GROQ=false` in **Variables** and deploy the change. The service then serves extractive answers |
| Unpinned dependencies | A full rebuild can pick up newer versions of `torch`, `sentence-transformers`, or `fastapi` | If a deploy breaks after a dependency update, pin the versions from the last good build |
| Usage-based billing | Unexpected traffic raises the bill | Replica limits, email alert, and hard limit from Phase B |

### 7.3 Secrets

- Rotate `GROQ_API_KEY` from the **Variables** tab using the edit option in its three-dot menu. Sealed variables cannot be edited in the Raw Editor. Deploy the staged change to apply it.
- The refresh workflow uses no secrets and never calls Groq.

### 7.4 Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Build is very large or slow | Railpack was used and installed CUDA torch | Confirm the file is named `Dockerfile` at the repo root |
| Healthcheck times out | App is not listening on `PORT`, or the corpus is missing from the image | Clear any custom start command and check that `data/` is committed |
| Container exits at startup with a Hugging Face error | Model cache missing or `EMBEDDING_MODEL` changed | Keep `EMBEDDING_MODEL=BAAI/bge-small-en-v1.5` and check the model download step in the build log |
| `/api/health` returns 503 | Manifest or index failed to load | Read `manifest_error` and `index_exists` in the response |
| `PermissionError` on `groq_usage.json` | `/app/data` is not writable by the `app` user | Check the `chown` lines in the `Dockerfile` |
| 502 from the public domain | Domain target port does not match the app port | Point the domain at the same port the app listens on |

---

## 8. Risks and Mitigations

| Risk | Mitigation |
|---|---|
| Out-of-memory kill on a small plan | Hobby plan; one worker; 2 GB replica limit; watch Metrics in Phase C |
| Build pulls CUDA torch | `Dockerfile` installs CPU torch before `requirements.txt` |
| Chroma version drift breaks the committed index | `chromadb==1.5.9` pinned in `requirements.txt` for both the workflow and Railway |
| Hugging Face unavailable at startup | Model baked into the image; `HF_HUB_OFFLINE=1` at runtime |
| `/api/ingest` exposed | Edge rule, loopback check, and `proxy_headers=False`; verified as 403 in Phase C |
| Stale corpus | Autodeploy on `main`, no watch paths, no volume on `/app/data` |
| Groww layout change | Refresh gate blocks the commit, so the service keeps serving the last good snapshot |
| Line-ending conversion corrupts the index on a Windows commit | `.gitattributes` marks `data/index/**` as binary |
| Unexpected bill | Usage alert and hard limit |

---

## 9. Delivery Checklist

- [ ] `Dockerfile` and `.dockerignore` committed on `main`
- [ ] `render.yaml` removed and Render references updated
- [ ] `pytest -q` passes and the latest refresh run is green
- [ ] Railway service created on the Hobby plan in Singapore
- [ ] `GROQ_API_KEY` set and sealed in Railway only
- [ ] Healthcheck, replica limits, and restart policy configured
- [ ] Public domain generated and `/api/ingest*` edge rule added
- [ ] Usage alert and hard limit set
- [ ] All Phase C checks pass, including `/api/ingest` returning 403
- [ ] One manual refresh run deployed automatically
- [ ] Public URL added to `README.md`
