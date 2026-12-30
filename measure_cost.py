"""Measure what one typical narrative costs with the model on, and record it.

    python measure_cost.py            (needs OPENAI_API_KEY, in the environment or .env)

One fixed three-sentence narrative, on a fresh empty record, through the
real pipeline: the model guard (one call per sentence) and the model
extractor (one call per message). Tokens are read from the API responses
and priced at run_pipeline.PRICE_INPUT / PRICE_OUTPUT. The result is
written to cost_measured.txt, which the README's Measured table cites and
tests/test_49.py reads. Never prints or writes the key.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import date

import eval_guard
import extract
import run_pipeline
import store

NARRATIVE = ("My periods stop me going to work every month. "
             "The ache in my lower belly is there even between periods. "
             "Sex hurts deep inside.")
OUT = "cost_measured.txt"


def commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main() -> int:
    eval_guard.load_env()
    if extract.default_model() is None:
        print("No OPENAI_API_KEY: nothing to measure (the rules-only path costs $0).")
        return 1
    first = len(extract.USAGE)
    with tempfile.TemporaryDirectory() as tmp:
        with closing(store.connect(os.path.join(tmp, "cost.db"))) as conn:
            result = run_pipeline.pipeline(NARRATIVE, conn, date.today())
    usages = extract.USAGE[first:]
    cost = run_pipeline.cost_summary(usages)
    if result["model"]["mode"] != "model" or not cost["calls"]:
        print("The model did not run: nothing recorded.")
        return 1
    text = "\n".join([
        "Amanah Health: cost of one typical narrative, model on",
        f"Measured {date.today().isoformat()} at commit {commit()}, by `python measure_cost.py`.",
        f"Model: {extract.OPENAI_MODEL}, temperature 0. Prices: $0.15 per 1M input tokens, "
        "$0.60 per 1M output tokens (run_pipeline.PRICE_INPUT / PRICE_OUTPUT).",
        "One fresh empty record; the narrative below, three sentences, no question open.",
        "",
        f"narrative: {NARRATIVE}",
        "",
        run_pipeline.cost_report(usages),
        "",
        # Machine-readable: tests/test_49.py reads these, and the README cites USD.
        f"CALLS={cost['calls']}",
        f"PROMPT_TOKENS={cost['prompt_tokens']}",
        f"COMPLETION_TOKENS={cost['completion_tokens']}",
        f"UNREPORTED={cost['unreported']}",
        f"USD={cost['usd']:.6f}",
        "",
    ])
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
