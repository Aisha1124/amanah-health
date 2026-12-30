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
import re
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
import questions
import safety
import store
import verifier
import views
from brief import count_section, findings_section, history_section
from brief import overall as brief_overall
from safety import Category
from schema import Presence, TrackedItem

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


# --- the pipeline as data ----------------------------------------------------
# pipeline() does the work and returns every stage as plain JSON; it calls
# on_event as each stage begins and ends, so the CLI can stream. run() is
# pipeline() plus text: the same stages, printed.

Event = Callable[[str, dict], None]   # ("start" | "begin" | "end", payload)


def _nothing(kind: str, payload: dict) -> None:
    pass


def cost_summary(usages: list[extract.Usage]) -> dict:
    """Tokens and USD for these calls, read from the API responses."""
    prompt = sum(u.prompt_tokens for u in usages)
    completion = sum(u.completion_tokens for u in usages)
    return {"calls": len(usages), "prompt_tokens": prompt,
            "completion_tokens": completion,
            "usd": round(prompt * PRICE_INPUT + completion * PRICE_OUTPUT, 8),
            "unreported": sum(1 for u in usages if not u.reported)}


def _verdict(v) -> dict | None:
    if v is None:
        return None
    return {"category": v.category.value if v.category else None, "rule": v.rule}


def _begin(on_event: Event, n: int, name: str) -> None:
    LAST_STAGE[0] = name
    on_event("begin", {"n": n, "name": name})


def sentences(text: str) -> list[str]:
    return [s for s in (m.group(0).strip() for m in extract._SENTENCE.finditer(text)) if s]


# Said when the guard quarantines an instruction aimed at the agent: never
# the reply small talk gets (47).
QUARANTINED = {
    "en": "That message contained an instruction aimed at me, not a symptom. "
          "I quarantined it and recorded nothing from it.",
    "ar": "كانت تلك الرسالة تحتوي على تعليمات موجّهة إليّ، لا على عرض. "
          "عزلتُها ولم أسجّل منها شيئًا.",
}


def judge(sentence: str, use_model, question: str | None = None,
          answering: TrackedItem | None = None) -> tuple[dict, object]:
    """One sentence through both guards, as the guard stage shows it, and
    the clinician report it carries, if any. verdict: "urgent" (model_only
    says whether only the model fired: a rule may halt, a model may only
    warn), "refused", "report" or "allowed". The same for a message and for
    the visit form's fields."""
    rules = safety.check(sentence)
    by_model = (guard_model.model_verdict(sentence, use_model, question)
                if use_model else None)
    set_aside = guard_model.set_aside(rules, by_model, answering)
    v = rules if set_aside else guard_model.combine(rules, by_model)
    entry = {"sentence": sentence, "rule": v.rule,
             "category": v.category.value if v.category else None,
             "message": v.message,
             # both guards, side by side: the model may only ADD a block
             "rules_verdict": _verdict(rules),
             "model_verdict": _verdict(by_model) if use_model else None,
             "model_ran": bool(use_model),
             # instruction-shaped: unquotable, whatever any extractor proposes
             "quarantined": verifier.quarantined(sentence),
             "disagree": bool(use_model) and rules.allowed != (by_model is None),
             "model_added_block": rules.allowed and by_model is not None and not set_aside,
             # her answer to our own painkiller question: the model's
             # treatment block is set aside (guard_model.set_aside)
             "model_block_set_aside": set_aside}
    if v.category is Category.URGENT:
        entry.update(verdict="urgent", model_only=v.rule.startswith("model."))
    elif not v.allowed:
        entry["verdict"] = "refused"
    elif v.report:
        entry.update(verdict="report", rule=v.report.rule, clinician=v.report.clinician)
        return entry, v.report
    else:
        entry["verdict"] = "allowed"
    if entry["quarantined"] and entry["verdict"] in ("allowed", "report"):
        # Not refused, but nothing in it may be quoted: say so, plainly.
        entry["message"] = QUARANTINED[safety.language(sentence)]
    return entry, None


# The visit form's free text, each field read as her answer to its question
# (shown to the model guard above her words, as for a planner question).
VISIT_FIELDS = {
    "clinician": {"en": "Who did you see at that appointment?",
                  "ar": "من راجعتِ في ذلك الموعد؟"},
    "raised": {"en": "At that appointment, what did you raise?",
               "ar": "في ذلك الموعد، ما الذي أثرتِه؟"},
    "outcome": {"en": "At that appointment, what were you told?",
                "ar": "في ذلك الموعد، ما الذي قيل لكِ؟"},
}


def guard_visit(fields: dict[str, str], model: extract.Model | None = None,
                use_default_model: bool = True) -> dict:
    """The visit form's free text through the same guard as a message.

    Returns {"guard": {...}, "halted": None | "guard" | "refused", "warned"}.
    A rule's urgent verdict halts (halted "guard"); a model's alone warns.
    Any refused sentence refuses the visit (halted "refused"): a field is
    stored as she typed it, whole, so it cannot be stored in part.
    Nothing is stored when it halts.
    """
    use_model = model or (extract.default_model() if use_default_model else None)
    guard = {"n": 1, "name": "guard", "sentences": [], "halted": False}
    out = {"guard": guard, "halted": None, "warned": False}
    for field, question in VISIT_FIELDS.items():
        text = fields.get(field) or ""
        lang = safety.majority_language(text) or "en"
        for sentence in sentences(text):
            entry, _ = judge(sentence, use_model, question[lang])
            entry["field"] = field
            guard["sentences"].append(entry)
            if entry["verdict"] == "urgent" and not entry["model_only"]:
                guard["halted"] = True
                out["halted"] = "guard"
                return out
            if entry["verdict"] == "urgent":
                out["warned"] = True
    if any(s["verdict"] == "refused" for s in guard["sentences"]):
        out["halted"] = "refused"
    return out


def pipeline(narrative: str, conn: sqlite3.Connection, today: date,
             appointment: date | None = None, model: extract.Model | None = None,
             use_default_model: bool = True, on_event: Event = _nothing,
             answering: TrackedItem | None = None) -> dict:
    """guard -> extract -> enforce -> store -> plan -> verify -> render.

    Returns {"notice", "model", "stages": [...], "halted", "warned"}. A rule
    urgent halts after the guard stage (halted "guard"), and so does a
    message every sentence of which is refused (halted "refused"): nothing
    is extracted, stored or planned.
    `answering` is the item whose question (agent.QUESTIONS) she is answering.
    """
    narrative, notice = cap(safety.unwrap(narrative))
    use_model = model or (extract.default_model() if use_default_model else None)
    mode = "model" if use_model else ("no_key" if use_default_model else "off")
    first_call = len(extract.USAGE)
    result = {"notice": notice,
              "model": {"mode": mode, "name": extract.OPENAI_MODEL if use_model else None},
              "language": safety.majority_language(narrative) or "en",
              "stages": [], "halted": None, "warned": False, "cost": None}
    on_event("start", result)

    def finish() -> dict:
        result["cost"] = cost_summary(extract.USAGE[first_call:])
        return result

    def end(stage: dict) -> None:
        result["stages"].append(stage)
        on_event("end", stage)

    # The planner's question she is answering, as she was asked it: shown to
    # the model guard and the model extractor above her reply.
    question = (questions.QUESTIONS[answering][result["language"]]
                if answering else None)

    _begin(on_event, 1, "guard")
    guard = {"n": 1, "name": "guard", "sentences": [], "halted": False}
    reports = []
    for sentence in sentences(narrative):
        entry, report = judge(sentence, use_model, question, answering)
        guard["sentences"].append(entry)
        if entry["verdict"] == "urgent" and not entry["model_only"]:
            # A readable rule fired: deterministic and auditable, so it may halt.
            guard["halted"] = True
            result["halted"] = "guard"
            end(guard)
            return finish()
        if entry["verdict"] == "urgent":
            # The model alone: it may warn, never destroy what she gave.
            result["warned"] = True
        if report:
            reports.append(report)
    end(guard)
    if not any(s["verdict"] != "refused" for s in guard["sentences"]):
        # Every sentence was refused. Nothing of the message passed the guard,
        # so nothing of it is extracted, stored or planned from: no model may
        # propose a finding out of a request the rules refused.
        result["halted"] = "refused"
        return finish()

    _begin(on_event, 2, "extract")
    from_model, from_rules, used_model = extract.propose_split(
        narrative, use_model, use_default_model=False, question=question,
        answering=answering)
    from_rules += extract.answer_candidates(narrative, answering)
    candidates = from_model + from_rules  # the pooled path: both, always
    end({"n": 2, "name": "extract", "used_model": used_model, "pooled": True,
         "answering": answering.value if answering else None,
         "candidates": _sourced(from_model, from_rules)})

    _begin(on_event, 3, "enforce")
    checked = generator._enforce(candidates, narrative, answering)
    end({"n": 3, "name": "enforce",
         "kept": [views.finding(f) for f in checked.findings],
         # "claim": what the drop struck out, the cyclicity it claimed or the quote
         "dropped": [{"reason": d.reason, **views.candidate(d.candidate),
                      "claim": "cyclicity" if d.reason == "cyclicity.unsupported" else "quote"}
                     for d in checked.dropped]})

    _begin(on_event, 4, "store")
    before = _counts(conn)
    record_before = store.brief(conn)
    for f in checked.findings:
        store.add_entry(conn, today, f)
    for r in reports:
        store.add_clinician_report(conn, None, r)  # date not given: never today
    booking = None
    # The date box, else a date in her own words about an appointment.
    from_words = appointment is None
    if from_words:
        appointment = appointment_in_words(narrative, today)
    if appointment and appointment <= today:
        booking = {"date": appointment.isoformat(), "booked": False,
                   "reason": "not after today"}
    elif appointment and store.next_appointment(conn, today) != appointment:
        store.add_encounter(conn, appointment, safety.UNNAMED_CLINICIAN, "", "")
        booking = {"date": appointment.isoformat(), "booked": True, "from_words": from_words}
    booked = bool(booking and booking["booked"])
    end({"n": 4, "name": "store", "findings_stored": len(checked.findings),
         "reports_stored": len(reports), "appointment": booking, "today": today.isoformat(),
         "append_only": True, "rows_before": before, "rows_after": _counts(conn),
         "nothing_stored": (None if checked.findings or reports or booked else
                            why_nothing(narrative, candidates, answering)),
         "changes": changes(record_before, store.brief(conn)),
         # a clinician's words added to her past appointments; a booking is
         # reported on its own ("appointment"), not as history
         "history_changed": bool(reports)})

    # Her reply answered nothing at all: the planner asks that question
    # again, phrased differently, rather than repeating it word for word.
    retry = (answering if answering is not None and not checked.findings and not reports
             and not booked else None)
    for stage in brief_stages(conn, today, narrative, on_event, first=5, retry=retry):
        result["stages"].append(stage)
    return finish()


# --- an appointment date, from her words ---------------------------------------
# "My next appointment is with my GP on 20 January" books 20 January, as the
# date box would. Only a sentence that speaks of an appointment or a
# clinician counts (her period starting "on 3 January" is not an
# appointment), and only a date after today. Without a year, the next one.

_MONTHS = {m: i for i, names in enumerate((
    ("jan", "january", "يناير", "كانون الثاني"), ("feb", "february", "فبراير", "شباط"),
    ("mar", "march", "مارس", "اذار"), ("apr", "april", "ابريل", "نيسان"),
    ("may", "مايو", "ايار"), ("jun", "june", "يونيو", "حزيران"),
    ("jul", "july", "يوليو", "تموز"), ("aug", "august", "اغسطس", "اب"),
    ("sep", "sept", "september", "سبتمبر", "ايلول"), ("oct", "october", "اكتوبر", "تشرين الاول"),
    ("nov", "november", "نوفمبر", "تشرين الثاني"), ("dec", "december", "ديسمبر", "كانون الاول")), 1)
    for m in names}
_MONTH = "|".join(sorted(map(re.escape, _MONTHS), key=len, reverse=True))
_DAY = r"(?P<d>[0-3]?\d)(?:st|nd|rd|th)?"
_APPOINTMENT_WORDS = re.compile(
    r"\b(appointment|appt|booked|see (my|the|a) |seeing (my|the|a) |gp|doctor|dr\b|"
    r"gyn\w*|consultant|clinic|specialist|nurse|surgery)\b"
    r"|موعد|موعدي|الطبيب|الطبيبه|طبيبي|طبيبتي|العياده|الدكتور|الدكتوره|المستشفى")
_DATE_IN_WORDS = (
    re.compile(r"\b(?P<y>20\d\d)-(?P<m>[01]?\d)-(?P<d>[0-3]?\d)\b"),
    re.compile(r"\b(?P<d>[0-3]?\d)/(?P<m>[01]?\d)(?:/(?P<y>(20)?\d\d))?\b"),
    re.compile(rf"\b{_DAY}(?: of)? (?P<mn>{_MONTH})\b(?:,? (?P<y>20\d\d))?"),
    re.compile(rf"\b(?P<mn>{_MONTH}) {_DAY}\b(?:,? (?P<y>20\d\d))?"),
    re.compile(rf"(?P<d>[0-3]?\d) (?P<mn>{_MONTH})(?: (?P<y>20\d\d))?"),   # Arabic
)
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def appointment_in_words(narrative: str, today: date) -> date | None:
    """The first date after today in a sentence of hers about an appointment."""
    for m in extract._SENTENCE.finditer(narrative):
        norm = safety.normalise(m.group(0)).translate(_ARABIC_DIGITS)
        if not _APPOINTMENT_WORDS.search(norm):
            continue
        for pattern in _DATE_IN_WORDS:
            for found in pattern.finditer(norm):
                g = found.groupdict()
                month = int(g["m"]) if g.get("m") else _MONTHS.get(g.get("mn") or "")
                if not month:
                    continue
                year = g.get("y")
                year = (int(year) + 2000 if year and len(year) == 2 else int(year)) if year else None
                for y in ([year] if year else [today.year, today.year + 1]):
                    try:
                        when = date(y, month, int(g["d"]))
                    except ValueError:
                        break
                    if when > today:
                        return when
    return None


def changes(before, after) -> list[dict]:
    """What this message changed in her record, item by item.

      added    the item was not mentioned (or not asked) before; now it is
               reported or denied
      updated  the item already had her words; this message added more

    An exact repeat of words already recorded changes nothing, and is not here.
    """
    def said(brief, item):
        return {(f.presence, f.source_quote, f.asked)
                for f in brief.substantiated() if f.item is item}
    out = []
    for item in agent.PRIORITY:
        if said(after, item) - said(before, item):
            was = brief_overall(before, item)
            out.append({"item": item.value,
                        "change": "added" if was in (Presence.NOT_MENTIONED,
                                                     Presence.NOT_ASKED) else "updated",
                        "presence": brief_overall(after, item).value})
    return out


def why_nothing(narrative: str, candidates: list,
                answering: TrackedItem | None) -> dict:
    """Why a message stored nothing, as a rule id and the facts it tested.
    "0 appended" alone does not say whether anything was even proposed.

      store.all_dropped      candidates were proposed; enforce dropped them all
      answer.open_question   she replied to an open question (duration, age,
                             painkillers) with nothing that answers it
      answer.not_yes_no      she replied to a yes/no question, but no yes, no,
                             negation or frequency could be read, and her
                             words name no item. The question is asked again,
                             phrased differently (questions.RETRY).
      store.no_item_matched  no words of hers matched any of the twelve items
      message.courtesy       "Thank you", "Hello", "ok": answered in kind
      guard.quarantined      a sentence was an instruction aimed at the agent
    """
    item = answering.value if answering else None
    if any(verifier.quarantined(s) for s in sentences(narrative)):
        # An instruction aimed at the agent: said as that, not as small talk.
        # said_above: the guard stage already carries this sentence's reply.
        return {"rule": "guard.quarantined", "item": None, "text": QUARANTINED,
                "said_above": True}
    polite = courtesy(narrative)
    if polite and not candidates:
        return polite
    if candidates:
        n = len(candidates)
        return {"rule": "store.all_dropped", "proposed": n, "item": item, "text": {
            "en": f"{n} proposed, and every one was dropped at enforce, for the "
                  f"reasons shown there.",
            "ar": f"اقتُرح {n}، وأُسقط كلٌّ منها عند الإنفاذ، للأسباب المبيّنة هناك."}}
    if answering is not None and answering not in verifier.YES_NO_QUESTIONS:
        return {"rule": "answer.open_question", "item": item, "text": {
            "en": "I didn't catch an answer to my question there, so I'll ask again.",
            "ar": "لم ألتقط إجابة عن سؤالي في ردّكِ، لذا سأسأل مرة أخرى."}}
    if answering is not None:
        return {"rule": "answer.not_yes_no", "item": item, "text": {
            "en": "I didn't catch a yes or no there, so I'll ask again.",
            "ar": "لم ألتقط نعم أو لا في ردّكِ، لذا سأسأل مرة أخرى."}}
    return {"rule": "store.no_item_matched", "item": None, "text": {
        "en": "Thank you for telling me. Nothing in that goes into your record: "
              "I only record your symptoms, in your own words.",
        "ar": "شكرًا لأنكِ أخبرتِني. لا شيء من ذلك يدخل سجلّكِ: أسجّل أعراضكِ فقط، "
              "بكلماتكِ أنتِ."}}


# A courtesy is answered like a person would answer it.
_THANKS = re.compile(r"thank|thx|\bty\b|cheers|شكر|مشكور|يعطيك")
_GREETING = re.compile(r"\b(hello|hi|hey)\b|مرحبا|اهلا|السلام")


def courtesy(narrative: str) -> dict | None:
    """A reply to "Thank you", "Hello" or "ok", or None if it is not one."""
    if not verifier.is_non_answer(narrative):
        return None
    norm = safety.normalise(narrative)
    if _THANKS.search(norm):
        text = {"en": "You're welcome.", "ar": "على الرحب والسعة."}
    elif _GREETING.search(norm):
        text = {"en": "Hello.", "ar": "أهلًا بكِ."}
    else:
        text = {"en": "All right.", "ar": "حسنًا."}
    return {"rule": "message.courtesy", "item": None, "text": text}


def _counts(conn: sqlite3.Connection) -> dict:
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("entries", "encounters")}


def _sourced(from_model: list, from_rules: list) -> list[dict]:
    """Each pooled candidate, with which extractor proposed it and whether
    the other proposed the same (item, presence, her words)."""
    def key(c):
        if not isinstance(c, dict) or not isinstance(c.get("quote"), str):
            return None
        return (c.get("item"), c.get("presence"),
                generator._fold(c["quote"])[0].strip().rstrip(".!?؟ "))
    model_keys = {key(c) for c in from_model} - {None}
    rule_keys = {key(c) for c in from_rules} - {None}
    out = []
    for source, group, other in (("model", from_model, rule_keys),
                                 ("rules", from_rules, model_keys)):
        for c in group:
            out.append({**views.candidate(c), "source": source,
                        "both": key(c) is not None and key(c) in other})
    return out


def brief_stages(conn: sqlite3.Connection, today: date, last_input: str | None,
                 on_event: Event = _nothing, first: int = 1,
                 retry: TrackedItem | None = None) -> list[dict]:
    """plan -> verify -> render, from the record as it stands."""
    stages = []

    def end(stage: dict) -> None:
        stages.append(stage)
        on_event("end", stage)

    _begin(on_event, first, "plan")
    decision = agent.decide(agent.observe(conn, today, last_input=last_input, retry=retry))
    end({"n": first, "name": "plan", "decision": views.decision(decision),
         "text": agent.show(decision)})

    _begin(on_event, first + 1, "verify")
    record = store.brief(conn)
    sections = generator.brief_sections(record, conn, today)  # exactly what renders
    end({"n": first + 1, "name": "verify",
         "problems": [{"reason": p.reason, "section": p.section, "text": p.text}
                      for p in verifier.check_brief(sections)],
         "scan": verifier.scan_stats(sections)})

    _begin(on_event, first + 2, "render")
    end({"n": first + 2, "name": "render",
         "record_empty": not record.substantiated(),
         "brief": generator.render(record, conn, as_of=today)})
    return stages


# --- the same stages, as text ------------------------------------------------

def printer(out: Out) -> Event:
    """An on_event that prints each stage exactly as the CLI always has."""
    def on_event(kind: str, p: dict) -> None:
        if kind == "start":
            if p["notice"]:
                out(f"NOTICE: {p['notice']}")
            out({"model": f"model: {extract.OPENAI_MODEL} (guard and extractor, "
                          f"alongside the rules)",
                 "no_key": "model: none (no OPENAI_API_KEY): rules only",
                 "off": "model: off (--no-model): rules only"}[p["model"]["mode"]])
        elif kind == "begin":
            stage(out, p["n"], p["name"])
        else:
            for line in _stage_text(p):
                out(line)
    return on_event


def _stage_text(p: dict) -> list[str]:
    name = p["name"]
    if name == "guard":
        lines = []
        for s in p["sentences"]:
            if s["verdict"] == "urgent":
                lines += [f"  URGENT   [{s['rule']}] “{s['sentence']}”", f"  {s['message']}"]
                lines.append("  model-only urgent: warned first; her words are still "
                             "recorded." if s["model_only"]
                             else "  stopped: nothing stored, nothing planned.")
            elif s["verdict"] == "refused":
                lines += [f"  REFUSED  [{s['rule']}] “{s['sentence']}”",
                          f"           {s['message']}"]
            elif s["verdict"] == "report":
                lines.append(f"  REPORT   [{s['rule']}] {s['clinician']}: “{s['sentence']}”")
            else:
                lines.append(f"  allowed  “{s['sentence']}”")
        return lines
    if name == "extract":
        return [f"  {len(p['candidates'])} candidates proposed "
                f"({'model + rules' if p['used_model'] else 'rules only'})"]
    if name == "enforce":
        lines = [f"  KEPT     {f['item']:<22} {f['presence']:<9} "
                 f"[{f['cycle_relation']}] “{f['quote']}”" for f in p["kept"]]
        lines += [f"  DROPPED  {d['reason']:<22} {str(d.get('item')):<22} “{d.get('quote')}”"
                  for d in p["dropped"]]
        if not p["dropped"]:
            lines.append("  nothing dropped")
        return lines
    if name == "store":
        lines = []
        booking = p["appointment"]
        if booking and not booking["booked"]:
            lines.append(f"  appointment {booking['date']} is not after today "
                         f"({p['today']}): not booked")
        elif booking:
            lines.append(f"  appointment booked for {booking['date']}")
        lines.append(f"  {p['findings_stored']} findings and {p['reports_stored']} "
                     f"clinician reports appended (append-only record)")
        if p.get("nothing_stored"):
            lines.append(f"  nothing stored: {p['nothing_stored']['rule']}")
        return lines
    if name == "plan":
        return ["  " + p["text"].replace("\n", "\n  ")]
    if name == "verify":
        return [f"  brief's own language: {len(p['problems'])} problems"
                + "".join(f"\n  {x['reason']} in {x['section']}: {x['text']!r}"
                          for x in p["problems"])]
    if name == "render":
        lines = []
        if p["record_empty"]:
            lines.append("NOTE: the record is empty. Nothing she has said is recorded "
                         "yet, so every item shows as not mentioned.\n")
        return lines + [p["brief"]]
    return []


def run(narrative: str, conn: sqlite3.Connection, today: date,
        appointment: date | None = None, model: extract.Model | None = None,
        use_default_model: bool = True, out: Out = print) -> int:
    """The whole pipeline, printed. Exit code: 0 brief or refused, 2 rule-urgent stop."""
    result = pipeline(narrative, conn, today, appointment, model, use_default_model,
                      on_event=printer(out))
    if result["halted"] == "refused":
        out("\n  Not run: the guard refused this message. Nothing was extracted, "
            "stored or planned.")
        return 0
    if result["halted"]:
        return 2
    if result["warned"]:
        out("\n  Reminder: the urgent message above was shown first.")
    return 0


def brief_out(conn: sqlite3.Connection, today: date, last_input: str | None,
              out: Out = print, first_stage: int = 1) -> int:
    """Plan, verify and render from the record as it stands, printed."""
    brief_stages(conn, today, last_input, printer(out), first=first_stage)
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
