"""Eval suite CLI: run the agent on the demo database with a live LLM.

Builds a fresh copy of the demo data, asks every question, compares the values
returned with a reference query, and has a second model judge faithfulness.
Results are written after each case, so an interrupted run can be resumed.

Usage:
    python -m tests.eval.run_eval [--case c1,c2] [--pace 25] [--resume]
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from backend.core.config import get_settings
from backend.core.container import Container
from backend.core.logging import configure_logging
from backend.database.demo import build_demo_database, read_only_url
from backend.models.datasource import load_datasources
from backend.providers.llms.factory import build_llm_provider
from tests.eval.cases import load_default_cases
from tests.eval.evaluator import Evaluator

DEFAULT_OUTPUT = Path("evals/results.json")


class TokenCounter:
    """LLM provider proxy that totals the tokens the agent spends."""

    def __init__(self, inner):
        self._inner = inner
        self.model, self.temperature, self.max_tokens = (
            inner.model,
            inner.temperature,
            inner.max_tokens,
        )
        self.prompt_tokens = self.completion_tokens = 0

    def complete(self, messages, **kwargs):
        response = self._inner.complete(messages, **kwargs)
        self.prompt_tokens += response.usage.get("prompt_tokens", 0)
        self.completion_tokens += response.usage.get("completion_tokens", 0)
        return response

    def complete_json(self, messages, **kwargs):
        from backend.providers.llms.base import parse_json_content

        return parse_json_content(self.complete(messages, **kwargs).content)


def _rate(records: list[dict], key: str) -> list[int]:
    """Return [passed, scored] for a boolean field, ignoring unscored cases."""
    values = [r[key] for r in records if r[key] is not None]
    return [sum(values), len(values)]


def summarize(records: list[dict]) -> dict:
    """Aggregate per-case records into headline numbers."""
    latencies = [r["latency_ms"] for r in records]
    categories = sorted({r["category"] for r in records})
    return {
        "cases": len(records),
        "correct": [sum(r["correct"] for r in records), len(records)],
        "correct_by_category": {
            c: _rate([r for r in records if r["category"] == c], "correct") for c in categories
        },
        "faithful": _rate(records, "faithful"),
        "median_latency_ms": round(statistics.median(latencies)),
        "p90_latency_ms": round(sorted(latencies)[int(0.9 * (len(latencies) - 1))]),
        "avg_retries": round(statistics.mean(r["retries"] for r in records), 2),
        "avg_tokens_per_question": round(statistics.mean(r["tokens"] for r in records)),
    }


def main(argv: list[str] | None = None) -> int:
    """Run the evaluation suite and print the report.

    Args:
        argv: CLI arguments; defaults to ``sys.argv[1:]``.

    Returns:
        Exit code 0 when every case is correct, 1 otherwise.
    """
    parser = argparse.ArgumentParser(description="Evaluate the SQL agent.")
    parser.add_argument("--case", default="", help="Comma-separated case ids (default: all).")
    parser.add_argument("--judge-model", default="openai/gpt-oss-20b")
    parser.add_argument("--pace", type=float, default=0, help="Seconds between cases.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--resume", action="store_true", help="Skip cases already in --output.")
    args = parser.parse_args(argv)

    configure_logging("WARNING")
    settings = get_settings()
    cases = load_default_cases()
    if args.case:
        wanted = {c.strip() for c in args.case.split(",") if c.strip()}
        cases = [c for c in cases if c.id in wanted]
    if not cases:
        print(f"No eval cases matched: {args.case!r}")
        return 1

    database = build_demo_database()
    datasource = load_datasources()[0]
    datasource.url, datasource.dialect = read_only_url(database), "sqlite"
    reference = sqlite3.connect(database)

    def run_reference(sql: str) -> list[tuple]:
        return reference.execute(sql).fetchall()

    llm = TokenCounter(build_llm_provider(api_key=settings.groq_api_key, model=settings.groq_model))
    judge = build_llm_provider(api_key=settings.groq_api_key, model=args.judge_model)
    # No result cache: every case must be answered from scratch.
    container = Container(
        settings=settings.model_copy(update={"cache_enabled": False}),
        datasources=[datasource],
        llm_provider=llm,
    )
    agent = container.get_agent(datasource.id)

    records: list[dict] = []
    if args.resume and args.output.exists():
        records = json.loads(args.output.read_text(encoding="utf-8"))["results"]
    done = {r["id"] for r in records}

    for case in [c for c in cases if c.id not in done]:
        before = llm.prompt_tokens + llm.completion_tokens
        evaluator = Evaluator(
            agent=agent, cases=[case], llm=judge, reference=run_reference, judge_sql=False
        )
        ev = evaluator.run(datasource_id=datasource.id).results[0]
        if ev.error and "rate_limit" in ev.error.lower():
            print(f"Rate limit reached at {case.id}; rerun later with --resume.")
            break
        records.append(
            {
                "id": case.id,
                "category": case.category,
                "question": case.question,
                "sql": ev.sql,
                "plan": ev.plan,
                "summary": ev.summary_text,
                "correct": ev.error is None and ev.row_match,
                "faithful": ev.faithful,
                "latency_ms": ev.latency_ms,
                "retries": ev.retries,
                "tokens": llm.prompt_tokens + llm.completion_tokens - before,
                "error": ev.error,
            }
        )
        report = {
            "model": llm.model,
            "judge_model": args.judge_model,
            "run_date": datetime.now(UTC).date().isoformat(),
            "summary": summarize(records),
            "results": records,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(
            f"[{'OK ' if records[-1]['correct'] else 'FAIL'}] {case.id:<26} "
            f"{ev.latency_ms:>7.0f}ms retries={ev.retries} faithful={ev.faithful}",
            flush=True,
        )
        time.sleep(args.pace)

    if not records:
        return 1
    summary = summarize(records)
    print(json.dumps(summary, indent=2))
    return 0 if summary["correct"][0] == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())
