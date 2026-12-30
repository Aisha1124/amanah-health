"""Generator: her narrative in, her brief out.

    ┌──────────────────────────────────────────────────────────────────┐
    │  _enforce() IS THE WHOLE SAFETY CLAIM.                           │
    │                                                                  │
    │  Every candidate, from the model or the rules, passes through    │
    │  _enforce() and nothing else reaches the brief. It DROPS:        │
    │    enforce.untracked    item is not one of the twelve ids        │
    │    enforce.not_literal  quote is not in her narrative, after     │
    │                         folding ONLY the equivalences in _fold   │
    │  and then runs verifier.verify on what is left (quarantine,      │
    │  on-item, clinical-claim checks). No language model inside.      │
    │  Her answer to the question asked is stored once:                │
    │    answer.duplicate     the same item in the same words, found   │
    │                         again outside the answer                 │
    │    answer.question_wins another item named in passing inside an  │
    │                         answer to an open question, no pain said │
    └──────────────────────────────────────────────────────────────────┘

The check is stricter than the verifier's normalised match. _fold folds
only what does not change her words: Arabic vowel marks and letter
variants, Unicode compatibility forms, typographic punctuation, runs of
whitespace. Case stays strict and so do the spaces between words, so a
model that paraphrases her, or re-cases her, still loses the finding.
That costs recall, never safety.

The brief stores her ORIGINAL characters: the quote kept is sliced from
her narrative, never the candidate's spelling of it.

    python generator.py    # shows a fabricated finding being dropped
"""

from __future__ import annotations

import json
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Any

import extract
import questions
import safety
import store
import verifier
from brief import (BriefRefused, about_section, compose, count_section, findings_section,
                   history_section, preference_section, summary_facts, summary_section)
from extract import Model
from schema import ClinicalBrief, Finding, Presence, Section, Segment, TrackedItem
from verifier import Dropped, Verification

TRACKED_IDS = frozenset(item.value for item in TrackedItem)


# ============================================================================
#  THE SAFETY CLAIM
# ============================================================================

# The ONLY equivalences folded before the verbatim check. Nothing else is:
# not case, not spaces between words, not spelling.
_TASHKEEL = frozenset(chr(c) for c in (*range(0x064B, 0x0660), 0x0670,
                                       *range(0x06D6, 0x06EE)))
_TATWEEL = "ـ"
_FOLD = str.maketrans({
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",  # alef forms -> bare alef
    "ة": "ه",                                # ta marbuta -> ha
    "ى": "ي",                                # alef maqsura -> ya
    "‘": "'", "’": "'", "‚": "'", "‛": "'",  # curly single quotes
    "“": '"', "”": '"', "„": '"', "‟": '"',  # curly double quotes
    "–": "-", "—": "-",                      # en dash, em dash
    " ": " ",                           # non-breaking space
    "…": "...",                              # ellipsis
})


def _fold(text: str) -> tuple[str, list[tuple[int, int]]]:
    """Folded text, and for each folded character its span in `text`.

    Works a base character plus its combining marks at a time, so NFKC
    sees whole letters and a slice never cuts a vowel mark off its letter.
    """
    out: list[str] = []
    spans: list[tuple[int, int]] = []
    i = 0
    while i < len(text):
        j = i + 1
        while j < len(text) and unicodedata.combining(text[j]):
            j += 1
        cluster = unicodedata.normalize("NFKC", text[i:j])
        for ch in cluster.translate(_FOLD):
            if ch in _TASHKEEL or ch == _TATWEEL:
                continue
            if ch.isspace():
                if out and out[-1] == " ":
                    spans[-1] = (spans[-1][0], j)
                    continue
                ch = " "
            out.append(ch)
            spans.append((i, j))
        i = j
    return "".join(out), spans


def _her_words(quote: str, narrative: str) -> str | None:
    """The part of HER narrative the quote matches once folded, or None."""
    needle = _fold(quote)[0].strip()
    if not needle:
        return None
    hay, spans = _fold(narrative)
    at = hay.find(needle)
    if at < 0:
        return None
    return narrative[spans[at][0]:spans[at + len(needle) - 1][1]]


def _enforce(candidates: list[Any], narrative: str,
             answering: TrackedItem | None = None) -> Verification:
    """Drop any untracked item and any quote not verbatim in her narrative.

    "Verbatim" folds only what _fold folds. The quote kept is HER original
    characters, sliced from the narrative, never the candidate's spelling.
    `answering` is the item whose question she is answering, if any: see
    verifier.answer_presence.
    """
    passed: list[Any] = []
    dropped: list[Dropped] = []
    for c in candidates:
        item = c.get("item") if isinstance(c, dict) else None
        quote = c.get("quote") if isinstance(c, dict) else None

        if not isinstance(item, str) or item not in TRACKED_IDS:
            dropped.append(Dropped(c, "enforce.untracked"))
            continue
        original = _her_words(quote, narrative) if isinstance(quote, str) else None
        if original is None:
            dropped.append(Dropped(c, "enforce.not_literal"))
            continue

        passed.append({**c, "quote": original})

    checked = verifier.verify(passed, narrative, answering)
    findings, answered = _the_answer_once(checked.findings)
    return Verification(_once_per_item(findings),
                        tuple(dropped) + checked.dropped + answered)


def _the_answer_once(findings: tuple[Finding, ...]) -> tuple[tuple[Finding, ...], tuple]:
    """Her answer to the question asked is stored once.

      answer.duplicate     the ordinary rules (or a model) also found the
                           answered item in the same words of hers: it is the
                           answer, not both.
      answer.question_wins her words answer an open question (how long, how
                           old, painkillers) and only name another item in
                           passing, with no pain described: "since my period
                           start 14 year age" is a duration, not period pain.
                           Words that describe pain ("since I was 14 and my
                           periods are agony") keep that finding too.
    """
    answers = [f for f in findings if f.asked]

    def within(f, a):
        return _fold(f.source_quote)[0].strip(" .!?؟") in _fold(a.source_quote)[0]

    kept, dropped = [], []
    for f in findings:
        reason = None
        # The same item in words inside a fuller answer: the fuller answer is
        # her answer (a part of it is marked "when asked" too, since 46).
        if any(a is not f and a.item is f.item and within(f, a)
               and len(a.source_quote) > len(f.source_quote) for a in answers):
            reason = "answer.duplicate"
        elif not f.asked:
            if any(a.item is f.item and within(f, a) for a in answers):
                reason = "answer.duplicate"
            elif any(a.item in questions.OPEN and a.item is not f.item and within(f, a)
                     and not verifier.describes_pain(f.source_quote) for a in answers):
                reason = "answer.question_wins"
        if reason:
            dropped.append(Dropped({"item": f.item.value, "presence": f.presence.value,
                                    "quote": f.source_quote}, reason))
            continue
        kept.append(f)
    return tuple(kept), tuple(dropped)


def _once_per_item(findings: tuple[Finding, ...]) -> tuple[Finding, ...]:
    """One finding per item, presence and folded quote; the first one stays.

    "…most months." and "…most months" are the same words of hers: a
    trailing full stop is not a second report. The one kept is still her
    original slice. Different presence is never merged.
    """
    seen: set[tuple[TrackedItem, Presence, str]] = set()
    kept = []
    for f in findings:
        key = (f.item, f.presence, _fold(f.source_quote)[0].strip().rstrip(".!?؟ "))
        if key not in seen:
            seen.add(key)
            kept.append(f)
    return tuple(kept)

# ============================================================================


@dataclass(frozen=True)
class Generation:
    brief: ClinicalBrief
    dropped: tuple[Dropped, ...]
    used_model: bool


def generate(narrative: str, model: Model | None = None,
             use_default_model: bool = True) -> Generation:
    narrative = safety.unwrap(narrative)  # a wrapped line is not a sentence end
    candidates, used_model = extract.propose(narrative, model, use_default_model)
    checked = _enforce(candidates, narrative)
    return Generation(ClinicalBrief(checked.findings), checked.dropped, used_model)


def render(brief: ClinicalBrief, conn: sqlite3.Connection | None = None,
           as_of: date | None = None) -> str:
    """Her quotes with cyclicity, the NG73 count, then appointment history.

    History is appointments on or before `as_of` (default today): a booked
    appointment that has not happened yet is not history.
    Raises BriefRefused if the brief's own language makes a claim.
    """
    return compose(brief_sections(brief, conn, as_of))


def brief_sections(brief: ClinicalBrief, conn: sqlite3.Connection | None = None,
                   as_of: date | None = None) -> list:
    """The brief as sections: what render() shows and what verify scans."""
    as_of = as_of or date.today()
    counts = (store.dismissal_counts(conn, as_of) if conn
              else "No appointments recorded.")
    encounters = store.encounters(conn, as_of) if conn else []
    preference = preference_section(store.requests_female_clinician(conn)
                                    if conn else None)
    said = store.said_counts(conn) if conn else None   # how often she said each
    about = store.about(conn) if conn else {f: {"value": None, "status": "unasked"}
                                            for f in store.ABOUT_FIELDS}
    # It opens with one summary line, then what she told us about herself.
    sections = [summary_section(summary_facts(brief, about, encounters)), about_section(about),
                findings_section(brief, said), count_section(brief)]
    if preference:
        sections.append(preference)
    return sections + [history_section(counts, encounters,
                                       store.consent(conn, store.PAST_VISITS) if conn else None)]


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
