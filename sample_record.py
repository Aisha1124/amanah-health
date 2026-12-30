"""A SYNTHETIC sample record, for demonstration. Not a real person.

    python api.py        (with no AMANAH_DB) serves a fresh copy of this

Dates are relative to today, so the journey always reads the same way:
three past visits where she raised period pain, was not examined and was
sent away, a booked appointment three weeks out, and two period starts 28
days apart (so her next period is predicted before that appointment). No
findings are seeded: every finding on the page comes from what is typed.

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


def seed(conn: sqlite3.Connection, today: date | None = None) -> None:
    """Append the synthetic history to an EMPTY record. Refuses otherwise."""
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
