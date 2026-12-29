"""Render a ClinicalBrief as plain text: her own words, item by item.

Only verified Findings reach a brief, and the renderer prints nothing but
the twelve item labels, their presence, cyclicity, and her quotes. It has
no field for a diagnosis, a stage, a risk score or medication advice.
"""

from __future__ import annotations

from schema import NICE, ClinicalBrief, CycleRelation, Presence, TrackedItem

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


def render_brief(brief: ClinicalBrief) -> str:
    lines = ["What she has told us, in her own words:"]
    for item in TrackedItem:
        said = [f for f in brief.substantiated() if f.item is item]
        if not said:
            lines.append(f"- {item.label}: not mentioned")
            continue
        lines.append(f"- {item.label}:")
        for f in said:
            cycle = _CYCLE[f.cycle_relation] if f.presence is Presence.REPORTED else ""
            lines.append(f"    {_STATUS[f.presence]}{cycle}, “{f.source_quote}”")
    return "\n".join(lines)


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
