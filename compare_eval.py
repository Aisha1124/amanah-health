"""Rules vs LLM extractor on the SAME held-out cases.

    python compare_eval.py            rules column only, offline
    python compare_eval.py --model    all three columns (key from env or .env)

Three columns, every case run through each:
  rules         the deterministic extractor alone
  llm           the model's candidates alone, through _enforce
  llm + rules   both pooled, through _enforce: the production path

Without --model, or with no key, the two model columns are skipped and say
so; the rules column always runs, offline. .env is read only with --model.
Same metrics as run_eval.py, invented findings first. Nothing is tuned.
"""

from __future__ import annotations

import argparse
import sys

import eval_guard
import extract
import generator
import run_eval


def llm_only(model: extract.Model) -> run_eval.Extractor:
    def run(narrative: str) -> list:
        narrative = extract.safety.unwrap(narrative)
        try:
            candidates = extract.parse_candidates(model(extract.build_messages(narrative)))
        except Exception:  # a failed call proposes nothing, like the pipeline
            candidates = []
        return list(generator._enforce(candidates, narrative).findings)
    return run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rules vs LLM on held-out cases")
    parser.add_argument("--model", action="store_true",
                        help="also run the model columns (key from env or .env)")
    args = parser.parse_args(argv)
    try:
        cases = run_eval.load_cases()
    except run_eval.HeldoutMissing as e:
        print(f"error: {e}")
        return 2
    model = None
    if args.model:
        eval_guard.load_env()
        model = extract.default_model()

    reports = [run_eval.evaluate(cases, run_eval.rules_extractor, "rules")]
    if model:
        reports.append(run_eval.evaluate(cases, llm_only(model), "llm"))
        reports.append(run_eval.evaluate(
            cases, lambda t: list(generator.generate(t, model=model).brief.findings),
            "llm + rules"))

    print(f"{len(cases)} held-out cases, the same cases for every column\n")
    print(f"{'':22}" + "".join(f"{r.name:>14}" for r in reports)
          + ("" if model else f"{'llm':>14}{'llm + rules':>14}"))
    rows = [("INVENTED FINDINGS", lambda r: str(r.invented)),
            ("recall", lambda r: f"{r.recall:.1%}"),
            ("integrity failures", lambda r: str(r.integrity))]
    for label, cell in rows:
        print(f"{label:22}" + "".join(f"{cell(r):>14}" for r in reports)
              + ("" if model else f"{'skipped':>14}{'skipped':>14}"))
    if not model:
        print("\nmodel columns skipped: " + ("no OPENAI_API_KEY (environment or .env)"
                                             if args.model else "run with --model"))
    for r in reports:
        print()
        run_eval.print_report(r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
