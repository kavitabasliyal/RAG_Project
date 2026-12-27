"""Filesystem locations for ingestion artifacts."""

from src.sources import PROJECT_ROOT

DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
INDEX_DIR = DATA_DIR / "index"
FETCH_STATUS_PATH = RAW_DIR / "fetch_status.json"
CORPUS_PATH = PROCESSED_DIR / "corpus.json"
CHUNKS_PATH = PROCESSED_DIR / "chunks.json"
MANIFEST_PATH = DATA_DIR / "manifest.json"
FACT_COVERAGE_PATH = PROJECT_ROOT / "eval" / "fact-coverage.md"
