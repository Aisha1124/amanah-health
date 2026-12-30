"""A SYNTHETIC sample record, for demonstration. Not a real person.

    python api.py        (with no AMANAH_DB) serves a fresh copy of this

Dates are relative to today, so the journey always reads the same way:
three past visits where she raised period pain, was not examined and was
sent away, a booked appointment three weeks out, and two period starts 28
days apart (so her next period is predicted before that appointment). With
`journey` (the page's sample), what she has already said is seeded too, by
running her sentences through the real pipeline, never by writing findings.

The API marks every /record built from this as "sample": true, and the
page labels it "Sample record — a woman already dismissed three times".
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

import store

VISITS = (
    (300, "GP (Dr A)", "period pain that stops me going to work",
     "told it was normal"),
    (200, "Walk-in clinic", "periods so painful I was sick",
     "told it was just stress"),
    (120, "GP (Dr B)", "pain every month, worse each time",
     "given tablets and told to come back if it gets worse"),
)
APPOINTMENT_IN_DAYS = 21
PERIOD_STARTS_DAYS_AGO = (46, 18)
# Her answers to "About you", as a synthetic woman would give them; the
# pregnancy question skipped, so the sample shows "not given" too. Her last
# period is the later seeded period start.
ABOUT = {"name": "S.K.", "age": "21", "pregnant": None}

# Mid-journey (47): what she has already told the agent, in her words. Each
# goes through the real pipeline (guard, extract, enforce, store, plan),
# rules only, exactly as if she had typed it: no finding is written to the
# record directly. With the question it answered, if it was an answer.
# She declined the questions about sex ("prefer not to say"), so those two
# items are "not asked". What is left is period-bound (bowel, bladder), and
# her next period comes before her appointment: the agent waits for it.
SENTENCES = (
    ("My periods stop me going to work, and I can barely get out of bed on the "
     "first day.", None),
    ("The ache in my lower belly is there all the time, even between periods.", None),
    ("It started when I was 14 and it has got worse every year.", None),
    ("Ibuprofen takes the edge off but it doesn't really help.", "analgesia_response"),
    ("No, nobody in my family has had anything like this.", "family_history"),
    ("Not trying at the moment.", "infertility"),
)


def seed(conn: sqlite3.Connection, today: date | None = None,
         journey: bool = False) -> None:
    """Append the synthetic history to an EMPTY record. Refuses otherwise.

    `journey`: also what she has already said (SENTENCES), through the real
    pipeline, and her "prefer not to say" to the questions about sex. The
    page's sample uses it; the tests' base record does not."""
    today = today or date.today()
    if any(conn.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone()
           for t in ("entries", "encounters", "cycles")):
        raise RuntimeError("sample_record.seed only seeds an empty record")
    for days_ago, clinician, raised, outcome in VISITS:
        store.add_encounter(conn, today - timedelta(days=days_ago), clinician, raised,
                            outcome, examined=False, imaging=False, referred=False)
    for days_ago in PERIOD_STARTS_DAYS_AGO:
        store.add_period_start(conn, today - timedelta(days=days_ago))
    store.add_encounter(conn, today + timedelta(days=APPOINTMENT_IN_DAYS), "GP", "", "")
    for field, value in ABOUT.items():
        store.set_about(conn, field, value, today)
    # She has already told us her three visits, and that is all of them.
    store.set_consent(conn, store.PAST_VISITS, "done")
    store.set_about(conn, "last_period",
                    (today - timedelta(days=min(PERIOD_STARTS_DAYS_AGO))).isoformat(), today)
    if journey:
        import run_pipeline   # here: the pipeline imports more than a seed needs
        from schema import TrackedItem
        store.set_consent(conn, store.SENSITIVE, "prefer_not")
        for text, item in SENTENCES:
            run_pipeline.pipeline(text, conn, today, use_default_model=False,
                                  answering=TrackedItem(item) if item else None)
