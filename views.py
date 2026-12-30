"""Plain-JSON views of the record and of decisions. No logic, no I/O beyond
reading the store: shared by the MCP server and the HTTP API so both say
exactly the same thing about her record."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from typing import Any

import agent
import store
from brief import (NG73_HEADING, NG73_SOURCE, NG73_SOURCE_AR, grouped, ng73_count,
                   ng73_not_asked, ng73_unknown, overall, summary_facts)
from schema import NICE, NICE_FAMILY, SUPPLEMENTARY, TrackedItem


def finding(f) -> dict:
    return {"item": f.item.value, "label": f.item.label, "source": f.item.source,
            "presence": f.presence.value, "quote": f.source_quote,
            "cycle_relation": f.cycle_relation.value, "asked": f.asked}


def encounter(e) -> dict:
    return {"date": e.date or None, "date_given": bool(e.date), "clinician": e.clinician,
            "raised": e.raised, "outcome": e.outcome, "examined": e.examined,
            "imaging": e.imaging, "referred": e.referred}


def candidate(c: Any) -> dict:
    """A proposed candidate as given, for showing why it was dropped."""
    if not isinstance(c, dict):
        return {"malformed": repr(c)[:200]}
    return {k: c.get(k) for k in ("item", "presence", "quote", "cycle_relation")}


def said(s: agent.Said | None) -> dict | None:
    return None if s is None else {"en": s.en, "ar": s.ar}


def decision(d: agent.Decision) -> dict:
    return {"action": d.action.value, "rule": d.rule, "rationale": d.rationale,
            "explanation": said(d.explanation), "refused_wait": d.refused_wait,
            "needs_appointment": d.needs_appointment,
            # every action not chosen, with the rule(s) that ruled it out
            "ruled_out": [{"action": r.action.value, "rules": list(r.rules),
                           "reached": r.reached, "reason": said(r.reason)}
                          for r in d.ruled_out],
            "questions": [i.value for i in d.questions], "prompts": list(d.prompts),
            "prompt_items": [i.value if i else None for i in d.prompt_items],
            "dates_for": list(d.dates_for),
            "until": d.until.isoformat() if d.until else None,
            "offer_brief": d.offer_brief,
            "held": [i.value for i in d.held], "held_prompts": list(d.held_prompts),
            "language": d.language,
            # asks left, this one included: the planner run forward (agent.asks_left)
            "remaining": d.remaining,
            "choices": [{"id": c, "prompt": agent.CHOICES[c][d.language],
                         "options": [{"value": v, "label": label[d.language]}
                                     for v, label in agent.CHOICES[c]["options"]]}
                        for c in d.choices]}


GROUP = {NICE: "1.3.1", NICE_FAMILY: "1.3.2", SUPPLEMENTARY: "supplementary"}


def brief_groups(rec, counts: dict) -> list[dict]:
    """The brief as the page shows it, built by brief.grouped: the same
    grouping as the text brief, so the two can never disagree."""
    return [{"group": GROUP[v.source],
             "items": [{"item": item.value, "label": item.label, "entries": [
                 {**finding(e.finding), "times": e.times, "question": e.question}
                 for e in said]} for item, said in v.items],
             "not_asked": [i.value for i in v.not_asked],
             "not_mentioned": [i.value for i in v.not_mentioned]}
            for v in grouped(rec, counts)]


def record(conn: sqlite3.Connection, today: date | None = None,
           sample: bool = False) -> dict:
    """Her record, plus what the page draws from it. Every value is read
    from the store or computed by existing code (agent.cycle, brief.overall),
    never invented here."""
    today = today or date.today()
    rec = store.brief(conn)
    obs = agent.observe(conn, today)
    c = agent.cycle(obs)
    reported, denied, silent = ng73_count(rec)
    not_asked = ng73_not_asked(rec)
    unknown = ng73_unknown(rec)
    about = store.about(conn)
    return {
        # About her, as she gave it ("given"), skipped ("skipped": shown as
        # "not given"), or not yet asked ("unasked"). The page asks once,
        # before the first question, while every field is unasked
        # (rule about.not_yet_asked).
        "about": about,
        "about_asked": any(a["status"] != "unasked" for a in about.values()),
        # The brief's opening line, as values: the page and the text brief
        # word it from the same facts.
        "summary": summary_facts(rec, about, store.encounters(conn, today)),
        "sample": sample,
        "today": today.isoformat(),
        "findings": [finding(f) for f in rec.substantiated()],
        "brief": brief_groups(rec, store.said_counts(conn)),
        "encounters": [encounter(e) for e in store.encounters(conn)],
        "period_starts": store.period_starts(conn),
        "next_appointment": obs.appointment.isoformat() if obs.appointment else None,
        "predicted_period": None if c is None else {
            "start": c.next_start.isoformat(),
            "end": (c.next_start + timedelta(days=agent.PERIOD_DAYS - 1)).isoformat(),
            "cycle_day_today": c.day},
        "criteria": [{"item": i.value, "label": i.label, "group": GROUP[i.source],
                      "presence": overall(rec, i).value} for i in agent.PRIORITY],
        "tally": {"1.3.1": {"reported": reported, "denied": denied, "not_mentioned": silent,
                            "not_asked": not_asked, "unknown": unknown,
                            "of": reported + denied + silent + not_asked + unknown},
                  "1.3.2": overall(rec, TrackedItem.FAMILY_HISTORY).value},
        "guideline": {"heading": NG73_HEADING, "source": NG73_SOURCE,
                      "source_ar": NG73_SOURCE_AR},
        "not_asked_reason": rec.not_asked_reason(),
        "not_asked_choice": rec.not_asked_choice or None,   # which decline she chose
        "sensitive_consent": obs.sensitive_consent,
        # "Have you seen a doctor about this before?": yes | no | skipped | done
        "past_visits": obs.past_visits,
        "female_clinician": obs.female_clinician,
    }
