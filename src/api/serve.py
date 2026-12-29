"""Production entry point: warm the embedding model, then serve the API on $PORT."""

from __future__ import annotations

import os

import uvicorn

from src.ingest.embed import load_embedding_model

DEFAULT_PORT = 8000


def main() -> None:
    # /api/health does not load the model, so load it here before the service accepts traffic.
    load_embedding_model()
    uvicorn.run(
        "src.api.app:app",
        host="0.0.0.0",
        port=int(os.environ.get("PORT") or DEFAULT_PORT),
        # One process: the corpus lock and the Groq usage counter are per process.
        workers=1,
        # Ignore X-Forwarded-For so a spoofed header cannot pass the /api/ingest loopback check.
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
