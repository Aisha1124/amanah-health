"""One narrative in, one brief out, every stage printed by name.

    guard -> extract -> enforce -> store -> plan -> verify -> render

    python run_pipeline.py "My periods stop me going to work every month."
    python run_pipeline.py --no-model "My periods stop me going to work."
    echo "My periods hurt." | python run_pipeline.py --appointment 2027-02-01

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
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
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


def stage(out: Out, n: int, name: str) -> None:
    out("")
    out(f"== {n}. {name} " + "=" * (60 - len(name)))


def run(narrative: str, conn: sqlite3.Connection, today: date,
        appointment: date | None = None, model: extract.Model | None = None,
        use_default_model: bool = True, out: Out = print) -> int:
    """The whole pipeline. Returns an exit code: 0 brief, 2 rule-urgent stop."""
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
    if appointment and appointment > today and \
            store.next_appointment(conn, today) != appointment:
        store.add_encounter(conn, appointment, safety.UNNAMED_CLINICIAN, "", "")
        out(f"  appointment booked for {appointment}")
    out(f"  {len(checked.findings)} findings and {len(reports)} clinician "
        f"reports appended (append-only record)")

    stage(out, 5, "plan")
    decision = agent.decide(agent.observe(conn, today, last_input=narrative))
    out("  " + agent.show(decision).replace("\n", "\n  "))

    stage(out, 6, "verify")
    record = store.brief(conn)
    sections = [findings_section(record), count_section(record),
                history_section(store.dismissal_counts(conn, today),
                                store.encounters(conn, today))]
    problems = verifier.check_brief(sections)
    out(f"  brief's own language: {len(problems)} problems"
        + "".join(f"\n  {p.reason} in {p.section}: {p.text!r}" for p in problems))

    stage(out, 7, "render")
    out(generator.render(record, conn, as_of=today))
    if warned:
        out("\n  Reminder: the urgent message above was shown first.")
    return 0


def read_stdin() -> str:
    """Her narrative from a pipe, as UTF-8. A byte-order mark (PowerShell
    adds one) is dropped, so it can never end up inside a stored quote."""
    return sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")


def main(argv: list[str] | None = None) -> int:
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
    args = parser.parse_args(argv)
    narrative = (read_stdin() if args.narrative in (None, "-")
                 else args.narrative).lstrip("﻿").strip()
    if not narrative:
        parser.error("no narrative given")
    if not args.no_model:
        eval_guard.load_env()
    conn = store.connect(args.db)
    try:
        return run(narrative, conn, args.today, args.appointment,
                   use_default_model=not args.no_model)
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
