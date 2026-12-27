"""Fetch allow-listed pages and store structured RAG documents. Chunking comes later."""

from src.ingest.documents import extract_all
from src.ingest.fetch import fetch_all


def main() -> None:
    status = fetch_all()
    documents = extract_all()
    print(f"Fetch status: {status['status']}")
    for result in status["results"]:
        marker = "ok" if result["ok"] else "failed"
        extra = f" ({result['error']})" if result.get("error") else ""
        print(f"- {result['doc_id']}: {marker}{extra}")
    print(f"Processed documents: {len(documents)}")
    for document in documents:
        coverage = document.get("coverage") or {}
        present = ", ".join(key for key, value in coverage.items() if value == "present")
        print(f"- {document['doc_id']}: {document['source_url']} @ {document['fetched_at']}")
        print(f"  sections: {len(document.get('sections') or [])}; present facts: {present}")
    print("Stored data/processed/*.json and data/processed/corpus.json. Chunking is not run yet.")


if __name__ == "__main__":
    main()
