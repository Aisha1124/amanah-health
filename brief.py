"""Render a ClinicalBrief as plain text: her own words, item by item.

Only verified Findings reach a brief, and the renderer prints nothing but
the twelve item labels, their presence, cyclicity, and her quotes. It has
no field for a diagnosis, a stage, a risk score or medication advice.

The brief is built as Sections of Segments, each tagged with who is
speaking. compose() is the only way to text, and it refuses a brief whose
OWN language fails verifier.check_brief. Quoted words, hers or a named
clinician's in the history, are not scanned: they are reported, not claimed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

import questions
import safety
import verifier
from schema import (HISTORY, NICE, NICE_FAMILY, SOURCES,
                    SUPPLEMENTARY, ClinicalBrief, CycleRelation, Finding, Line,
                    Presence, Section, Segment, TrackedItem, Voice)
from verifier import BriefViolation

_STATUS = {
    Presence.REPORTED: "reported",
    Presence.DENIED: "denied",
    Presence.NOT_MENTIONED: "not mentioned",
    Presence.NOT_ASKED: "not asked",
    Presence.UNKNOWN: "she does not know",
}

_CYCLE = {
    CycleRelation.CYCLICAL: " [cyclical]",
    CycleRelation.NON_CYCLICAL: " [not cyclical]",
    CycleRelation.UNCLEAR: "",
}


class BriefRefused(ValueError):
    """The brief's own language makes a claim. Nothing is rendered."""

    def __init__(self, problems: tuple[BriefViolation, ...]):
        self.problems = problems
        super().__init__("; ".join(f"{p.reason} in {p.section}: {p.text!r}"
                                   for p in problems))


def _system(text: str) -> Segment:
    return Segment(text)


def _render(seg: Segment) -> str:
    if seg.voice is Voice.HER:
        return f"“{seg.text}”"
    if seg.voice is Voice.QUESTION:
        return seg.text
    if seg.voice is Voice.CLINICIAN:
        return f"{seg.clinician}: “{seg.text}”"
    return seg.text


def compose(sections: Iterable[Section]) -> str:
    """Sections to text, or BriefRefused. The only way a brief becomes text."""
    sections = tuple(sections)
    problems = verifier.check_brief(sections)
    if problems:
        raise BriefRefused(problems)
    return "\n\n".join("\n".join("".join(_render(s) for s in line)
                                 for line in section.lines)
                       for section in sections)


_GROUP_HEADING = {
    NICE: f"{NICE}:",
    NICE_FAMILY: f"{NICE_FAMILY}, listed separately from the 1.3.1 count:",
    SUPPLEMENTARY: "Supplementary, not NICE criteria:",
}


# --- what the brief shows: display only ------------------------------------
# The record keeps every entry. The brief shows them grouped:
#   - near-duplicate quotes under one item (same presence, same asked, and
#     one quote's words inside the other's, ignoring case and punctuation)
#     become one entry: the fullest quote, and how many times she said it;
#   - an answer to the planner's question shows that question beside it;
#   - items with no answer yet are named together on one line per group.
#     Items she declined keep their own "not asked" line.

@dataclass(frozen=True)
class Entry:
    finding: Finding          # the fullest quote of the group
    times: int                # entries recorded, exact repeats included
    question: str | None      # the question it answered, if it was asked


@dataclass(frozen=True)
class GroupView:
    source: str
    items: tuple[tuple[TrackedItem, tuple[Entry, ...]], ...]
    not_asked: tuple[TrackedItem, ...]
    not_mentioned: tuple[TrackedItem, ...]


def _words(quote: str) -> str:
    return " " + " ".join(re.sub(r"[^\w\s]", " ", safety.normalise(quote)).split()) + " "


def question_for(f: Finding) -> str | None:
    """The fixed question she answered, in the language she answered in."""
    if not f.asked:
        return None
    return questions.QUESTIONS[f.item][safety.majority_language(f.source_quote) or "en"]


def entries(findings, counts: dict | None = None) -> tuple[Entry, ...]:
    """One item's findings, near-duplicates collapsed, in the order she gave them."""
    groups: list[list] = []   # [fullest finding, times]
    for f in findings:
        n = (counts or {}).get((f.item, f.presence, f.source_quote, f.asked), 1)
        w = _words(f.source_quote)
        for g in groups:
            if (g[0].presence, g[0].asked) == (f.presence, f.asked) and \
                    (w in _words(g[0].source_quote) or _words(g[0].source_quote) in w):
                if len(w) > len(_words(g[0].source_quote)):
                    g[0] = f
                g[1] += n
                break
        else:
            groups.append([f, n])
    return tuple(Entry(f, n, question_for(f)) for f, n in groups)


def grouped(brief: ClinicalBrief, counts: dict | None = None) -> tuple[GroupView, ...]:
    out = []
    for source in SOURCES:
        items, not_asked, silent = [], [], []
        for item in (i for i in TrackedItem if i.source == source):
            said = [f for f in brief.substantiated() if f.item is item]
            if said:
                items.append((item, entries(said, counts)))
            elif item in brief.not_asked:
                not_asked.append(item)   # a choice she made, never "not mentioned"
            else:
                silent.append(item)
        out.append(GroupView(source, tuple(items), tuple(not_asked), tuple(silent)))
    return tuple(out)


def findings_section(brief: ClinicalBrief, counts: dict | None = None) -> Section:
    """Each item under the recommendation it is cited from."""
    lines: list[Line] = [(_system("What she has told us, in her own words:"),)]
    for view in grouped(brief, counts):
        lines.append((_system(_GROUP_HEADING[view.source]),))
        for item, said in view.items:
            lines.append((_system(f"- {item.label}:"),))
            for e in said:
                f = e.finding
                cycle = (_CYCLE[f.cycle_relation]
                         if f.presence is Presence.REPORTED else "")
                # "when asked": her answer to the question on this item, not
                # something she raised herself. The words are still hers.
                asked = " when asked," if f.asked else ""
                line = [_system(f"    {_STATUS[f.presence]}{cycle},{asked} "),
                        Segment(f.source_quote, Voice.HER)]
                if e.times > 1:
                    line.append(_system(f" (said {e.times} times)"))
                lines.append(tuple(line))
                if e.question:
                    lines.append((_system("      in answer to: "),
                                  Segment(e.question, Voice.QUESTION)))
        for item in view.not_asked:
            # Silence she chose is not silence: say so, never "not mentioned".
            lines.append((_system(f"- {item.label}: not asked."),))
            lines.append((_system(f"    This question was not put to her "
                                  f"({brief.not_asked_reason()})."),))
        if view.not_mentioned:
            lines.append((_system("- Not mentioned yet: " + "; ".join(
                i.label for i in view.not_mentioned) + "."),))
    return Section("findings", tuple(lines))


def render_brief(brief: ClinicalBrief) -> str:
    return compose([findings_section(brief)])


def ng73_count(brief: ClinicalBrief) -> tuple[int, int, int]:
    """(reported, denied, not mentioned) across the NG73 1.3.1 items.

    An item counts as reported if she reported it at least once, denied if
    she only denied it. A count of what she said; it decides nothing. Items
    she chose not to be asked about are not here: see ng73_not_asked().
    """
    said = [overall(brief, i) for i in TrackedItem if i.source == NICE]
    return (said.count(Presence.REPORTED), said.count(Presence.DENIED),
            said.count(Presence.NOT_MENTIONED))


def ng73_not_asked(brief: ClinicalBrief) -> int:
    """NG73 1.3.1 items she chose not to be asked about. Counted apart."""
    return sum(1 for i in TrackedItem
               if i.source == NICE and overall(brief, i) is Presence.NOT_ASKED)


def ng73_unknown(brief: ClinicalBrief) -> int:
    """NG73 1.3.1 items she was asked about and does not know. Counted apart:
    neither reported, nor denied, nor silence."""
    return sum(1 for i in TrackedItem
               if i.source == NICE and overall(brief, i) is Presence.UNKNOWN)


def overall(brief: ClinicalBrief, item: TrackedItem) -> Presence:
    """Reported if she ever reported it, denied if she only denied it, unknown
    if she only said she does not know; else not asked if she chose that;
    else not mentioned. Her own words always win: if she raises an item
    herself, it is hers, whatever she chose."""
    said = {f.presence for f in brief.substantiated() if f.item is item}
    for presence in (Presence.REPORTED, Presence.DENIED, Presence.UNKNOWN):
        if presence in said:
            return presence
    return Presence.NOT_ASKED if item in brief.not_asked else Presence.NOT_MENTIONED


NG73_HEADING = "NICE NG73 criteria for suspected endometriosis"
NG73_SOURCE = ("NICE guideline NG73, Endometriosis: diagnosis and management, "
               "recommendations 1.3.1 and 1.3.2. Published September 2017, "
               "last updated "
               "November 2024.")
NG73_SOURCE_AR = ("إرشادات NICE رقم NG73، الانتباذ البطاني الرحمي: التشخيص والتدبير، "
                  "التوصيتان 1.3.1 و1.3.2. نُشرت في سبتمبر 2017، وآخر تحديث في نوفمبر 2024.")


def count_section(brief: ClinicalBrief) -> Section:
    reported, denied, silent = ng73_count(brief)
    not_asked = ng73_not_asked(brief)
    unknown = ng73_unknown(brief)
    total = reported + denied + silent + not_asked + unknown
    family = _STATUS[overall(brief, TrackedItem.FAMILY_HISTORY)]
    asked = f", {not_asked} not asked" if not_asked else ""
    known = f", {unknown} she does not know" if unknown else ""
    return Section("count", (
        (_system(NG73_HEADING),),
        (_system(f"{NICE} items: {reported} of {total} reported, {denied} denied, "
                 f"{silent} not mentioned{asked}{known}. A count of what she said, "
                 f"not an assessment."),),
        (_system(f"{NICE_FAMILY}, family history: {family}. Listed separately; "
                 f"not part of the 1.3.1 count."),),
        (_system(NG73_SOURCE),),
    ))


# --- the summary line and "about her" ------------------------------------------
# One line the brief opens with, built only from what is in the record: her
# age as she gave it, her own words for how long, a count of NICE items she
# reported, a count of her dated appointments and whether any recorded an
# examination. Nothing is computed from two answers ("since I was 14" and 21
# is not turned into "seven years"), and nothing is named that she did not
# name: a missing value says "not given".

NICE_ITEMS = tuple(i for i in TrackedItem if i.source == NICE)


def summary_facts(brief: ClinicalBrief, about: dict, encounters: Iterable) -> dict:
    """The values the summary line is made of, each traceable to the record."""
    durations = [f for f in brief.substantiated() if f.item is TrackedItem.SYMPTOM_DURATION
                 and f.presence is Presence.REPORTED]
    dated = [e for e in encounters if e.date]   # undated ones cannot be "prior"
    return {"age": about["age"]["value"],
            "duration": durations[-1].source_quote if durations else None,
            "reported": ng73_count(brief)[0], "of": len(NICE_ITEMS),
            "consultations": len(dated),
            "examined": sum(1 for e in dated if e.examined is True)}


def summary_section(facts: dict) -> Section:
    """e.g. 21. Symptoms: “since I was 14”. 4 of 6 NICE NG73 1.3.1 items
    reported. 3 prior consultations, no examination recorded."""
    line: list[Segment] = [_system(f"{facts['age']}. " if facts["age"] else "Age not given. ")]
    if facts["duration"]:
        line += [_system("Symptoms: "), Segment(facts["duration"], Voice.HER), _system(". ")]
    else:
        line.append(_system("Duration not given. "))
    line.append(_system(f"{facts['reported']} of {facts['of']} {NICE} items reported. "))
    n, k = facts["consultations"], facts["examined"]
    if not n:
        line.append(_system("No prior consultations recorded."))
    else:
        seen = f"{n} prior consultation{'s' if n != 1 else ''}"
        line.append(_system(f"{seen}, examined at {k}." if k
                            else f"{seen}, no examination recorded."))
    return Section("summary", (tuple(line),))


_ABOUT_LABEL = {"name": "name or initials", "age": "age",
                "pregnant": "has been pregnant", "last_period": "first day of last period"}
_ABOUT_STATUS = {"skipped": "not given", "unasked": "not asked"}


def about_section(about: dict) -> Section:
    """Each answer as she gave it, or "not given" when she skipped it."""
    line: list[Segment] = [_system("About her: ")]
    for n, (field, label) in enumerate(_ABOUT_LABEL.items()):
        a = about[field]
        line.append(_system(("; " if n else "") + f"{label}: "))
        if a["status"] != "given":
            line.append(_system(_ABOUT_STATUS[a["status"]]))
        elif field == "name":
            line.append(Segment(a["value"], Voice.HER))   # her words, quoted
        else:
            line.append(_system(a["value"]))
    line.append(_system("."))
    return Section("about", (tuple(line),))


def preference_section(female_clinician: bool | None) -> Section | None:
    """Her stated preference, if she gave one. None means she was not asked."""
    if female_clinician is None:
        return None
    return Section("preferences", ((_system(
        "She would prefer a female clinician." if female_clinician
        else "She has no preference about the clinician's gender."),),))


# Her answer to "Have you seen a doctor about this before?", said as she gave
# it. A skip is a choice, not silence: "not asked", never "none".
PAST_VISITS_LINE = {
    "no": "Past appointments: she said she has not seen a doctor about this before.",
    "skipped": "Past appointments: not asked (she chose to skip this question).",
}


def history_section(counts: str, encounters: Iterable,
                    past_visits: str | None = None) -> Section:
    """Her appointments. The clinician's words are quoted and attributed.

    `encounters` are store.Encounter rows: date, clinician, raised, outcome.
    `past_visits` is her answer to the past-appointments question, if any.
    """
    lines: list[Line] = [(_system(f"Appointment history: {counts}"),)]
    if past_visits in PAST_VISITS_LINE:
        lines.append((_system(PAST_VISITS_LINE[past_visits]),))
    for e in encounters:
        line: list[Segment] = [_system(f"  {e.date or 'date not given'}, ")]
        if e.raised.strip():
            line += [_system("she raised "), Segment(e.raised, Voice.HER),
                     _system("; ")]
        line.append(Segment(e.outcome, Voice.CLINICIAN, e.clinician))
        lines.append(tuple(line))
    return Section(HISTORY, tuple(lines))
