"""The answer-quality and calculation scorecard (tests/answer_quality_cases.py).

    python scripts/answer_quality_scorecard.py                       # scripted: Citely's own code, no model, no cost
    python scripts/answer_quality_scorecard.py --json /tmp/aq.json   # the same, with every case's scores saved

    python scripts/answer_quality_scorecard.py --real --cases tot-1,pct-1,cov-2 --repeat 1
        # the configured chat model plans and reads (spends real provider quota)

--real reads AZURE_OPENAI_* (or OPENAI_*) from the environment or the repository's .env, and nothing else: no database, Qdrant,
Redis or document store is touched, because the benchmark hands the pipeline its pages directly. It is bounded: at most
MAX_REAL_CASES cases and MAX_REPEAT repeats in one run, and it prints the tokens used. A case whose route is not the whole-document
calculation is scored on routing only (answering it needs a document index, which this harness does not build).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "tests")]

MAX_REAL_CASES = 12
MAX_REPEAT = 3


def _load_model_keys() -> None:
    env = REPO / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            key, _, value = line.partition("=")
            key = key.strip()
            if key.startswith(("AZURE_OPENAI_", "OPENAI_")) and key not in os.environ:
                os.environ[key] = value.strip().strip('"').strip("'")


def run_case(case, chat, router, pipeline):
    """(strategy, result or None, pages) for one case. A calculation case is calculated even when the route is wrong (the person
    can choose the whole-document way themselves), so a routing failure and a calculation failure are scored apart."""
    question = router.resolve(case.question, case.history) if hasattr(router, "resolve") else case.question
    strategy = router.strategy(question)
    if case.document is None:
        return strategy, None, None
    import answer_quality_cases as aq
    name, _ = aq.DOCUMENTS[case.document]
    pages = aq.document_pages(case.document)
    result = pipeline.run(question, [pipeline.Doc("aq-" + case.document, name, pages)], chat)
    return strategy, result, {p["page"]: p["text"] for p in pages}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--real", action="store_true", help="use the configured chat model (spends real quota)")
    parser.add_argument("--cases", default="", help="comma-separated case ids (required with --real)")
    parser.add_argument("--repeat", type=int, default=1, help=f"runs of each case with --real, at most {MAX_REPEAT}")
    parser.add_argument("--json", help="write every case's scores here")
    args = parser.parse_args(argv)

    import answer_quality_cases as aq
    from APP.analysis import pipeline, router

    chosen = [c for c in aq.CASES if not args.cases or c.id in args.cases.split(",")]
    if args.real:
        if not args.cases or len(chosen) > MAX_REAL_CASES or not 1 <= args.repeat <= MAX_REPEAT:
            parser.error(f"--real needs --cases (at most {MAX_REAL_CASES}) and --repeat from 1 to {MAX_REPEAT}")
        _load_model_keys()
        from APP.ai import meter
        from APP.providers.chat import build_default_chat_provider
        chat_provider, used = build_default_chat_provider(), meter.start()
    rows = []
    for case in chosen:
        for attempt in range(args.repeat if args.real else 1):
            chat = chat_provider if args.real else aq.ScriptedChat(case.plan or {}, case.extractor)
            started = time.monotonic()
            try:
                strategy, result, pages = run_case(case, chat, router, pipeline)
                scores = aq.score_case(case, strategy, result, pages)
                error = None
            except Exception as exc:          # noqa: BLE001 — a crash is a failed case, recorded, not a stopped run
                scores, error, result = {axis: False for axis in aq.AXES}, type(exc).__name__, None
            rows.append({"id": case.id, "family": case.family, "attempt": attempt + 1, "scores": scores, "error": error,
                         "claimed_complete": bool(result and result.data and not result.data.get("partial")),
                         "seconds": round(time.monotonic() - started, 2)})
    summary = aq.summarize(rows)
    print(aq.render(summary))
    for row in rows:
        failed = [axis for axis, ok in row["scores"].items() if ok is False]
        if failed or row["error"]:
            print(f"- {row['id']} (run {row['attempt']}): failed {', '.join(failed)}" + (f"; error {row['error']}" if row["error"] else ""))
    if args.real:
        totals = used.totals(("answer", "other", "repair", "rewrite"))
        print(f"\nModel: {getattr(chat_provider, 'chat_model', '?')}. Tokens: {totals.prompt_tokens} in, {totals.completion_tokens} out.")
    if args.json:
        Path(args.json).write_text(json.dumps({"summary": summary, "rows": rows}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
