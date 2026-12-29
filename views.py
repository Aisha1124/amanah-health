"""Plain-JSON views of the record and of decisions. No logic, no I/O beyond
reading the store: shared by the MCP server and the HTTP API so both say
exactly the same thing about her record."""

from __future__ import annotations

import sqlite3
from typing import Any

import agent
import store


def finding(f) -> dict:
    return {"item": f.item.value, "label": f.item.label, "source": f.item.source,
            "presence": f.presence.value, "quote": f.source_quote,
            "cycle_relation": f.cycle_relation.value}


def encounter(e) -> dict:
    return {"date": e.date or None, "date_given": bool(e.date), "clinician": e.clinician,
            "raised": e.raised, "outcome": e.outcome, "examined": e.examined,
            "imaging": e.imaging, "referred": e.referred}


def candidate(c: Any) -> dict:
    """A proposed candidate as given, for showing why it was dropped."""
    if not isinstance(c, dict):
        return {"malformed": repr(c)[:200]}
    return {k: c.get(k) for k in ("item", "presence", "quote", "cycle_relation")}


def decision(d: agent.Decision) -> dict:
    return {"action": d.action.value, "rule": d.rule, "rationale": d.rationale,
            "questions": [i.value for i in d.questions], "prompts": list(d.prompts),
            "dates_for": list(d.dates_for),
            "until": d.until.isoformat() if d.until else None,
            "offer_brief": d.offer_brief}


def record(conn: sqlite3.Connection, as_of=None) -> dict:
    return {"findings": [finding(f) for f in store.brief(conn).substantiated()],
            "encounters": [encounter(e) for e in store.encounters(conn, as_of)],
            "period_starts": store.period_starts(conn)}
