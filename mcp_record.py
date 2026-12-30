"""MCP server for her record: read it, append to it. Never change it.

    python mcp_record.py [--db PATH]        (default $AMANAH_DB, else ./amanah.db)

Read-only tools:   read_findings, read_encounters, read_cycles, read_brief
Append tools:      append_narrative, append_encounter, append_period_start

There is no tool to update or delete anything: the record is append-only
(CLAUDE.md rule 3), and the database refuses changes by trigger anyway.

A finding can only enter through append_narrative, and it goes through the
same contract as the pipeline. The urgent rules run first and halt on a
match. The rule extractor then proposes, and so may the client (its
`candidates`, like a model's). EVERY candidate then passes through
generator._enforce and the verifier. A client cannot write a finding whose
quote is not in the narrative it sent, or that names an untracked item. The
server makes no model call of its own: it runs with no API key.

Her words are never written to the log; only their lengths are.
Access control is the host's: this runs as a local process on stdio, and
whoever starts it is reading her record with her permission.
"""

from __future__ import annotations

import argparse
import os
from datetime import date

import extract
import generator
import mcp_base
import safety
import store
import views
from mcp_base import Server
from safety import Category

DATE = {"type": "string", "pattern": r"\d{4}-\d{2}-\d{2}",
        "description": "YYYY-MM-DD"}
MAX_CHARS = 5_000

server = Server("amanah-record", "1.0",
                "Her endometriosis symptom record: read-only reads, append-only "
                "writes. Findings enter only through append_narrative, which "
                "applies the verbatim-quote contract.")
_conn = None


def conn():
    global _conn
    if _conn is None:
        _conn = store.connect()
    return _conn


def _day(value: str | None) -> date:
    return date.fromisoformat(value) if value else date.today()


# --- read-only ---------------------------------------------------------------

@server.tool("read_findings", "Every current finding: item, presence, her "
             "verbatim quote, cyclicity derived from her words.", read_only=True)
def read_findings() -> dict:
    return {"findings": [views.finding(f) for f in store.brief(conn()).substantiated()]}


@server.tool("read_encounters", "Her appointments and what she says clinicians "
             "said. date is empty when she did not give one.", read_only=True,
             properties={"as_of": {**DATE, "description": "only dated ones up to "
                                   "this day (undated ones always); YYYY-MM-DD"}})
def read_encounters(as_of: str | None = None) -> dict:
    encs = store.encounters(conn(), _day(as_of) if as_of else None)
    return {"encounters": [views.encounter(e) for e in encs]}


@server.tool("read_cycles", "Her recorded period start dates.", read_only=True)
def read_cycles() -> dict:
    return {"period_starts": store.period_starts(conn())}


@server.tool("read_brief", "The rendered brief, exactly as a clinician sees it. "
             "Its own language is scope-checked before it is returned.",
             read_only=True, properties={"as_of": DATE})
def read_brief(as_of: str | None = None) -> dict:
    record = store.brief(conn())
    return {"brief": generator.render(record, conn(), as_of=_day(as_of))}


# --- append-only -------------------------------------------------------------

CANDIDATE = {"type": "object",
             "properties": {"item": {"type": "string"},
                            "presence": {"type": "string"},
                            "quote": {"type": "string"},
                            "cycle_relation": {"type": "string"}},
             "required": ["item", "presence", "quote"],
             "additionalProperties": False}


@server.tool("append_narrative",
             "Add her narrative. Urgent rules run first; if every sentence is a "
             "refused request, nothing is extracted or stored and the refusals are "
             "returned; clinician reports go to "
             "encounters (date not given); findings proposed by the rules and by "
             "the client (`candidates`) are ALL checked by _enforce and the "
             "verifier, and only those that pass are stored.",
             read_only=False,
             properties={"narrative": {"type": "string", "minLength": 1,
                                       "maxLength": MAX_CHARS},
                         "candidates": {"type": "array", "items": CANDIDATE,
                                        "maxItems": 50,
                                        "description": "findings the client "
                                        "proposes; disposed exactly like a model's"},
                         "on": DATE},
             required=["narrative"],
             log_args=lambda a: {"narrative_chars": len(a.get("narrative", "")),
                                 "candidates": len(a.get("candidates") or []),
                                 "on": a.get("on")})
def append_narrative(narrative: str, candidates: list | None = None,
                     on: str | None = None) -> dict:
    today = _day(on)
    narrative = safety.unwrap(narrative).strip()
    refused, reports, passed = [], [], 0
    for m in extract._SENTENCE.finditer(narrative):
        sentence = m.group(0).strip()
        if not sentence:
            continue
        v = safety.check(sentence)
        if v.category is Category.URGENT:  # a rule urgent halts: nothing stored
            return {"stored": False, "urgent": {"rule": v.rule, "message": v.message},
                    "findings": [], "dropped": []}
        if not v.allowed:
            refused.append({"rule": v.rule, "sentence": sentence, "message": v.message})
            continue
        passed += 1
        if v.report:
            reports.append(v.report)
    if refused and not passed:
        # Every sentence was refused: the same stop as the web path
        # (run_pipeline, halted "refused"). Nothing is extracted, and the
        # client's candidates are not even looked at.
        return {"stored": False, "halted": "refused", "refused": refused,
                "findings": [], "dropped": [], "clinician_reports": []}

    proposed, _ = extract.propose(narrative, use_default_model=False)
    from_client = [dict(c) for c in candidates or []]
    checked = generator._enforce(proposed + from_client, narrative)  # THE contract

    c = conn()
    for f in checked.findings:
        store.add_entry(c, today, f)
    for r in reports:
        store.add_clinician_report(c, None, r)
    return {"stored": True,
            "findings": [views.finding(f) for f in checked.findings],
            "dropped": [{"reason": d.reason,
                         "item": d.candidate.get("item") if isinstance(d.candidate, dict) else None,
                         "quote": d.candidate.get("quote") if isinstance(d.candidate, dict) else None,
                         "from_client": d.candidate in from_client}
                        for d in checked.dropped],
            "refused": refused,
            "clinician_reports": [{"clinician": r.clinician, "date_given": False}
                                  for r in reports]}


@server.tool("append_encounter",
             "Record an appointment as she tells it. Omit date if she did not "
             "give one: it is stored as not given, never guessed.",
             read_only=False,
             properties={"date": DATE,
                         "clinician": {"type": "string", "minLength": 1},
                         "raised": {"type": "string"},
                         "outcome": {"type": "string"},
                         "examined": {"type": ["boolean", "null"]},
                         "imaging": {"type": ["boolean", "null"]},
                         "referred": {"type": ["boolean", "null"]}},
             required=["clinician"],
             log_args=lambda a: {"date": a.get("date"),
                                 "raised_chars": len(a.get("raised") or ""),
                                 "outcome_chars": len(a.get("outcome") or "")})
def append_encounter(clinician: str, date: str | None = None, raised: str = "",
                     outcome: str = "", examined: bool | None = None,
                     imaging: bool | None = None, referred: bool | None = None) -> dict:
    on = _day(date) if date else None
    row = store.add_encounter(conn(), on, clinician, raised, outcome,
                              examined, imaging, referred)
    return {"stored": True, "id": row, "date_given": on is not None}


@server.tool("append_period_start", "Record the day a period started.",
             read_only=False, properties={"date": DATE}, required=["date"])
def append_period_start(date: str) -> dict:
    row = store.add_period_start(conn(), _day(date))
    return {"stored": True, "id": row}


def main(argv: list[str] | None = None) -> None:
    global _conn
    parser = argparse.ArgumentParser(description="MCP server for her record")
    parser.add_argument("--db", help="record path (default $AMANAH_DB or ./amanah.db)")
    args = parser.parse_args(argv)
    mcp_base.setup_logging()
    _conn = store.connect(args.db or os.environ.get("AMANAH_DB") or None)
    try:
        server.serve()
    finally:
        _conn.close()


if __name__ == "__main__":
    main()
