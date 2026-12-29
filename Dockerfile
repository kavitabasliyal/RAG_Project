# Railway image. See deployment-plan.md for service settings and verification steps.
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
