"""Render a ClinicalBrief as plain text: her own words, item by item.

Only verified Findings reach a brief, and the renderer prints nothing but
the twelve item labels, their presence, and her quotes. It has no field for
a diagnosis, a stage, a risk score or medication advice.
"""

from __future__ import annotations

from schema import ClinicalBrief, Presence, TrackedItem

_STATUS = {
    Presence.REPORTED: "reported",
    Presence.DENIED: "denied",
    Presence.NOT_MENTIONED: "not mentioned",
}


def render_brief(brief: ClinicalBrief) -> str:
    lines = ["What she has told us, in her own words:"]
    latest = {}
    for f in brief.substantiated():
        latest.setdefault(f.item, f)
    for item in TrackedItem:
        f = latest.get(item)
        if f is None:
            lines.append(f"- {item.label}: not mentioned")
        else:
            lines.append(f"- {item.label}: {_STATUS[f.presence]}, "
                         f"“{f.source_quote}”")
    return "\n".join(lines)
