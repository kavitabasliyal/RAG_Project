"""Query debug: Phase 2 retrieval, Phase 3 routing, or one full Phase 4 answer."""

from __future__ import annotations

import argparse

from src.query.pipeline import answer_question
from src.query.phase2 import GROQ_SAMPLE_QUESTIONS, SAMPLE_QUESTIONS, format_debug, run_phase2
from src.query.router import fixed_response, route_question

ROUTE_SAMPLE_QUESTIONS = (
    "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?",
    "Should I invest in this fund?",
    "Which fund is better?",
    "Which is better, HDFC Mid Cap or HDFC Large Cap?",
    "What returns did HDFC Large Cap Fund give last year?",
    "My PAN is ABCDE1234F, what is the exit load?",
    "What is the exit load of SBI Large Cap Fund?",
)


def print_routes() -> None:
    print("Phase 3 routing debug")
    for question in ROUTE_SAMPLE_QUESTIONS:
        decision = route_question(question)
        print()
        print(f"Q: {decision.question or '[withheld: contains PII]'}")
        print(f"route: {decision.route}")
        print(f"scheme: {decision.doc_id or '-'}  section: {decision.section or '-'}")
        print(f"reason: {decision.reason}")
        response = fixed_response(decision)
        if response is None:
            print("reply: -> retrieval")
        else:
            print(f"reply ({response.route}):")
            print("  " + response.render_text().replace("\n", "\n  "))


def print_answer(question: str, *, use_groq: bool) -> None:
    result = answer_question(question, use_groq=use_groq)
    print(f"route: {result.response.route}  source: {result.answer_source}  groq_requests: {result.groq_requests}")
    if result.failures:
        print(f"notes: {'; '.join(result.failures)}")
    print()
    print(result.response.render_text())


def main() -> None:
    parser = argparse.ArgumentParser(description="Query debug")
    parser.add_argument(
        "--groq",
        action="store_true",
        help="Call Groq for a small factual sample after retrieval.",
    )
    parser.add_argument(
        "--routes",
        action="store_true",
        help="Print Phase 3 routing decisions and fixed replies instead of retrieval.",
    )
    parser.add_argument(
        "--ask",
        metavar="QUESTION",
        help="Run one question through the full pipeline. Add --groq to allow Groq generation.",
    )
    args = parser.parse_args()

    if args.routes:
        print_routes()
        return
    if args.ask is not None:
        print_answer(args.ask, use_groq=args.groq)
        return

    print("Phase 2 retrieval debug")
    for question in SAMPLE_QUESTIONS:
        use_groq = args.groq and question in GROQ_SAMPLE_QUESTIONS
        result = run_phase2(question, use_groq=use_groq)
        print()
        print(format_debug(result))


if __name__ == "__main__":
    main()
