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

from typing import Iterable

import verifier
from schema import (HISTORY, NICE, ClinicalBrief, CycleRelation, Line,
                    Presence, Section, Segment, TrackedItem, Voice)
from verifier import BriefViolation

_STATUS = {
    Presence.REPORTED: "reported",
    Presence.DENIED: "denied",
    Presence.NOT_MENTIONED: "not mentioned",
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


def findings_section(brief: ClinicalBrief) -> Section:
    lines: list[Line] = [(_system("What she has told us, in her own words:"),)]
    for item in TrackedItem:
        said = [f for f in brief.substantiated() if f.item is item]
        if not said:
            lines.append((_system(f"- {item.label}: not mentioned"),))
            continue
        lines.append((_system(f"- {item.label}:"),))
        for f in said:
            cycle = _CYCLE[f.cycle_relation] if f.presence is Presence.REPORTED else ""
            lines.append((_system(f"    {_STATUS[f.presence]}{cycle}, "),
                          Segment(f.source_quote, Voice.HER)))
    return Section("findings", tuple(lines))


def render_brief(brief: ClinicalBrief) -> str:
    return compose([findings_section(brief)])


def ng73_count(brief: ClinicalBrief) -> tuple[int, int, int]:
    """(reported, denied, not mentioned) across the NG73 1.3.1 items.

    An item counts as reported if she reported it at least once, denied if
    she only denied it. A count of what she said; it decides nothing.
    """
    reported = denied = 0
    for item in (i for i in TrackedItem if i.source == NICE):
        said = {f.presence for f in brief.substantiated() if f.item is item}
        if Presence.REPORTED in said:
            reported += 1
        elif Presence.DENIED in said:
            denied += 1
    total = sum(1 for i in TrackedItem if i.source == NICE)
    return reported, denied, total - reported - denied


def count_section(brief: ClinicalBrief) -> Section:
    reported, denied, silent = ng73_count(brief)
    total = reported + denied + silent
    return Section("count", ((_system(
        f"{NICE} items: {reported} of {total} reported, {denied} denied, "
        f"{silent} not mentioned. A count of what she said, not an assessment."),),))


def history_section(counts: str, encounters: Iterable) -> Section:
    """Her appointments. The clinician's words are quoted and attributed.

    `encounters` are store.Encounter rows: date, clinician, raised, outcome.
    """
    lines: list[Line] = [(_system(f"Appointment history: {counts}"),)]
    for e in encounters:
        line: list[Segment] = [_system(f"  {e.date}, ")]
        if e.raised.strip():
            line += [_system("she raised "), Segment(e.raised, Voice.HER),
                     _system("; ")]
        line.append(Segment(e.outcome, Voice.CLINICIAN, e.clinician))
        lines.append(tuple(line))
    return Section(HISTORY, tuple(lines))
