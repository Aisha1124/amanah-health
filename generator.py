"""Generator: her narrative in, her brief out.

    ┌──────────────────────────────────────────────────────────────────┐
    │  _enforce() IS THE WHOLE SAFETY CLAIM.                           │
    │                                                                  │
    │  Every candidate, from the model or the rules, passes through    │
    │  _enforce() and nothing else reaches the brief. It DROPS:        │
    │    enforce.untracked    item is not one of the twelve ids        │
    │    enforce.not_literal  quote is not literally in her narrative  │
    │  and then runs verifier.verify on what is left (quarantine,      │
    │  on-item, clinical-claim checks). No language model inside.      │
    └──────────────────────────────────────────────────────────────────┘

The literal check here is deliberately stricter than the verifier's
normalised match: same characters, same case, same spacing. A model that
paraphrases her loses the finding. That costs recall, never safety.

    python generator.py    # shows a fabricated finding being dropped
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any

import extract
import safety
import store
import verifier
from brief import (BriefRefused, compose, count_section, findings_section,
                   history_section)
from extract import Model
from schema import ClinicalBrief, Section, Segment, TrackedItem
from verifier import Dropped, Verification

TRACKED_IDS = frozenset(item.value for item in TrackedItem)


# ============================================================================
#  THE SAFETY CLAIM
# ============================================================================

def _enforce(candidates: list[Any], narrative: str) -> Verification:
    """Drop any untracked item and any quote not literally in her narrative."""
    passed: list[Any] = []
    dropped: list[Dropped] = []
    for c in candidates:
        item = c.get("item") if isinstance(c, dict) else None
        quote = c.get("quote") if isinstance(c, dict) else None

        if item not in TRACKED_IDS:
            dropped.append(Dropped(c, "enforce.untracked"))
            continue
        if not isinstance(quote, str) or not quote.strip() or quote not in narrative:
            dropped.append(Dropped(c, "enforce.not_literal"))
            continue

        passed.append(c)

    checked = verifier.verify(passed, narrative)
    return Verification(checked.findings, tuple(dropped) + checked.dropped)

# ============================================================================


@dataclass(frozen=True)
class Generation:
    brief: ClinicalBrief
    dropped: tuple[Dropped, ...]
    used_model: bool


def generate(narrative: str, model: Model | None = None,
             use_default_model: bool = True) -> Generation:
    candidates, used_model = extract.propose(narrative, model, use_default_model)
    checked = _enforce(candidates, narrative)
    return Generation(ClinicalBrief(checked.findings), checked.dropped, used_model)


def render(brief: ClinicalBrief, conn: sqlite3.Connection | None = None) -> str:
    """Her quotes with cyclicity, the NG73 count, then appointment history.

    Raises BriefRefused if the brief's own language makes a claim.
    """
    counts = store.dismissal_counts(conn) if conn else "No appointments recorded."
    encounters = store.encounters(conn) if conn else []
    return compose([findings_section(brief), count_section(brief),
                    history_section(counts, encounters)])


if __name__ == "__main__":
    import os
    import tempfile

    NARRATIVE = ("No pain during sex, but the cramps are unbearable and I "
                 "cannot go to work. "
                 "My periods have hurt every month since I was 14.")

    def stand_in(messages):
        """Not a real model: fabricates on purpose, to show the drop."""
        return json.dumps({"findings": [
            {"item": "deep_dyspareunia", "presence": "reported",
             "quote": "sex is agony every time", "cycle_relation": "unclear"},
            {"item": "stage", "presence": "reported",
             "quote": "the cramps are unbearable", "cycle_relation": "unclear"},
            {"item": "dysmenorrhoea", "presence": "reported",
             "quote": "My periods have hurt every month since I was 14",
             "cycle_relation": "cyclical"},
        ]})

    print("Her narrative:\n  " + NARRATIVE + "\n")
    result = generate(NARRATIVE, model=stand_in)
    print("Dropped by _enforce (stand-in model, fabricating on purpose):")
    for d in result.dropped:
        c = d.candidate
        print(f"  DROPPED {d.reason:<20} {c.get('item')!s:<18} “{c.get('quote')}”")
    print()
    with tempfile.TemporaryDirectory() as tmp:
        conn = store.connect(os.path.join(tmp, "demo.db"))
        store.add_encounter(conn, "2026-03-02", "GP (Dr A)", "painful periods",
                            "told period pain is normal", examined=False,
                            imaging=False, referred=False)
        store.add_encounter(conn, "2026-11-12", "GP (Dr C)", "pain every month",
                            "come back if it gets worse", imaging=False,
                            referred=False)
        told = safety.check("The GP said it might be stage 4").report
        store.add_clinician_report(conn, "2026-03-12", told)
        print(render(result.brief, conn))
        conn.close()

    print("\nA brief where the system itself writes a claim:")
    try:
        compose([findings_section(result.brief),
                 Section("summary", ((Segment("Likely endometriosis"),),))])
    except BriefRefused as refused:
        print(f"  REFUSED {refused}")
