"""Goal-conditioned deterministic planner over a finite action space.

Goal         a clinically sufficient record by her appointment date D:
             every NICE NG73 item (1.3.1 and 1.3.2) reported, denied, or
             answered "I don't know" (UNKNOWN: an answer, never a gap)
Observation  her record, the NG73 rubric, her cycle phase, days to D
Gap          declarative: goal items minus observed items
Policy       decide(observation) -> Decision. A pure function: no I/O, no
             clock, no model, no hidden state. Same input, same Decision.
Actions      ASK_NOW | WAIT_UNTIL(d) | BRIEF | ESCALATE

The rules below are checked in order; the first that holds decides. Each
rule writes its own rationale from the facts it tested. Nothing explains
a decision after the fact, and no language model is ever asked to.

Questions are asked in the majority language of her record; an empty
record carries the language of her most recent input; only then English.

  escalate.no_appointment   no appointment after today in the record, and
                            nothing left to ask: book one, and take the
                            brief as it stands to it
  ask.no_appointment        no appointment after today, and items still to
                            ask: nothing is better asked later without a
                            date, so ask now, and ask for the date too
  brief.goal_met            every NG73 item is reported, denied or not known
  brief.deadline            D is within BRIEF_LEAD_DAYS: brief now, gaps shown
  ask.now                   some NG73 gap item is no better asked later, or
                            a clinician report has no date (asked, never guessed)

Questions about sex (deep dyspareunia, orgasm pain) are asked only after
she answers "Yes, ask me". Until she answers, the permission choice is
offered in their place. If she declines, they are NOT_ASKED: never a gap,
never raised again.
  wait.next_period          every gap item is best reported during a period,
                            she is not in one, and the next starts before D
  wait.refused              as above, but her next period falls on or after D:
                            waiting would miss the appointment, so ask now
  ask.cycle_unknown         too few period starts to predict the next one

WAIT_UNTIL is a planning result, not the absence of one. It fires only
when asking now gives strictly worse evidence for EVERY gap item: each is
period-related, and she would be recalling a past period instead of
reporting the one she is in.
"""

from __future__ import annotations

import sqlite3
import statistics
from dataclasses import dataclass, replace
from datetime import date, timedelta
from enum import Enum

import questions
import safety
import store
from brief import ng73_count, overall
from schema import (NICE, NICE_FAMILY, SENSITIVE_ITEMS, SUPPLEMENTARY, ClinicalBrief,
                    Finding, Presence, TrackedItem)

I = TrackedItem
MAX_QUESTIONS = 3
PERIOD_DAYS = 5          # days 1-5 of a cycle count as "during her period"
BRIEF_LEAD_DAYS = 1      # the brief goes out no later than the day before D

GOAL = tuple(i for i in TrackedItem if i.source in (NICE, NICE_FAMILY))
# Period-related items: best reported during a period, not recalled after.
PERIOD_BOUND = (I.DYSMENORRHOEA, I.CYCLICAL_GI, I.CYCLICAL_URINARY)
# 1.3.1 first, then 1.3.2, then supplementary; schema order within each.
PRIORITY = tuple(i for s in (NICE, NICE_FAMILY, SUPPLEMENTARY)
                 for i in TrackedItem if i.source == s)

# One fixed question per item, in English and Arabic: questions.py.
QUESTIONS = questions.QUESTIONS


# Asked when she reported a clinician's words without the date. The date
# is asked for, never invented: it places the report in her history.
DATE_QUESTION = {
    "en": "When was the appointment where {who} told you this?",
    "ar": "متى كان الموعد الذي قال لكِ فيه ({who}) هذا؟",
}


# Two courtesies, each offered as a choice, once, until she answers. They are
# her decisions, recorded as she gives them; the planner never infers them.
CHOICES = {
    "sensitive_questions": {
        "en": "Some of the NICE criteria involve questions about sex. I'll only ask "
              "if you want me to. Your gynaecologist may still ask.",
        "ar": "بعض معايير NICE تتضمن أسئلة عن العلاقة الجنسية. لن أسألكِ عنها إلا "
              "إذا أردتِ ذلك. قد تسألكِ طبيبتكِ النسائية عنها مع ذلك.",
        "options": (("yes", {"en": "Yes, ask me", "ar": "نعم، اسألني"}),
                    ("not_relevant", {"en": "Not relevant right now",
                                      "ar": "لا ينطبق عليّ الآن"}),
                    ("prefer_not", {"en": "Prefer not to say", "ar": "أفضّل ألا أجيب"})),
    },
    "female_clinician": {
        "en": "Would you prefer a female clinician?",
        "ar": "هل تفضّلين أن تكون الطبيبة امرأة؟",
        "options": (("yes", {"en": "Yes", "ar": "نعم"}),
                    ("no_preference", {"en": "No preference", "ar": "لا يهمني"})),
    },
    # Past appointments: asked after the symptom questions, once, until she
    # answers. Her "yes" opens one visit at a time ("past_visit", a form).
    "past_visits": {
        "en": "Have you seen a doctor about this before? If you have, I'll ask what "
              "you were told, in your own words.",
        "ar": "هل راجعتِ طبيبًا بشأن هذا من قبل؟ إن كان كذلك، سأسألكِ عمّا قيل لكِ، "
              "بكلماتكِ أنتِ.",
        "options": (("yes", {"en": "Yes", "ar": "نعم"}),
                    ("no", {"en": "No", "ar": "لا"}),
                    ("skipped", {"en": "Skip", "ar": "تخطٍّ"})),
    },
    "past_visit": {
        "en": "Tell me about one visit. Skip anything you don't remember.",
        "ar": "أخبريني عن زيارة واحدة. تخطّي أي شيء لا تتذكرينه.",
        "options": (),
    },
}


class Action(str, Enum):
    ASK_NOW = "ASK_NOW"
    WAIT_UNTIL = "WAIT_UNTIL"
    BRIEF = "BRIEF"
    ESCALATE = "ESCALATE"


@dataclass(frozen=True)
class Observation:
    today: date
    appointment: date | None
    period_starts: tuple[date, ...]
    record: ClinicalBrief
    last_input: str = ""   # her most recent words, for the language only
    undated_reports: tuple[str, ...] = ()  # clinicians, report date not given
    sensitive_consent: str | None = None   # "yes" | "not_relevant" | "prefer_not"
    female_clinician: bool | None = None   # her stated preference, if any
    past_visits: str | None = None         # "yes" | "no" | "skipped" | "done"
    retry: TrackedItem | None = None       # her last reply answered this one's
                                           # question with nothing: ask it again,
                                           # phrased differently (questions.RETRY)


@dataclass(frozen=True)
class Said:
    """Words for her to read, in both languages, written by the rule itself."""
    en: str
    ar: str


@dataclass(frozen=True)
class RuledOut:
    """An action the planner did not choose, and why, from the rules.

    `rules` were checked, in order, and did not hold; or, when the action's
    rules come after the one that decided, `rules` is that deciding rule and
    the action was never reached. Either way the reason is the planner's."""
    action: Action
    rules: tuple[str, ...]
    reason: Said
    reached: bool


@dataclass(frozen=True)
class Decision:
    action: Action
    rule: str
    rationale: str
    explanation: Said | None = None      # the rationale, in words she reads
    ruled_out: tuple[RuledOut, ...] = () # every action not chosen, and why
    refused_wait: bool = False           # wait.refused: asking now, from recall
    needs_appointment: bool = False      # no appointment yet: also ask for its date
    questions: tuple[TrackedItem, ...] = ()
    prompts: tuple[str, ...] = ()   # the questions as she will read them
    prompt_items: tuple[TrackedItem | None, ...] = ()  # each prompt's item; None: a date
    dates_for: tuple[str, ...] = () # clinicians whose appointment date is asked
    until: date | None = None
    offer_brief: bool = False       # hand her the brief as it stands, now
    held: tuple[TrackedItem, ...] = ()   # WAIT_UNTIL: asked on `until`, not now
    held_prompts: tuple[str, ...] = ()   # ...as she will read them then
    choices: tuple[str, ...] = ()        # CHOICES she is offered, by id
    language: str = "en"                 # the language prompts and choices are in
    remaining: int = 0                   # asks left, this one included (asks_left)


# --- derived facts: pure functions of the observation ------------------------

def gap(obs: Observation, items=GOAL) -> tuple[TrackedItem, ...]:
    """Goal items minus observed ones. Silence is not observation."""
    return tuple(i for i in items
                 if overall(obs.record, i) is Presence.NOT_MENTIONED)


@dataclass(frozen=True)
class Cycle:
    day: int            # day of her current cycle, 1 = period start
    next_start: date


def cycle(obs: Observation) -> Cycle | None:
    """Her cycle phase, or None if it cannot be predicted from the record."""
    starts = sorted(d for d in obs.period_starts if d <= obs.today)
    if len(starts) < 2:
        return None
    length = round(statistics.median((b - a).days for a, b in zip(starts, starts[1:])))
    day = (obs.today - starts[-1]).days + 1
    if day > length:
        return None     # overdue: the next start is not predictable
    return Cycle(day, starts[-1] + timedelta(days=length))


def _names(items) -> str:
    return ", ".join(i.value.replace("_", " ") for i in items)


def language(obs: Observation) -> str:
    """The majority language of her record; if it has none, of her most
    recent input; only then English. One Arabic word in English text, or
    the reverse, does not flip it."""
    record = " ".join(f.source_quote for f in obs.record.substantiated())
    for text in (record, obs.last_input):
        lang = safety.majority_language(text)
        if lang:
            return lang
    return "en"


# --- words she reads ----------------------------------------------------------
# Each rule writes these itself, from the facts it tested, beside its rationale.
# No item ids and no planner vocabulary: the rationale keeps those.

_MONTHS_AR = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو",
              "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر")
_DIGITS_AR = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def _day_en(d: date) -> str:
    return f"{d.day} {d.strftime('%b')} {d.year}"


def _day_ar(d: date) -> str:
    return f"{d.day} {_MONTHS_AR[d.month - 1]} {d.year}".translate(_DIGITS_AR)


def _n_ar(n: int) -> str:
    return str(n).translate(_DIGITS_AR)


_EXPLAIN = {
    "ask.now": lambda f: Said(
        "These have not come up yet, and today is as good a time to answer them as later.",
        "لم تُذكر هذه بعد، واليوم وقت مناسب للإجابة عنها مثل أي وقت لاحق."),
    "ask.cycle_unknown": lambda f: Said(
        "Some of these are best answered during a period, but there are not yet two "
        "period dates to tell when your next one is, so I'm asking now.",
        "بعض هذه يُجاب عنه أفضل أثناء الدورة، لكن لا يوجد بعدُ تاريخان للدورة لمعرفة "
        "موعد دورتكِ القادمة، لذا أسأل الآن."),
    "wait.next_period": lambda f: Said(
        f"What is left is best answered during your period. Your next one is expected on "
        f"{_day_en(f['next'])}, before your appointment, so I'll ask next time you're "
        f"here, from then. (Nothing reaches you on that date: you come back.)",
        f"ما تبقّى يُجاب عنه أفضل أثناء الدورة. دورتكِ القادمة متوقعة في "
        f"{_day_ar(f['next'])}، قبل موعدكِ، لذا سأسأل حين تعودين، ابتداءً من ذلك التاريخ. "
        f"(لا يصلكِ شيء في ذلك التاريخ: أنتِ من تعودين.)"),
    "wait.refused": lambda f: Said(
        "What is left is best answered during a period, but your next one is expected "
        "after your appointment, so I'm asking now.",
        "ما تبقّى يُجاب عنه أفضل أثناء الدورة، لكن دورتكِ القادمة متوقعة بعد موعدكِ، "
        "لذا أسأل الآن."),
    "brief.goal_met": lambda f: Said(
        "Every NICE question has an answer. Your brief is ready.",
        "لكل سؤال من أسئلة NICE إجابة. ملخّصكِ جاهز."),
    "brief.deadline": lambda f: Said(
        "Your appointment is very close, so the brief goes now. Anything not yet "
        "answered shows as not mentioned.",
        "موعدكِ قريب جدًا، لذا يُرسَل الملخّص الآن. ما لم يُجب عنه بعد يظهر على أنه لم يُذكر."),
    "escalate.no_appointment": lambda f: Said(
        "There is no appointment in the record yet. Book one, and take the brief as it stands.",
        "لا يوجد موعد في السجلّ بعد. احجزي موعدًا، وخذي الملخّص كما هو."),
    "ask.no_appointment": lambda f: Said(
        "There is no appointment in the record yet, so there is nothing to wait for: "
        "I'm asking now. When you know the date, tell me and I'll plan around it.",
        "لا يوجد موعد في السجلّ بعد، فلا شيء ننتظره: أسأل الآن. حين تعرفين التاريخ، "
        "أخبريني وسأخطط حوله."),
}
_CONSENT = Said("Questions about sex are only asked with your permission.",
                "لا تُطرح أسئلة عن العلاقة الجنسية إلا بإذنكِ.")
_DATE = Said("One question asks when an appointment was, because the date was not given.",
             "أحد الأسئلة عن تاريخ موعد، لأن التاريخ لم يُذكر.")


def _join(*said: Said) -> Said:
    return Said(" ".join(s.en for s in said), " ".join(s.ar for s in said))


def _ask(obs: Observation, rule: str, items, why: str) -> Decision:
    """At most MAX_QUESTIONS: NG73 items first, then supplementary. If a
    clinician report has no date, one slot is kept for asking it.

    A question about sex is never asked without her "yes". Until she has
    answered, it is withheld and the permission choice is offered instead.
    """
    ordered = [i for i in PRIORITY if i in items]
    choices = []
    said = [_EXPLAIN[rule]({})]
    if obs.sensitive_consent != "yes":
        withheld = [i for i in ordered if i in SENSITIVE_ITEMS]
        ordered = [i for i in ordered if i not in SENSITIVE_ITEMS]
        if withheld and obs.sensitive_consent is None:
            choices.append("sensitive_questions")
            said.append(_CONSENT)
            why = (f"{why} {_names(withheld)} would need a question about sex: "
                   f"asking her permission first, not the question.").strip()
    if obs.female_clinician is None:
        choices.append("female_clinician")
    dates = [("date", who) for who in obs.undated_reports[:1]]
    goal = [("item", i) for i in ordered if i in GOAL][:MAX_QUESTIONS - len(dates)]
    queue = (goal + dates + [("item", i) for i in ordered
                             if i not in GOAL])[:MAX_QUESTIONS]
    if dates:
        said.append(_DATE)
        why = (f"{why} Appointment date not given for what {dates[0][1]} said; "
               f"asking, not guessing.").strip()
    lang = language(obs)
    def asked(x):
        if x is not obs.retry:
            return QUESTIONS[x][lang]
        style = "open" if x in questions.OPEN else "yes_no"
        return questions.RETRY[style][lang].format(question=QUESTIONS[x][lang])
    prompts = tuple(asked(x) if kind == "item"
                    else DATE_QUESTION[lang].format(who=x) for kind, x in queue)
    return Decision(Action.ASK_NOW, rule, why, explanation=_join(*said),
                    refused_wait=rule == "wait.refused", prompts=prompts,
                    prompt_items=tuple(x if kind == "item" else None for kind, x in queue),
                    questions=tuple(x for kind, x in queue if kind == "item"),
                    dates_for=tuple(x for kind, x in queue if kind == "date"),
                    choices=tuple(choices), language=lang)


# --- the policy --------------------------------------------------------------

# The rules in the order decide() checks them; the first that holds decides.
RULE_ORDER = ("escalate.no_appointment", "ask.no_appointment", "brief.goal_met",
              "brief.deadline", "ask.now", "ask.cycle_unknown", "wait.next_period",
              "wait.refused")
RULE_ACTION = {"escalate.no_appointment": Action.ESCALATE,
               "ask.no_appointment": Action.ASK_NOW, "brief.goal_met": Action.BRIEF,
               "brief.deadline": Action.BRIEF, "ask.now": Action.ASK_NOW,
               "ask.cycle_unknown": Action.ASK_NOW, "wait.next_period": Action.WAIT_UNTIL,
               "wait.refused": Action.ASK_NOW}


def past_visits(obs: Observation, choices: tuple[str, ...]) -> tuple[str, ...]:
    """Rule ask.past_visits: whatever the action, until she has answered
    "Have you seen a doctor about this before?", it is offered; after her
    "yes", one visit at a time, until she says that is all. It comes after
    the permission for questions about sex (more symptom questions) and
    before the clinician preference. "no", "skipped" and "done" end it."""
    offer = {None: "past_visits", "yes": "past_visit"}.get(obs.past_visits)
    if offer is None:
        return choices
    at = 1 if choices[:1] == ("sensitive_questions",) else 0
    return choices[:at] + (offer,) + choices[at:]


_ANSWERED = "(counted as answered)"   # asks_left only: never stored, never shown


def _answered(obs: Observation, d: Decision) -> Observation:
    """The observation after she answers the one thing the page asks now:
    the first question, else the first choice. A choice is taken as opening
    nothing more (a decline, a "no", "that's all"), so the count never
    promises questions that may not come."""
    rec = obs.record
    if d.prompts:
        item = d.prompt_items[0]
        if item is None:   # an appointment date asked for: the first undated report
            return replace(obs, undated_reports=obs.undated_reports[1:], retry=None)
        f = Finding(item, Presence.REPORTED, _ANSWERED, asked=True)
        return replace(obs, retry=None, record=ClinicalBrief(rec.findings + (f,),
                                                             rec.not_asked, rec.not_asked_choice))
    c = d.choices[0]
    if c == "sensitive_questions":
        return replace(obs, sensitive_consent="prefer_not", record=ClinicalBrief(
            rec.findings, frozenset(SENSITIVE_ITEMS), "prefer_not"))
    if c == "female_clinician":
        return replace(obs, female_clinician=False)
    return replace(obs, past_visits="no" if c == "past_visits" else "done")


def asks_left(obs: Observation, d: Decision) -> int:
    """How many asks are left, this one included: the planner run forward,
    one answer at a time, exactly as the page asks (the first question, else
    the first choice), until it has nothing left to ask. The planner can
    change course on the way (with nothing left to ask about NICE items and
    no appointment, it stops asking), so the count is what it would really
    ask, not the length of today's list. Pure: nothing is stored."""
    n = 0
    while (d.prompts or d.choices) and n < 64:
        n += 1
        obs = _answered(obs, d)
        d = decide(obs, count=False)
    return n


def decide(obs: Observation, count: bool = True) -> Decision:
    """The decision, with every action it did not choose and the rule that
    ruled each one out. A rule that is checked and does not hold says why,
    in its own words, from the facts it tested. `remaining` says how many
    asks are left (asks_left)."""
    failed: list[tuple[str, Said]] = []
    d = _decide(obs, failed)
    d = replace(d, choices=past_visits(obs, d.choices))
    if d.explanation is None:
        d = replace(d, explanation=_EXPLAIN[d.rule]({"next": d.until}))
    ruled_out = []
    for action in Action:
        if action is d.action:
            continue
        mine = [(r, s) for r, s in failed if RULE_ACTION[r] is action]
        if mine:
            ruled_out.append(RuledOut(action, tuple(r for r, _ in mine),
                                      _join(*(s for _, s in mine)), reached=True))
        else:
            ruled_out.append(RuledOut(action, (d.rule,), Said(
                f"Not reached: {d.rule} decided first.",
                f"لم يُبلغ: حسمت {d.rule} الأمر أولًا."), reached=False))
    d = replace(d, ruled_out=tuple(ruled_out))
    return replace(d, remaining=asks_left(obs, d)) if count else d


def _decide(obs: Observation, failed: list) -> Decision:
    lang = language(obs)
    D, today = obs.appointment, obs.today
    missing = gap(obs)
    if D is None or D <= today:
        if not missing:
            reported, denied, silent = ng73_count(obs.record)
            return Decision(Action.ESCALATE, "escalate.no_appointment",
                            f"No appointment after today is in the record, so there "
                            f"is no date to plan towards, and every NG73 item is "
                            f"reported, denied or not known ({reported} of 6 1.3.1 "
                            f"items reported, {denied} denied). Two actions: book an "
                            f"appointment, and take the brief as it stands to it.",
                            offer_brief=True, language=lang)
        failed.append(("escalate.no_appointment", Said(
            "There are still questions to ask.", "ما زالت هناك أسئلة.")))
        # No date to plan towards, so nothing is better asked later: ask now,
        # and ask for the appointment date alongside (needs_appointment).
        return replace(_ask(obs, "ask.no_appointment",
                            list(missing) + [i for i in gap(obs, PRIORITY) if i not in missing],
                            f"No appointment after today is in the record, so there "
                            f"is no date to plan towards. Asking now: "
                            f"{_names(missing)}; and asking for the appointment date."),
                       needs_appointment=True)
    failed.append(("escalate.no_appointment", Said(
        f"An appointment is booked for {_day_en(D)}.",
        f"يوجد موعد محجوز في {_day_ar(D)}.")))
    failed.append(("ask.no_appointment", Said(
        f"An appointment is booked for {_day_en(D)}, so I plan around it.",
        f"يوجد موعد محجوز في {_day_ar(D)}، لذا أخطط حوله.")))
    days = (D - today).days
    if not missing:
        return Decision(Action.BRIEF, "brief.goal_met",
                        f"Every NG73 item is reported, denied or not known, {days} days "
                        f"before the appointment on {D}.", language=lang)
    n = len(missing)
    failed.append(("brief.goal_met", Said(
        f"{n} of the NICE items {'is' if n == 1 else 'are'} not answered yet.",
        f"{_n_ar(n)} من معايير NICE لم يُجب عنها بعد.")))
    if days <= BRIEF_LEAD_DAYS:
        return Decision(Action.BRIEF, "brief.deadline",
                        f"The appointment is on {D}, {days} day(s) away. The "
                        f"brief goes now; still not mentioned: {_names(missing)}.",
                        language=lang)
    failed.append(("brief.deadline", Said(
        f"The appointment is {days} days away, not within {BRIEF_LEAD_DAYS} day.",
        f"الموعد بعد {_n_ar(days)} يومًا، وليس خلال يوم واحد.")))

    c = cycle(obs)
    in_period = c is not None and c.day <= PERIOD_DAYS
    now_ok = [i for i in missing if i not in PERIOD_BOUND or in_period]
    extra = gap(obs, PRIORITY)  # supplementary may fill spare question slots
    if now_ok or obs.undated_reports:
        when = f" She is on day {c.day} of her cycle." if in_period else ""
        why = (f"Not yet mentioned and no better asked later: {_names(now_ok)}."
               if now_ok else "")
        return _ask(obs, "ask.now", now_ok + [i for i in extra if i not in missing],
                    why + when)
    failed.append(("ask.now", Said(
        "Everything left is best answered during a period, and you are not in one now.",
        "كل ما تبقّى يُجاب عنه أفضل أثناء الدورة، ولستِ فيها الآن.")))
    # Every remaining gap item is period-bound and she is not in her period.
    if c is None:
        return _ask(obs, "ask.cycle_unknown", missing,
                    f"Best reported during a period: {_names(missing)}. Fewer "
                    f"than two recorded period starts, or her period is late, "
                    f"so the next one cannot be predicted. Asking now.")
    failed.append(("ask.cycle_unknown", Said(
        f"Your next period can be predicted: it is expected on {_day_en(c.next_start)}.",
        f"يمكن توقّع دورتكِ القادمة: متوقعة في {_day_ar(c.next_start)}.")))
    if c.next_start < D:
        held = tuple(i for i in PRIORITY if i in missing)[:MAX_QUESTIONS]
        return Decision(Action.WAIT_UNTIL, "wait.next_period",
                        f"Still not mentioned: {_names(missing)}. All are best "
                        f"reported during a period. She is on day {c.day}; asked "
                        f"now she would recall a past period. Her next period is "
                        f"expected {c.next_start}, before the appointment on {D}, "
                        f"so asking then gives strictly better evidence.",
                        until=c.next_start, held=held,
                        held_prompts=tuple(QUESTIONS[i][language(obs)] for i in held),
                        language=language(obs))
    failed.append(("wait.next_period", Said(
        f"Your next period, expected on {_day_en(c.next_start)}, is not before the "
        f"appointment on {_day_en(D)}.",
        f"دورتكِ القادمة، المتوقعة في {_day_ar(c.next_start)}، ليست قبل الموعد في "
        f"{_day_ar(D)}.")))
    return _ask(obs, "wait.refused", missing,
                f"Still not mentioned: {_names(missing)}, best reported during "
                f"a period. Her next period is expected {c.next_start}, which is "
                f"not before the appointment on {D}. Waiting would miss it, so "
                f"asking now, from recall.")


# --- observation from the record: the only part that reads storage ------------

def observe(conn: sqlite3.Connection, today: date,
            last_input: str | None = None,
            retry: TrackedItem | None = None) -> Observation:
    """`last_input` is the message she just sent, if any. Without one, her
    most recent words in the record stand in: what she last wrote about an
    appointment."""
    if last_input is None:
        last_input = store.latest_encounter_text(conn)
    return Observation(
        today=today,
        appointment=store.next_appointment(conn, today),
        period_starts=tuple(date.fromisoformat(d) for d in store.period_starts(conn)),
        record=store.brief(conn),
        last_input=last_input,
        undated_reports=tuple(store.undated_reports(conn)),
        sensitive_consent=store.consent(conn, store.SENSITIVE),
        female_clinician=store.requests_female_clinician(conn),
        past_visits=store.consent(conn, store.PAST_VISITS),
        retry=retry,
    )


def show(decision: Decision) -> str:
    head = decision.action.value + (f"({decision.until})" if decision.until else "")
    lines = [f"{head}   rule: {decision.rule}", f"  why: {decision.rationale}"]
    lines += [f"  ask: {prompt}" for prompt in decision.prompts]
    lines += [f"  choice: {c}" for c in decision.choices]
    if decision.offer_brief:
        lines.append("  offer: the brief as it stands, to take to the appointment")
    return "\n".join(lines)


if __name__ == "__main__":
    import os
    import tempfile

    from schema import Finding

    TODAY = date(2027, 1, 5)
    P = Presence

    def said(item, quote, presence=P.REPORTED):
        return Finding(item, presence, quote)

    NON_PERIOD = [said(I.CHRONIC_PELVIC_PAIN, "my pelvis aches all the time"),
                  said(I.DEEP_DYSPAREUNIA, "sex doesn't hurt", P.DENIED),
                  said(I.INFERTILITY, "we are not trying for a baby", P.DENIED),
                  said(I.FAMILY_HISTORY, "my mum had endometriosis")]
    PERIOD = [said(I.DYSMENORRHOEA, "my periods stop me going to work"),
              said(I.CYCLICAL_GI, "pooing hurts on my period"),
              said(I.CYCLICAL_URINARY, "peeing is fine on my period", P.DENIED)]
    STARTS = ["2026-11-04", "2026-12-02", "2026-12-30"]   # 28-day cycle

    SCENARIOS = [
        ("1. Nothing recorded yet, appointment in 3 weeks",
         [], STARTS, "2027-01-26"),
        ("2. Only period items missing; next period before the appointment",
         NON_PERIOD, ["2026-11-14", "2026-12-12"], "2027-01-26"),
        ("3. The same record, but the appointment comes first",
         NON_PERIOD, ["2026-11-14", "2026-12-12"], "2027-01-08"),
        ("4. Every NG73 item reported or denied",
         NON_PERIOD + PERIOD, STARTS, "2027-01-26"),
        ("5. No appointment booked",
         NON_PERIOD, STARTS, None),
        ("6. Arabic record, appointment in 3 weeks",
         [said(I.DYSMENORRHOEA, "ألم الدورة يمنعني من الذهاب للعمل كل شهر")],
         STARTS, "2027-01-26"),
    ]
    for title, findings, starts, appointment in SCENARIOS:
        with tempfile.TemporaryDirectory() as tmp:
            conn = store.connect(os.path.join(tmp, "plan.db"))
            for f in findings:
                store.add_entry(conn, "2027-01-01", f)
            for s in starts:
                store.add_period_start(conn, s)
            if appointment:
                store.add_encounter(conn, appointment, "GP", "", "")
            obs = observe(conn, TODAY)
            conn.close()
        print(f"\n{title}")
        print(f"  today {obs.today}, appointment {obs.appointment}, "
              f"period starts {[str(d) for d in obs.period_starts]}")
        print("  " + show(decide(obs)).replace("\n", "\n  "))
