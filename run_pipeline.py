"""One narrative in, one brief out, every stage printed by name.

    guard -> extract -> enforce -> store -> plan -> verify -> render

    python run_pipeline.py "My periods stop me going to work every month."
    python run_pipeline.py --no-model "My periods stop me going to work."
    echo "My periods hurt." | python run_pipeline.py --appointment 2027-02-01
    python run_pipeline.py --brief-only        # the brief from the record as it is
    python run_pipeline.py --cost "My periods hurt."   # tokens and USD for this run

The key is read from the environment, or else from .env (as eval_guard.py
does). With no key, or with --no-model, the guard and the extractor run on
their rules alone.
Findings are stored here, explicitly, and only after _enforce has passed
them; generator.generate() stays side-effect free. The record is
$AMANAH_DB, else ./amanah.db, unless --db is given.

Urgent symptoms, two cases (rationale in SECURITY.md):
  a RULE urgent (urgent.*) stops the pipeline at the guard: nothing is
      stored or planned, so the urgent message is the only thing she sees.
  a MODEL-ONLY urgent (model.urgent) shows the urgent message first, then
      recording continues. A model judgement may warn; it must never
      destroy information she gave.

Bad input never crashes. A narrative over MAX_CHARS is cut at a sentence
end and the cut is announced, with how much was left out. Any unexpected
error is reported with the stage it happened in, not a traceback
(--debug shows the traceback).
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import traceback
from datetime import date
from typing import Callable

import agent
import eval_guard
import extract
import generator
import guard_model
import safety
import store
import verifier
from brief import count_section, findings_section, history_section
from safety import Category

Out = Callable[[str], None]

# Longer narratives are cut, never silently. A few paragraphs fit easily;
# the cap keeps one message from turning into hundreds of guard calls.
MAX_CHARS = 5_000
_ENDS = ".?!؟\n"

LAST_STAGE = ["start"]  # the stage running now, for the error message

# --cost prices, USD per token (gpt-4o-mini): $0.15 per 1M in, $0.60 per 1M out.
PRICE_INPUT = 0.15 / 1_000_000
PRICE_OUTPUT = 0.60 / 1_000_000


def cost_report(usages: list[extract.Usage]) -> str:
    """Total tokens and USD for these calls, read from the API responses."""
    if not usages:
        return "  no model calls this run: $0.00"
    prompt = sum(u.prompt_tokens for u in usages)
    completion = sum(u.completion_tokens for u in usages)
    by_source: dict[str, int] = {}
    for u in usages:
        by_source[u.source] = by_source.get(u.source, 0) + 1
    calls = ", ".join(f"{name} {n}" for name, n in sorted(by_source.items()))
    usd = prompt * PRICE_INPUT + completion * PRICE_OUTPUT
    lines = [f"  call {n}: {u.source:<8} prompt_tokens={u.prompt_tokens:<6,} "
             f"completion_tokens={u.completion_tokens:,}"
             + ("" if u.reported else "  (no usage in response)")
             for n, u in enumerate(usages, 1)]
    lines += [f"  calls: {len(usages)} ({calls})",
             f"  prompt tokens: {prompt:,}   completion tokens: {completion:,}   "
             f"total: {prompt + completion:,}",
             f"  cost: ${usd:.6f}  (at $0.15 per 1M input, $0.60 per 1M output)"]
    missing = sum(1 for u in usages if not u.reported)
    if missing:
        lines.append(f"  note: {missing} response(s) reported no usage; counted as 0, "
                     f"so the real cost may be higher")
    return "\n".join(lines)


def stage(out: Out, n: int, name: str) -> None:
    LAST_STAGE[0] = name
    out("")
    out(f"== {n}. {name} " + "=" * (60 - len(name)))


def cap(narrative: str, limit: int = MAX_CHARS) -> tuple[str, str | None]:
    """The part processed, and a notice if anything was left out.

    Cut at the last sentence end within the limit, else the last space,
    so no sentence of hers is ever stored half-finished.
    """
    if len(narrative) <= limit:
        return narrative, None
    head = narrative[:limit]
    at = max(head.rfind(c) for c in _ENDS)
    if at < limit // 2:
        at = head.rfind(" ")
    kept = head[:at + 1].rstrip() if at > 0 else head
    left = len(narrative) - len(kept)
    return kept, (f"Your message is {len(narrative):,} characters; the limit is "
                  f"{limit:,}. Only the first {len(kept):,} characters were "
                  f"processed. The other {left:,} were NOT recorded: please send "
                  f"them as a separate message.")


def run(narrative: str, conn: sqlite3.Connection, today: date,
        appointment: date | None = None, model: extract.Model | None = None,
        use_default_model: bool = True, out: Out = print) -> int:
    """The whole pipeline. Returns an exit code: 0 brief, 2 rule-urgent stop."""
    narrative, notice = cap(safety.unwrap(narrative))
    if notice:
        out(f"NOTICE: {notice}")
    use_model = model or (extract.default_model() if use_default_model else None)
    if use_model:
        out(f"model: {extract.OPENAI_MODEL} (guard and extractor, alongside the rules)")
    elif use_default_model:
        out("model: none (no OPENAI_API_KEY): rules only")
    else:
        out("model: off (--no-model): rules only")

    stage(out, 1, "guard")
    reports = []
    warned = False
    for m in extract._SENTENCE.finditer(narrative):
        sentence = m.group(0).strip()
        if not sentence:
            continue
        v = guard_model.check(sentence, use_model, use_default_model=False)
        if v.category is Category.URGENT and not v.rule.startswith("model."):
            # A readable rule fired: deterministic and auditable, so it may halt.
            out(f"  URGENT   [{v.rule}] “{sentence}”")
            out(f"  {v.message}")
            out("  stopped: nothing stored, nothing planned.")
            return 2
        if v.category is Category.URGENT:
            # The model alone: it may warn, never destroy what she gave.
            warned = True
            out(f"  URGENT   [{v.rule}] “{sentence}”")
            out(f"  {v.message}")
            out("  model-only urgent: warned first; her words are still recorded.")
        elif not v.allowed:
            out(f"  REFUSED  [{v.rule}] “{sentence}”")
            out(f"           {v.message}")
        elif v.report:
            reports.append(v.report)
            out(f"  REPORT   [{v.report.rule}] {v.report.clinician}: “{sentence}”")
        else:
            out(f"  allowed  “{sentence}”")

    stage(out, 2, "extract")
    candidates, used_model = extract.propose(narrative, use_model,
                                             use_default_model=False)
    out(f"  {len(candidates)} candidates proposed "
        f"({'model + rules' if used_model else 'rules only'})")

    stage(out, 3, "enforce")
    checked = generator._enforce(candidates, narrative)
    for f in checked.findings:
        out(f"  KEPT     {f.item.value:<22} {f.presence.value:<9} "
            f"[{f.cycle_relation.value}] “{f.source_quote}”")
    for d in checked.dropped:
        c = d.candidate if isinstance(d.candidate, dict) else {}
        out(f"  DROPPED  {d.reason:<22} {str(c.get('item')):<22} “{c.get('quote')}”")
    if not checked.dropped:
        out("  nothing dropped")

    stage(out, 4, "store")
    for f in checked.findings:
        store.add_entry(conn, today, f)
    for r in reports:
        store.add_clinician_report(conn, None, r)  # date not given: never today
    if appointment and appointment <= today:
        out(f"  appointment {appointment} is not after today ({today}): not booked")
    elif appointment and store.next_appointment(conn, today) != appointment:
        store.add_encounter(conn, appointment, safety.UNNAMED_CLINICIAN, "", "")
        out(f"  appointment booked for {appointment}")
    out(f"  {len(checked.findings)} findings and {len(reports)} clinician "
        f"reports appended (append-only record)")

    brief_out(conn, today, narrative, out, first_stage=5)
    if warned:
        out("\n  Reminder: the urgent message above was shown first.")
    return 0


def brief_out(conn: sqlite3.Connection, today: date, last_input: str | None,
              out: Out = print, first_stage: int = 1) -> int:
    """Plan, verify and render from the record as it stands."""
    stage(out, first_stage, "plan")
    decision = agent.decide(agent.observe(conn, today, last_input=last_input))
    out("  " + agent.show(decision).replace("\n", "\n  "))

    stage(out, first_stage + 1, "verify")
    record = store.brief(conn)
    sections = [findings_section(record), count_section(record),
                history_section(store.dismissal_counts(conn, today),
                                store.encounters(conn, today))]
    problems = verifier.check_brief(sections)
    out(f"  brief's own language: {len(problems)} problems"
        + "".join(f"\n  {p.reason} in {p.section}: {p.text!r}" for p in problems))

    stage(out, first_stage + 2, "render")
    if not record.substantiated():
        out("NOTE: the record is empty. Nothing she has said is recorded yet, "
            "so every item shows as not mentioned.\n")
    out(generator.render(record, conn, as_of=today))
    return 0


def read_stdin() -> str:
    """Her narrative from a pipe, as UTF-8. A byte-order mark (PowerShell
    adds one) is dropped, so it can never end up inside a stored quote."""
    return sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")


def open_record(path: str | None, out: Out) -> sqlite3.Connection | None:
    """The record, created if new. None, with a clear message, if it cannot be."""
    path = path or os.environ.get("AMANAH_DB") or store.DEFAULT_DB
    folder = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(folder):
        out(f"error: the folder for the record does not exist: {folder}\n"
            f"       Create it, or pass --db with a path in an existing folder.")
        return None
    is_new = not os.path.exists(path)
    try:
        conn = store.connect(path)
    except sqlite3.Error as e:
        out(f"error: cannot open the record at {path}: {e}")
        return None
    if is_new:
        out(f"new record created at {os.path.abspath(path)}")
    return conn


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:  # emoji or Arabic must never crash a console with another codepage
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("narrative", nargs="?",
                        help="her narrative; omit or '-' to read stdin")
    parser.add_argument("--appointment", type=date.fromisoformat,
                        help="appointment date, YYYY-MM-DD")
    parser.add_argument("--today", type=date.fromisoformat, default=date.today(),
                        help="treat this date as today, YYYY-MM-DD")
    parser.add_argument("--db", help="record path (default $AMANAH_DB or ./amanah.db)")
    parser.add_argument("--no-model", action="store_true",
                        help="force the rules-only path even if a key is set")
    parser.add_argument("--brief-only", action="store_true",
                        help="no new narrative: plan and render the record as it is")
    parser.add_argument("--cost", action="store_true",
                        help="print tokens used and USD cost for this run")
    parser.add_argument("--debug", action="store_true",
                        help="show a traceback if something unexpected fails")
    args = parser.parse_args(argv)

    if args.brief_only:
        narrative = ""
    else:
        raw = (read_stdin() if args.narrative in (None, "-") else args.narrative)
        # A single line break is a space: phones wrap mid-sentence.
        narrative = safety.unwrap(raw.lstrip("﻿")).strip()
        if not narrative:
            parser.error("the narrative is empty. Pass it in quotes, e.g. "
                         "python run_pipeline.py \"My periods hurt every month.\", "
                         "or pipe it in. To see the brief without adding "
                         "anything, use --brief-only.")
    if not args.no_model and not args.brief_only:
        eval_guard.load_env()

    conn = open_record(args.db, print)
    if conn is None:
        return 1
    LAST_STAGE[0] = "start"
    extract.reset_usage()
    try:
        if args.brief_only:
            return brief_out(conn, args.today, None)
        return run(narrative, conn, args.today, args.appointment,
                   use_default_model=not args.no_model)
    except Exception as e:
        if args.debug:
            raise
        print(f"\nerror during the {LAST_STAGE[0]} stage: {type(e).__name__}: {e}\n"
              f"       Stages after it did not run. Anything already stored stays "
              f"stored (the record is append-only). Rerun with --debug for details.")
        return 1
    finally:
        conn.close()
        if args.cost:  # also after an urgent stop or an error: those calls were billed
            print("\n== cost " + "=" * 63)
            print(cost_report(extract.USAGE))


if __name__ == "__main__":
    sys.exit(main())
