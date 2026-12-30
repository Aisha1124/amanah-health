"""Append-only SQLite record for Amanah Health.

Rows are only ever inserted. A correction is a new row that names the row
it supersedes; reads show the latest, the record keeps both. The database
itself refuses changes to existing rows via triggers, so the rule holds
even for code that does not go through this module.

Migrations are additive only: new tables, new nullable columns.
"""

from __future__ import annotations

import os
import re
import sqlite3
from dataclasses import dataclass
from datetime import date

from safety import Report
from schema import (SENSITIVE_ITEMS, ClinicalBrief, CycleRelation, Finding, Presence,
                    TrackedItem)

DEFAULT_DB = "amanah.db"
TABLES = ("entries", "encounters", "cycles", "preferences", "consents", "about")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    date           TEXT NOT NULL,
    item           TEXT NOT NULL,
    presence       TEXT NOT NULL,
    source_quote   TEXT NOT NULL,
    cycle_relation TEXT NOT NULL,
    cycle_day      INTEGER,
    supersedes     INTEGER REFERENCES entries(id),
    recorded_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS encounters (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    date        TEXT NOT NULL,
    clinician   TEXT NOT NULL,
    raised      TEXT NOT NULL,
    outcome     TEXT NOT NULL,
    examined    INTEGER,  -- 1 yes, 0 no, NULL not recorded
    imaging     INTEGER,
    referred    INTEGER,
    supersedes  INTEGER REFERENCES encounters(id),
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS cycles (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    period_start TEXT NOT NULL,
    supersedes   INTEGER REFERENCES cycles(id),
    recorded_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS preferences (
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    requests_female_clinician INTEGER NOT NULL,
    recorded_at               TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS consents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    topic       TEXT NOT NULL,
    choice      TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS about (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    field       TEXT NOT NULL,
    value       TEXT NOT NULL,     -- as she gave it; '' when she skipped it
    given       INTEGER NOT NULL,  -- 1 she gave it, 0 she skipped it
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

_GUARD = """
CREATE TRIGGER IF NOT EXISTS {t}_append_only_u BEFORE UPDATE ON {t}
BEGIN SELECT RAISE(ABORT, 'append-only: {t} rows cannot change'); END;
CREATE TRIGGER IF NOT EXISTS {t}_append_only_d BEFORE DELETE ON {t}
BEGIN SELECT RAISE(ABORT, 'append-only: {t} rows cannot be removed'); END;
"""


def connect(path: str | None = None) -> sqlite3.Connection:
    """Open the record at `path`, else $AMANAH_DB, else ./amanah.db."""
    path = path or os.environ.get("AMANAH_DB") or DEFAULT_DB
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(_SCHEMA + "".join(_GUARD.format(t=t) for t in TABLES))
    _add_columns(conn)
    return conn


# Additive migrations: a new nullable column, never a changed or dropped one.
# A NULL in an older row means what the column's default meant before it existed.
_COLUMNS = (("entries", "answered", "INTEGER"),   # 1: her answer to our question
            )


def _add_columns(conn: sqlite3.Connection) -> None:
    for table, column, kind in _COLUMNS:
        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if column not in have:
            with conn:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")


# An encounter whose date she did not give. The column is NOT NULL and
# migrations are additive only, so "not given" is stored as the empty
# string: never a guessed date, never today.
DATE_NOT_GIVEN = ""


def _iso(d: date | str) -> str:
    return (d if isinstance(d, date) else date.fromisoformat(d)).isoformat()


# "Roughly when": a month she gave ("2026-03") is kept as a month. No day is
# filled in. A month sorts and compares as text alongside full dates.
MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")


def _iso_or_unknown(d: date | str | None) -> str:
    if d is None or d == DATE_NOT_GIVEN:
        return DATE_NOT_GIVEN
    if isinstance(d, str) and MONTH.fullmatch(d):
        return d
    return _iso(d)


def _shown(iso: str, day_format: str) -> str:
    """A stored date for display: a month as "Mar 2026", never a made-up day."""
    if MONTH.fullmatch(iso):
        return date.fromisoformat(iso + "-01").strftime("%b %Y")
    return date.fromisoformat(iso).strftime(day_format)


def _flag(value: bool | None) -> int | None:
    return None if value is None else int(bool(value))


def _current(table: str) -> str:
    """Rows of `table` that no later row supersedes."""
    return (
        f"SELECT * FROM {table} WHERE id NOT IN "
        f"(SELECT supersedes FROM {table} WHERE supersedes IS NOT NULL)"
    )


# --- entries ---------------------------------------------------------------

def add_entry(
    conn: sqlite3.Connection,
    on: date | str,
    finding: Finding,
    cycle_day: int | None = None,
    supersedes: int | None = None,
) -> int | None:
    """Record a Finding. An unsubstantiated Finding is dropped: returns None."""
    if not finding.is_substantiated():
        return None
    with conn:
        cur = conn.execute(
            "INSERT INTO entries (date, item, presence, source_quote,"
            " cycle_relation, cycle_day, supersedes, answered)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (_iso(on), finding.item.value, finding.presence.value,
             finding.source_quote, finding.cycle_relation.value,
             cycle_day, supersedes, 1 if finding.asked else None),
        )
    return cur.lastrowid


def brief(conn: sqlite3.Connection) -> ClinicalBrief:
    """Every current entry, in the order she gave them.

    Several entries for one item are several descriptions of it, all her
    own words, so all are shown. Superseded entries are corrections and
    stay hidden. An exact repeat (same item, presence and quote) appears once.
    """
    rows = conn.execute(_current("entries") + " ORDER BY id").fetchall()
    seen: set[tuple[str, str, str, bool]] = set()
    findings = []
    for r in rows:
        key = (r["item"], r["presence"], r["source_quote"], bool(r["answered"]))
        if key in seen:
            continue
        seen.add(key)
        findings.append(Finding(
            TrackedItem(r["item"]), Presence(r["presence"]),
            r["source_quote"], CycleRelation(r["cycle_relation"]),
            asked=bool(r["answered"]),
        ))
    choice = consent(conn, SENSITIVE)
    declined = choice in DECLINED
    return ClinicalBrief(tuple(findings),
                         frozenset(SENSITIVE_ITEMS) if declined else frozenset(),
                         choice if declined else "")


def said_counts(conn: sqlite3.Connection) -> dict[tuple, int]:
    """How many current entries carry each (item, presence, quote, asked).
    brief() shows an exact repeat once; this is how many times she said it."""
    counts: dict[tuple, int] = {}
    for r in conn.execute(_current("entries")):
        key = (TrackedItem(r["item"]), Presence(r["presence"]), r["source_quote"],
               bool(r["answered"]))
        counts[key] = counts.get(key, 0) + 1
    return counts


# --- encounters ------------------------------------------------------------

@dataclass(frozen=True)
class Encounter:
    id: int
    date: str
    clinician: str
    raised: str
    outcome: str
    examined: bool | None
    imaging: bool | None
    referred: bool | None


def add_encounter(
    conn: sqlite3.Connection,
    on: date | str | None,
    clinician: str,
    raised: str,
    outcome: str,
    examined: bool | None = None,
    imaging: bool | None = None,
    referred: bool | None = None,
    supersedes: int | None = None,
) -> int:
    """Record what the clinician did. None means not recorded, not 'no'.

    `on` None means she did not give the date: stored as DATE_NOT_GIVEN.
    """
    with conn:
        cur = conn.execute(
            "INSERT INTO encounters (date, clinician, raised, outcome,"
            " examined, imaging, referred, supersedes)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (_iso_or_unknown(on), clinician, raised, outcome, _flag(examined),
             _flag(imaging), _flag(referred), supersedes),
        )
    return cur.lastrowid


def add_clinician_report(conn: sqlite3.Connection, on: date | str | None,
                         report: Report) -> int:
    """Her account of what a clinician said, attributed to that clinician.

    Stored as an encounter, never as a Finding: the words are the
    clinician's as she reports them, not her symptoms and not our claim.
    What she raised and what was done are left unrecorded, not guessed,
    and so is the date: pass None unless she gave it.
    """
    return add_encounter(conn, on, report.clinician, raised="",
                         outcome=report.quote)


def encounters(conn: sqlite3.Connection,
               as_of: date | str | None = None) -> list[Encounter]:
    """Current encounters, dated ones in date order, then undated ones.

    With `as_of`, dated ones only up to that date; undated ones always.
    """
    sql, args = _current("encounters"), ()
    if as_of is not None:
        sql, args = f"SELECT * FROM ({sql}) WHERE date <= ?", (_iso(as_of),)
    rows = conn.execute(sql + " ORDER BY date = '', date, id", args).fetchall()

    def b(v: int | None) -> bool | None:
        return None if v is None else bool(v)

    return [
        Encounter(r["id"], r["date"], r["clinician"], r["raised"], r["outcome"],
                  b(r["examined"]), b(r["imaging"]), b(r["referred"]))
        for r in rows
    ]


def dismissal_summary(conn: sqlite3.Connection) -> str:
    """One paragraph, readable in about four seconds. Facts only, no judgement."""
    encs = [e for e in encounters(conn) if e.date != DATE_NOT_GIVEN]
    if not encs:
        return dismissal_counts(conn)
    last = encs[-1]
    last_on = _shown(last.date, "%d %b %Y")
    return (f"{dismissal_counts(conn)} "
            f"Last ({last_on}, {last.clinician}): “{last.outcome}”.")


def undated_reports(conn: sqlite3.Connection) -> list[str]:
    """Clinicians whose words she reported without giving the date."""
    return [e.clinician for e in encounters(conn) if e.date == DATE_NOT_GIVEN]


def latest_encounter_text(conn: sqlite3.Connection) -> str:
    """Her most recently recorded words about an appointment, or ""."""
    row = conn.execute(
        f"SELECT raised, outcome FROM ({_current('encounters')}) "
        "WHERE trim(raised) != '' OR trim(outcome) != '' "
        "ORDER BY id DESC LIMIT 1").fetchone()
    return "" if row is None else f"{row['raised']} {row['outcome']}".strip()


def next_appointment(conn: sqlite3.Connection, today: date | str) -> date | None:
    """Her booked appointment: the earliest encounter dated after `today`."""
    row = conn.execute(
        f"SELECT MIN(date) FROM ({_current('encounters')}) WHERE date > ?",
        (_iso(today),)).fetchone()
    return date.fromisoformat(row[0]) if row[0] else None


def dismissal_counts(conn: sqlite3.Connection,
                     as_of: date | str | None = None) -> str:
    """The counts alone: no clinician's words, so it is all our own language.

    Only dated appointments are counted: one with no date given cannot be
    placed "since" anything, so it is listed in the history, not counted.
    """
    every = encounters(conn, as_of)
    encs = [e for e in every if e.date != DATE_NOT_GIVEN]
    if not encs:
        return ("No dated appointments recorded." if every
                else "No appointments recorded.")
    n = len(encs)
    since = _shown(encs[0].date, "%b %Y")
    parts = []
    for label, attr in (("examined", "examined"), ("imaged", "imaging"),
                        ("referred", "referred")):
        values = [getattr(e, attr) for e in encs]
        text = f"{label} {values.count(True)}"
        unknown = values.count(None)
        if unknown:
            text += f" ({unknown} not recorded)"
        parts.append(text)
    raised = sum(1 for e in encs if e.raised.strip())
    plural = "s" if n != 1 else ""
    lead = (f"Raised at {n} appointment{plural} since {since}" if raised == n
            else f"{n} appointment{plural} since {since}, raised at {raised}")
    return f"{lead}; {', '.join(parts)}."


# --- cycles and preferences ------------------------------------------------

def add_period_start(conn: sqlite3.Connection, on: date | str,
                     supersedes: int | None = None) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO cycles (period_start, supersedes) VALUES (?,?)",
            (_iso(on), supersedes),
        )
    return cur.lastrowid


def period_starts(conn: sqlite3.Connection) -> list[str]:
    return [r["period_start"] for r in
            conn.execute(_current("cycles") + " ORDER BY period_start")]


def set_female_clinician_preference(conn: sqlite3.Connection,
                                    requested: bool) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO preferences (requests_female_clinician) VALUES (?)",
            (int(requested),),
        )
    return cur.lastrowid


# --- consent: permission before questions about sex ----------------------------

SENSITIVE = "sensitive_questions"
CONSENT_CHOICES = ("yes", "not_relevant", "prefer_not")
DECLINED = ("not_relevant", "prefer_not")
# "Have you seen a doctor about this before?" yes (then one visit at a
# time), no (stored as her no), skipped (shown as not asked), or done (she
# has told us every visit she wants to).
PAST_VISITS = "past_visits"
PAST_VISITS_CHOICES = ("yes", "no", "skipped", "done")
TOPICS = {SENSITIVE: CONSENT_CHOICES, PAST_VISITS: PAST_VISITS_CHOICES}


def set_consent(conn: sqlite3.Connection, topic: str, choice: str) -> int:
    """Record her answer. Appended, never changed: the latest one stands."""
    if choice not in TOPICS.get(topic, ()):
        raise ValueError(f"unknown consent {topic!r}: {choice!r}")
    with conn:
        cur = conn.execute("INSERT INTO consents (topic, choice) VALUES (?, ?)",
                           (topic, choice))
    return cur.lastrowid


def consent(conn: sqlite3.Connection, topic: str) -> str | None:
    """Her latest answer on `topic`; None if she has not been asked yet."""
    row = conn.execute("SELECT choice FROM consents WHERE topic = ? "
                       "ORDER BY id DESC LIMIT 1", (topic,)).fetchone()
    return None if row is None else row[0]


# --- about her: optional, each one skippable -----------------------------------
# Her name or initials, her age, whether she has been pregnant, and the first
# day of her last period. Each is what she typed, or "skipped": never guessed,
# never derived from anything else in the record.

ABOUT_FIELDS = ("name", "age", "pregnant", "last_period")
PREGNANT_CHOICES = ("yes", "no")
NAME_MAX = 60
AGE_RANGE = (8, 100)


def check_about(field: str, value: str | None, today: date | None = None) -> str | None:
    """Her value, as stored; None when skipped. ValueError if it is not a
    value of that kind. Nothing is corrected or completed: "21" is 21, and
    "about 21" is refused, not rounded."""
    if field not in ABOUT_FIELDS:
        raise ValueError(f"unknown field {field!r}")
    if value is None or not str(value).strip():
        return None
    value = str(value).strip()
    if field == "name":
        if len(value) > NAME_MAX:
            raise ValueError(f"at most {NAME_MAX} characters")
    elif field == "age":
        if not value.isdigit() or not AGE_RANGE[0] <= int(value) <= AGE_RANGE[1]:
            raise ValueError(f"a whole number from {AGE_RANGE[0]} to {AGE_RANGE[1]}")
        value = str(int(value))
    elif field == "pregnant":
        if value not in PREGNANT_CHOICES:
            raise ValueError(f"one of {list(PREGNANT_CHOICES)}")
    elif field == "last_period":
        try:
            on = date.fromisoformat(value)
        except ValueError:
            raise ValueError("a date, YYYY-MM-DD") from None
        if on > (today or date.today()):
            raise ValueError("not after today")
        value = on.isoformat()
    return value


def set_about(conn: sqlite3.Connection, field: str, value: str | None,
              today: date | None = None) -> int:
    """Record one answer, or that she skipped it. Appended; the latest stands."""
    value = check_about(field, value, today)
    with conn:
        cur = conn.execute("INSERT INTO about (field, value, given) VALUES (?, ?, ?)",
                           (field, value or "", int(value is not None)))
    return cur.lastrowid


def about(conn: sqlite3.Connection) -> dict[str, dict]:
    """Each field: {"value": str | None, "status": "given" | "skipped" | "unasked"}."""
    out = {f: {"value": None, "status": "unasked"} for f in ABOUT_FIELDS}
    for r in conn.execute("SELECT field, value, given FROM about ORDER BY id"):
        if r["field"] in out:
            out[r["field"]] = ({"value": r["value"], "status": "given"} if r["given"]
                               else {"value": None, "status": "skipped"})
    return out


def requests_female_clinician(conn: sqlite3.Connection) -> bool | None:
    """Latest stated preference; None if she has never stated one."""
    row = conn.execute(
        "SELECT requests_female_clinician FROM preferences ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return None if row is None else bool(row[0])


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        conn = connect(os.path.join(tmp, "demo.db"))
        print("journal_mode:", conn.execute("PRAGMA journal_mode").fetchone()[0])
        add_encounter(conn, "2026-03-02", "GP (Dr A)", "painful periods",
                      "told period pain is normal", examined=False,
                      imaging=False, referred=False)
        add_encounter(conn, "2026-07-15", "GP (Dr B)", "pain during sex",
                      "prescribed the pill", examined=True, imaging=False,
                      referred=False)
        add_encounter(conn, "2026-11-12", "GP (Dr C)", "pain every month",
                      "come back if it gets worse", imaging=False,
                      referred=False)
        print(f"encounters inserted: {len(encounters(conn))}")
        print(dismissal_summary(conn))
        conn.close()
