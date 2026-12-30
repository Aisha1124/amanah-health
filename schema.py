"""Core record types for Amanah Health.

A Finding is something she said about one tracked item, carried with the
exact words she used. Nothing here diagnoses, stages, scores risk, or
advises on medication; it only records what was or was not said.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

NICE = "NICE NG73 1.3.1"
NICE_FAMILY = "NICE NG73 1.3.2 [2024]"  # cited, but not one of the 1.3.1 six
SUPPLEMENTARY = "supplementary"
SOURCES = (NICE, NICE_FAMILY, SUPPLEMENTARY)  # the order the brief lists them


class Presence(str, Enum):
    REPORTED = "reported"
    DENIED = "denied"
    NOT_MENTIONED = "not_mentioned"
    # She was asked and said she does not know ("no idea"). Not silence and
    # not a denial: her answer, in her words, and never a gap.
    UNKNOWN = "unknown"
    # She chose not to be asked. Not silence: a choice, and never a gap.
    NOT_ASKED = "not_asked"


class CycleRelation(str, Enum):
    CYCLICAL = "cyclical"
    NON_CYCLICAL = "non_cyclical"
    UNCLEAR = "unclear"


class TrackedItem(str, Enum):
    """The twelve items tracked. Labels describe what she reports."""

    label: str
    source: str

    def __new__(cls, value: str, label: str, source: str) -> TrackedItem:
        obj = str.__new__(cls, value)
        obj._value_ = value
        obj.label = label
        obj.source = source
        return obj

    # NICE NG73 1.3.1
    CHRONIC_PELVIC_PAIN = ("chronic_pelvic_pain", "Chronic pelvic pain", NICE)
    DYSMENORRHOEA = (
        "dysmenorrhoea",
        "Period-related pain affecting daily activities and quality of life",
        NICE,
    )
    DEEP_DYSPAREUNIA = (
        "deep_dyspareunia",
        "Deep pain during or after sexual intercourse",
        NICE,
    )
    CYCLICAL_GI = (
        "cyclical_gi",
        "Period-related or cyclical gastrointestinal symptoms, "
        "in particular painful bowel movements",
        NICE,
    )
    CYCLICAL_URINARY = (
        "cyclical_urinary",
        "Period-related or cyclical urinary symptoms, "
        "in particular blood in urine or pain passing urine",
        NICE,
    )
    INFERTILITY = (
        "infertility",
        "Infertility in association with one or more of the above",
        NICE,
    )
    # NICE NG73 1.3.2 [2024]
    FAMILY_HISTORY = ("family_history", "Family history", NICE_FAMILY)
    # Supplementary
    ANALGESIA_RESPONSE = (
        "analgesia_response",
        "Response to analgesia",
        SUPPLEMENTARY,
    )
    SYMPTOM_DURATION = ("symptom_duration", "Symptom duration", SUPPLEMENTARY)
    AGE_AT_ONSET = ("age_at_onset", "Age at onset", SUPPLEMENTARY)
    MOVEMENT_POSTURE_PAIN = (
        "movement_posture_pain",
        "Pain with movement or posture",
        SUPPLEMENTARY,
    )
    ORGASM_PAIN = ("orgasm_pain", "Pain during or after orgasm", SUPPLEMENTARY)


@dataclass(frozen=True)
class Finding:
    item: TrackedItem
    presence: Presence
    source_quote: str
    cycle_relation: CycleRelation = CycleRelation.UNCLEAR
    # True when her words answer the planner's question on this item ("yes"),
    # rather than her raising it herself. The brief says "when asked".
    asked: bool = False

    def __post_init__(self) -> None:
        checks = (
            ("item", TrackedItem),
            ("presence", Presence),
            ("source_quote", str),
            ("cycle_relation", CycleRelation),
            ("asked", bool),
        )
        for name, kind in checks:
            if not isinstance(getattr(self, name), kind):
                raise TypeError(f"Finding.{name} must be {kind.__name__}")

    def is_substantiated(self) -> bool:
        """True only for a reported, denied or unknown Finding that carries her
        words. UNKNOWN is her answer ("no idea"), so it is something she said.

        Silence is not a finding, so NOT_MENTIONED is never substantiated, and
        NOT_ASKED is a choice she made, not something she said.
        Whether the quote appears verbatim in her text is the verifier's job.
        """
        if self.presence not in (Presence.REPORTED, Presence.DENIED, Presence.UNKNOWN):
            return False
        return bool(self.source_quote.strip())


# Questions about sex are asked only with her permission. If she declines,
# these items are NOT_ASKED, for this reason, and never counted as gaps.
SENSITIVE_ITEMS = (TrackedItem.DEEP_DYSPAREUNIA, TrackedItem.ORGASM_PAIN)
NOT_ASKED_REASON = "she chose not to be asked"
# Which choice she made, said as she made it: the two do not mean the same.
NOT_ASKED_REASONS = {
    "not_relevant": "she said it is not relevant to her right now",
    "prefer_not": "she preferred not to say",
}


@dataclass(frozen=True)
class ClinicalBrief:
    findings: tuple[Finding, ...] = field(default_factory=tuple)
    not_asked: frozenset = frozenset()  # items she chose not to be asked about
    not_asked_choice: str = ""          # "not_relevant" | "prefer_not", when she chose

    def not_asked_reason(self) -> str:
        return NOT_ASKED_REASONS.get(self.not_asked_choice, NOT_ASKED_REASON)

    def substantiated(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.is_substantiated())

    def presence(self, item: TrackedItem) -> Presence:
        """Her latest stated presence for an item; NOT_MENTIONED if none.

        Findings are in the order she gave them, so the last one is latest.
        """
        for f in reversed(self.substantiated()):
            if f.item is item:
                return f.presence
        return Presence.NOT_ASKED if item in self.not_asked else Presence.NOT_MENTIONED


# --- the rendered brief: every piece of text says who is speaking ------------

HISTORY = "history"


class Voice(str, Enum):
    SYSTEM = "system"        # words this system writes: labels, counts, dates
    HER = "her"              # her own words, quoted
    CLINICIAN = "clinician"  # what she says a named clinician said, quoted
    QUESTION = "question"    # the planner's own fixed question she was answering


@dataclass(frozen=True)
class Segment:
    text: str
    voice: Voice = Voice.SYSTEM
    clinician: str = ""  # who said it; required for Voice.CLINICIAN


Line = tuple[Segment, ...]


@dataclass(frozen=True)
class Section:
    name: str
    lines: tuple[Line, ...]


if __name__ == "__main__":
    for n, item in enumerate(TrackedItem, start=1):
        print(f"{n:2}. [{item.source}] {item.label}")
    quoteless = Finding(TrackedItem.CHRONIC_PELVIC_PAIN, Presence.REPORTED, "")
    print(f"\nreported Finding with empty quote -> is_substantiated() = "
          f"{quoteless.is_substantiated()}")
