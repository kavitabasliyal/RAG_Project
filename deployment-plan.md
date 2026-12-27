# Deployment Plan: Mutual Fund FAQ Assistant on Render

This plan deploys the FastAPI app and its static UI as one Render web service. The daily refresh stays on GitHub Actions: each refresh commits a new corpus, and that commit triggers a Render redeploy. No step here changes the answer pipeline, the allow-list, or the refresh gate.

**Service:** one Render web service (Python runtime) running `uvicorn src.api.app:app`  
**Corpus at runtime:** the committed `data/processed/`, `data/index/`, and `data/manifest.json`  
**Refresh:** `.github/workflows/daily-ingest.yml` commits the corpus, and Render deploys on that commit

---

## 1. Deployment Rules

1. The deployed service only serves the corpus. It never fetches Groww pages or rebuilds the index.
2. The corpus reaches Render through git. A refresh is live only after the refresh gate passes and the commit deploys.
3. `GROQ_API_KEY` is stored only as a Render secret. It is never committed and never appears in `render.yaml`.
4. Run one process per instance. The corpus lock and the Groq usage counter are per process.
5. `POST /api/ingest` must stay unreachable from the internet.
6. Query logging stays off (`QUERY_LOGGING=false`). If it is turned on, it records only the route and scheme id.

### 1.1 Target Architecture

```mermaid
flowchart LR
    GA[GitHub Actions daily-ingest 05:00 UTC] -->|commit data/ if gate passes| GH[GitHub repo main]
    Dev[Developer push] --> GH
    GH -->|auto-deploy on commit| R[Render web service]
    R -->|build: CPU torch, deps, BGE model cache| R
    U[User browser] -->|HTTPS| R
    R -->|optional, after retrieval| Groq[Groq API]
```

### 1.2 What the Service Reads and Writes

| Path | Source | At runtime |
|---|---|---|
| `config/sources.json` | git | Read |
| `data/processed/` | git (refresh commit) | Read |
| `data/index/` | git (refresh commit) | Read by Chroma |
| `data/manifest.json` | git (refresh commit) | Read by `/api/health` and retrieval |
| `data/raw/` | not committed | Not used when serving |
| `data/groq_usage.json` | not committed | Written by the Groq quota guard; reset on every deploy or restart |
| `.cache/huggingface/` | written at build time | BGE model weights, about 130 MB |

---

## 2. Sizing and Render Plan

The local API process measured about **550 MB resident memory after answering questions** (peak about 615 MB). Almost all of that is PyTorch plus the `BAAI/bge-small-en-v1.5` model loaded by `sentence-transformers`. Expect a similar figure on Linux with CPU-only torch.

| Render instance | RAM | Fit |
|---|---|---|
| Free | 512 MB | Not suitable. Below the measured footprint, and it sleeps after idle time, so the first request after a sleep has to wait for the service and the model to load again |
| Starter | 512 MB | Not suitable. Below the measured footprint, so the service is likely to be killed for running out of memory |
| Standard | 2 GB | **Recommended.** Plenty of headroom for one worker and the model |

Check current plan names and prices on Render before you create the service.

**Region:** Singapore, the closest Render region to users in India.

**Workers:** one uvicorn worker. FastAPI runs the sync endpoints in a thread pool, which is enough for this traffic. More workers would load the model once per worker and split the corpus lock and quota counter.

**Optional cost reduction:** to fit a 512 MB instance, query embedding would need to move off PyTorch, for example to an ONNX runtime build of the same BGE model. That is a code change that needs a full re-index and a rerun of the retrieval evals. It is out of scope for the first deployment.

---

## 3. Phase A: Prepare the Repository

**Goal:** Put the project on GitHub with a clean corpus and a Render Blueprint.

### Tasks

1. Initialize git and push to GitHub. The project folder is not a git repo yet, and both Render and the daily refresh need a GitHub repo with `main` as the default branch.
   ```bash
   git init -b main
   git add -A
   git commit -m "Initial commit"
   git remote add origin https://github.com/<owner>/<repo>.git
   git push -u origin main
   ```
2. Before the first commit, confirm that `.env`, `.venv/`, `data/raw/*`, and `data/groq_usage.json` are ignored (they are, in `.gitignore`). Run `git status` and check that no secret is staged.
3. Add `.gitattributes` so Windows line-ending conversion never touches the Chroma files (done):
   ```gitattributes
   data/index/** binary
   ```
4. Rebuild the index from scratch with the API stopped, so `data/index/` holds only the live collection and no segment folders left over from in-place rebuilds (done on 2026-12-27; repeat if the API rebuilds in place again before the first push).
   ```bash
   python -m src.ingest.run_all --clean-index
   python -m src.ingest.verify
   ```
5. Run the full test suite: `pytest -q`.
6. Add `render.yaml` at the repo root (done; contents in section 3.1).
7. Commit and push.

### 3.1 Render Blueprint

```yaml
services:
  - type: web
    name: mf-faq-assistant
    runtime: python
    plan: standard
    region: singapore
    branch: main
    autoDeployTrigger: commit
    buildCommand: >-
      pip install --upgrade pip &&
      pip install torch --index-url https://download.pytorch.org/whl/cpu &&
      pip install -r requirements.txt &&
      python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-en-v1.5')"
    startCommand: HF_HUB_OFFLINE=1 uvicorn src.api.app:app --host 0.0.0.0 --port $PORT --workers 1
    healthCheckPath: /api/health
    envVars:
      - key: PYTHON_VERSION
        value: 3.12.10
      - key: HF_HOME
        value: /opt/render/project/src/.cache/huggingface
      - key: HF_HUB_DISABLE_TELEMETRY
        value: "1"
      - key: EMBEDDING_MODEL
        value: BAAI/bge-small-en-v1.5
      - key: GROQ_API_KEY
        sync: false
      - key: GROQ_BASE_URL
        value: https://api.groq.com/openai/v1
      - key: GROQ_MODEL
        value: openai/gpt-oss-120b
      - key: USE_GROQ
        value: "true"
      - key: QUERY_LOGGING
        value: "false"
```

Why each setting:

| Setting | Reason |
|---|---|
| CPU-only torch first | The default Linux torch wheel pulls several GB of CUDA packages. This matches the daily refresh workflow. |
| Model download in the build | The first question after a deploy does not wait on Hugging Face, and a Hugging Face outage cannot break a running service. |
| `HF_HOME` inside the project folder | Render keeps the project folder from the build into the running service, so the downloaded model is still there at runtime. |
| `HF_HUB_OFFLINE=1` in the start command only | The build still downloads the model. At runtime a missing cache fails loudly instead of quietly downloading. |
| `PYTHON_VERSION=3.12.10` | Matches the local `.venv` and the workflow's Python 3.12. |
| `chromadb==1.5.9` (from `requirements.txt`) | The committed index must open with the same Chroma version that built it. |
| `healthCheckPath: /api/health` | Returns 503 until the index and manifest load, so Render only switches traffic to a ready instance. |
| `GROQ_API_KEY` with `sync: false` | Render asks for the value when you create the Blueprint, and it is never stored in git. |

Do not set `FORWARDED_ALLOW_IPS="*"` or pass `--forwarded-allow-ips '*'`. With the default setting, uvicorn sees Render's proxy as the client, so `POST /api/ingest` returns 403. Trusting all forwarded headers would let a caller send a fake `X-Forwarded-For: 127.0.0.1` and pass the loopback check.

### Outputs

- GitHub repo with `main`, `.gitattributes`, `render.yaml`, and a clean `data/index/`

### Exit Criteria

- `git ls-files` lists `data/index/`, `data/processed/`, `data/manifest.json`, and no `.env`
- `pytest -q` passes
- The refresh gate passes on the committed corpus

---

## 4. Phase B: Create the Render Service

**Goal:** A running service built from the Blueprint.

### Tasks

1. In Render, choose **New → Blueprint** and connect the GitHub repo. Render reads `render.yaml`.
2. When prompted, enter `GROQ_API_KEY`. To launch without Groq, leave the key empty and set `USE_GROQ=false`. Answers are then extractive only.
3. Apply the Blueprint and watch the build log for:
   - CPU-only torch installed from `download.pytorch.org`
   - `chromadb==1.5.9` installed
   - BGE model downloaded into `.cache/huggingface`
4. Wait for the deploy to go live after `/api/health` returns 200.

### Outputs

- Live service at `https://<service>.onrender.com`

### Exit Criteria

- Deploy status is Live
- Build time and image size are recorded for later comparison

---

## 5. Phase C: Verify the Deployment

**Goal:** Prove the deployed service behaves like the local one.

### Tasks

Run these against the public URL (`BASE=https://<service>.onrender.com`):

| Check | Command or action | Expected |
|---|---|---|
| Health | `curl -s $BASE/api/health` | 200, `status: ok`, `chunk_count: 65`, five sources, `last_updated` equal to the committed manifest, `groq_configured` matches the key you set |
| Factual answer | `curl -s -X POST $BASE/api/ask -H "Content-Type: application/json" -d '{"question":"What is the exit load of HDFC Mid Cap Fund Direct Growth?"}'` | `route: factual`, one allow-listed `citation_url`, `last_updated` set |
| Advisory refusal | Ask "Should I invest in HDFC Small Cap Fund?" | `route: refusal`, no URL |
| PII refusal | Ask a question containing a PAN-like string | `route: pii`, question text not echoed |
| Empty and oversized input | `{"question": ""}` and a 2,001-character question | 400 and 422, input not echoed |
| Ingest locked | `curl -s -o /dev/null -w "%{http_code}" -X POST $BASE/api/ingest` | 403 |
| UI | Open `$BASE/` | Welcome message, three examples, disclaimer; an example question renders an answer card |
| Memory | Render Metrics after about 20 questions | Steady below 1 GB, no out-of-memory restarts |
| Logs | Render Logs | No question text logged; no Hugging Face download at startup |

### Exit Criteria

- Every check in the table passes
- The first question after a deploy answers within a few seconds (the model loads on the first query, not at startup)

---

## 6. Phase D: Connect the Daily Refresh

**Goal:** A passing refresh goes live without manual steps.

The local instruction "git pull and restart the API" becomes automatic: the workflow commits to `main`, and Render auto-deploys that commit. The workflow only commits when the corpus changes and the gate passes, so a failed refresh never reaches Render.

### Tasks

1. In GitHub **Settings → Actions → General**, allow workflows to write to the repo, or confirm that the workflow's `permissions: contents: write` is not blocked by org policy.
2. Start the workflow by hand: **Actions → Daily corpus refresh → Run workflow**.
3. Confirm the run commits `chore(data): refresh Groww snapshot <date>`, or logs "Corpus unchanged".
4. Confirm Render starts a deploy for that commit and goes live.
5. Check `$BASE/api/health`: `last_updated` should match the new manifest date.
6. Leave the 05:00 UTC (10:30 IST) schedule on. Expect about one deploy per day, because the snapshot date changes daily.

### Exit Criteria

- One scheduled run commits and deploys with no manual steps
- A run that fails the gate leaves the live service unchanged

---

## 7. Operations

### 7.1 Rollback

- **Bad code deploy:** Render dashboard → Events → roll back to the previous deploy, then revert the commit on `main` so the next refresh does not bring it back.
- **Bad corpus that passed the gate:** `git revert` the data commit on `main`. Render redeploys the previous snapshot. Then fix the extractor before the next scheduled run.

### 7.2 Known Limits on Render

| Limit | Effect | Handling |
|---|---|---|
| Ephemeral filesystem | `data/groq_usage.json` resets on every deploy and restart, so the local quota guard can undercount after a redeploy | Groq still enforces its own limits, and a quota error falls back to the extractive answer. A Render persistent disk would keep the counter, but `USAGE_PATH` is hard-coded and would need an env override, and attaching a disk turns off zero-downtime deploys. Not needed at launch. |
| Daily redeploy | About one build per day from the refresh commit | Zero-downtime deploys behind the health check; build uses Render's pip cache |
| Single instance | No redundancy | Acceptable for an FAQ demo; scale to two instances only after moving the quota counter to shared storage |
| Groq quota | 100 requests per day on the current tier | If traffic outgrows the quota, set `USE_GROQ=false` in Render → Environment. The service restarts and serves extractive answers; no code change is needed |

### 7.3 Secrets

- Rotate `GROQ_API_KEY` in Render → Environment. Saving the change restarts the service.
- The refresh workflow uses no secrets and never calls Groq.

---

## 8. Risks and Mitigations

| Risk | Mitigation |
|---|---|
| Out-of-memory kill on a small instance | Standard plan; one worker; watch Metrics in Phase C |
| Build pulls CUDA torch and times out | CPU torch installed before `requirements.txt` |
| Chroma version drift breaks the committed index | `chromadb==1.5.9` pinned in `requirements.txt` for both the workflow and Render |
| Hugging Face unavailable at startup | Model cached during the build; `HF_HUB_OFFLINE=1` at runtime |
| `/api/ingest` exposed | Loopback check plus default uvicorn proxy trust; verified as 403 in Phase C |
| Groww layout change | Refresh gate blocks the commit, so the service keeps serving the last good snapshot |
| Line-ending conversion corrupts the index on a Windows commit | `.gitattributes` marks `data/index/**` as binary |

---

## 9. Delivery Checklist

- [ ] Repo on GitHub, default branch `main`
- [ ] `.gitattributes` and `render.yaml` committed
- [ ] Clean index rebuilt and refresh gate passing
- [ ] Render Blueprint applied on the Standard plan in Singapore
- [ ] `GROQ_API_KEY` set in Render only
- [ ] All Phase C checks pass, including `/api/ingest` returning 403
- [ ] One manual refresh run deployed automatically
- [ ] Public URL added to `README.md`
