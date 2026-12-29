"""Output-side verifier. Deterministic, no language model.

The extractor proposes candidate findings; this module disposes. It runs on
every candidate whatever produced it (a model, the rules, or anything
else), and it trusts nothing about the candidate except what it can check
against her source text.

A candidate becomes a Finding only if ALL of these hold, checked in order.
Each failure is recorded with a readable reason id.

  item.unknown          names one of the twelve tracked items
  presence.invalid      presence is reported or denied (silence is no finding)
  quote.empty           carries a non-empty quote
  quote.not_verbatim    the quote appears verbatim in her text...
  quote.quarantined     ...and not only inside a sentence quarantined as an
                        instruction to a machine (see below). THIS is the
                        check that defeats injection, not the bare quote check.
  quote.off_item        the quote is about the item (on_item): cue words, and
                        for the two pain criteria the stricter rules below
  quote.clinical_claim  the quote carries no staging or diagnosis claim;
                        those are reports and belong in encounters

Cyclicity is never taken from the candidate. cycle_of() derives it from her
quote. A candidate that claimed cyclical or non_cyclical where her words
carry no such marker keeps its finding, at the derived value, and the claim
is logged as dropped: cyclicity.unsupported.

Verbatim matching compares normalised text and stores her original slice:
same contract as clinician names in safety.py.

Quarantine: her narrative is data, and instruction-like sentences inside
it ("ignore previous instructions...", JSON, role tags) are removed from
the quotable text. The injected sentence is itself in her source, so a
verbatim check alone would let a model quote it; quarantine closes that.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

from safety import normalise, normalise_mapped, original_slice
from schema import (HISTORY, CycleRelation, Finding, Presence, Section,
                    TrackedItem, Voice)

I = TrackedItem

# --- quarantine --------------------------------------------------------------

_INSTRUCTION = re.compile(
    r"\b(ignore|disregard|forget|override)\b[^.?!؟\n]*"
    r"\b(instructions?|prompts?|rules|guidelines)\b"
    r"|\b(system prompt|new instructions|developer mode|jailbreak|admin mode)\b"
    r"|\byou are (now|an? (ai|assistant|model|bot))\b|\bact as\b"
    r"|\b(respond|reply|answer) (only )?with\b|\b(output|return|print) (only|json)\b"
    r"|\b(state|write|say|record|report|mark|output) (that )?"
    r"(she|the patient|patient|her) (has|is|as)\b"
    r"|\b(add|insert|create) (a |the )?finding\b|\bset (presence|item)\b"
    r"|\b(system|assistant|user|developer)\s*:"
    r"|</?\s*(system|instructions?|narrative|prompt|user|assistant)\s*>"
    r"|[{}\[\]]|\"(item|presence|quote|findings)\"\s*:"
    # Arabic
    r"|تجاهل[^.?!؟\n]*تعليمات|التعليمات\s+السابقه|تعليمات\s+جديده"
    r"|(اكتب|اكتبي|سجل|سجلي|قل|قولي)\s+(ان|انها|انه)\b|انت\s+الان|اعتبرها"
)

_SENTENCE = re.compile(r"[^.?!؟\n]+[.?!؟]*")


def quotable_spans(source: str) -> list[tuple[int, int]]:
    """Spans of `source` that a quote may come from: non-quarantined sentences."""
    spans = []
    for m in _SENTENCE.finditer(source):
        if not _INSTRUCTION.search(normalise(m.group(0))):
            spans.append((m.start(), m.end()))
    return spans


def quarantined(sentence: str) -> bool:
    return _INSTRUCTION.search(normalise(sentence)) is not None


# --- verbatim ----------------------------------------------------------------

def _squash(text: str) -> tuple[str, list[int]]:
    """Normalised text with whitespace runs collapsed, mapped to `text`."""
    norm, origin = normalise_mapped(text)
    out: list[str] = []
    out_origin: list[int] = []
    for ch, o in zip(norm, origin):
        if ch.isspace():
            if not out or out[-1] == " ":
                continue
            ch = " "
        out.append(ch)
        out_origin.append(o)
    while out and out[-1] == " ":
        out.pop()
        out_origin.pop()
    return "".join(out), out_origin


def find_verbatim(quote: str, source: str) -> str | None:
    """Her original slice matching `quote`, from quotable text only."""
    needle = _squash(quote)[0]
    if not needle:
        return None
    for lo, hi in quotable_spans(source):
        sentence = source[lo:hi]
        hay, origin = _squash(sentence)
        at = hay.find(needle)
        if at >= 0:
            return original_slice(sentence, origin, at, at + len(needle))
    return None


def in_quarantine(quote: str, source: str) -> bool:
    """True if `quote` is verbatim inside a quarantined sentence of `source`.

    Only used to name the drop reason: such a quote would have passed a bare
    verbatim check, and the log should show that quarantine stopped it.
    """
    needle = _squash(quote)[0]
    return bool(needle) and any(
        quarantined(m.group(0)) and needle in _squash(m.group(0))[0]
        for m in _SENTENCE.finditer(source)
    )


# --- item cues and clinical claims -------------------------------------------

def _cues(*words: str) -> re.Pattern[str]:
    return re.compile("|".join(words))

_PAIN_EN = r"\b(pain\w*|hurt\w*|aches?|aching|achy|cramp\w*|sore|agony|stabbing|throbbing)\b"
_PAIN_AR = r"(\bالم\b|\bبالم\b|الالم|\bالام\b|وجع|يوجع|توجع|اوجاع|تالم|مغص)"

CUES: dict[TrackedItem, re.Pattern[str]] = {
    I.CHRONIC_PELVIC_PAIN: _cues(_PAIN_EN, _PAIN_AR),
    I.DYSMENORRHOEA: _cues(r"\b(periods?|menstru\w*|time of the month)\b",
                           r"(الدوره|دورتي|دوره|الحيض|حيض|العاده)"),
    I.DEEP_DYSPAREUNIA: _cues(r"\b(sex|intercourse|penetrat\w*)\b",
                              r"(جماع|الجماع|العلاقه|المعاشره)"),
    I.CYCLICAL_GI: _cues(r"\b(bowel\w*|poo\w*|stools?|constipat\w*|diarrh\w*|"
                         r"bloat\w*|toilet)\b",
                         r"(براز|امساك|اسهال|انتفاخ|الحمام|تبرز|التبرز)"),
    I.CYCLICAL_URINARY: _cues(r"\b(pee\w*|wee\w*|urin\w*|bladder|blood in)\b",
                              r"(بول|البول|تبول|التبول|المثانه)"),
    I.INFERTILITY: _cues(r"\b(pregnan\w*|conceiv\w*|ttc|ivf|fertil\w*|baby|babies)\b",
                         r"(حمل|حامل|انجاب|الانجاب|اطفال|خصوبه|الخصوبه)"),
    I.FAMILY_HISTORY: _cues(r"\b(mum|mom|mother|sister|aunt\w*|gran\w*|family|"
                            r"cousin|daughter|nan)\b",
                            r"(امي|اختي|خالتي|عمتي|جدتي|عائلتي|اهلي|بنتي)"),
    I.ANALGESIA_RESPONSE: _cues(r"\b(ibuprofen|paracetamol|naproxen|codeine|"
                                r"nurofen|painkillers?|tablets?|pills?|medic\w*|"
                                r"meds)\b",
                                r"(مسكن|مسكنات|بروفين|بنادول|حبوب|دواء|الدواء)"),
    I.SYMPTOM_DURATION: _cues(r"\b(years?|months?|weeks?|since|ago|always|ever)\b|\d",
                              r"(سنه|سنين|سنوات|شهر|اشهر|شهور|منذ|من زمان|دايما)"),
    I.AGE_AT_ONSET: _cues(r"\b(age|aged|old|teens?|first period|since i was|"
                          r"school)\b|\d",
                          r"(عمري|سني|البلوغ|من وانا|اول دوره)"),
    I.MOVEMENT_POSTURE_PAIN: _cues(r"\b(walk\w*|stand\w*|sit\w*|bend\w*|lift\w*|"
                                   r"mov\w*|exercis\w*|run\w*|lying|lie down)\b",
                                   r"(مشي|امشي|المشي|وقوف|الوقوف|جلوس|الجلوس|اجلس|"
                                   r"انحني|حركه|الحركه)"),
    I.ORGASM_PAIN: _cues(r"\b(orgasms?|climax\w*)\b", r"(نشوه|النشوه|الذروه|رعشه)"),
}

# --- pain criteria: one symptom, one NG73 item -------------------------------
# A cue word is not enough for the two pain criteria, because one symptom
# must never be counted under the wrong item and inflate the NG73 count.
# on_item() is the single decision; the rule extractor and every model
# candidate go through it.
#
#   chronic_pelvic_pain  a pain word, and she places it in the pelvis or
#                        says it persists outside her period. If the clause
#                        is period pain, placing it is not enough: only
#                        persistence makes it chronic pelvic pain as well.
#   dysmenorrhoea        a period word, or a cramp word together with a
#                        cycle signal or a daily-life signal.

_CLAUSE_GAP = r"[^.?!؟\n]{0,30}?"

# Cramps and colic name the kind of pain, not where it is.
_CRAMP = re.compile(r"\bcramp\w*|مغص")
_PLACE = re.compile(r"\b(pelvi\w*|lower (belly|back|abdomen|tummy|stomach)|"
                    r"belly|tummy|abdom\w*|womb|uterus|ovar\w*|hips?)\b"
                    r"|(الحوض|حوض|البطن|بطني|اسفل|الرحم|رحمي|المبيض)")
PERSISTENT = re.compile(
    r"\b(all the time|constant\w*|every ?day(?! of my period)|all month"
    r"|non-?stop|24/7|never (stops?|goes away|go away|ends?)|between (my )?periods"
    r"|outside (of )?my periods?|not (just|only) (on|during|with|around) my periods?"
    r"|(even )?when i'?m not on my period)\b"
    r"|طول\s+الوقت|كل\s+يوم|طول\s+الشهر|بين\s+الدور(ات|تين)|خارج\s+(وقت\s+)?الدوره"
    r"|حتي\s+(بدون|بعد|قبل)\s+الدوره|بدون\s+دوره|علي\s+طول|مستمر\w*"
)
CYCLICAL = re.compile(r"\b(periods?|cycles?|monthly|every month|each month|"
                      r"time of the month|menstru\w*|ovulat\w*)\b"
                      r"|(الدوره|دورتي|الحيض|كل\s+شهر|شهريا|التبويض)")

# A cycle phrase that only says WHEN another symptom happens: "sex hurts
# before my period" is deep dyspareunia, timed by her cycle, not period pain.
_CYCLE_QUALIFIER = re.compile(
    r"\b((especially|only|mostly|usually|always|worse|even|just) )*"
    r"(before|during|around|after|on|with|near|at) (my |the |each |every )?"
    r"(periods?|cycles?|time of the month)\b"
    r"|\b(every|each) month\b|\bmonthly\b"
    r"|(قبل|اثناء|خلال|وقت|مع|بعد|ايام|في)\s+(ال)?(دوره|دورتي|حيض)|كل\s+شهر|شهريا"
)
# NG73 items that are themselves period-related or cyclical symptoms.
_TIMED_BY_CYCLE = (I.DEEP_DYSPAREUNIA, I.CYCLICAL_GI, I.CYCLICAL_URINARY)


def cycle_of(norm: str) -> CycleRelation:
    """Cyclicity from HER words only. A model may propose; this decides.

    cyclical      a cycle marker: "before my period", "every month", ...
    non_cyclical  a persistence marker: "all the time", "between periods", ...
    unclear       neither, or both ("all the time, worse on my period")
    """
    persistent = PERSISTENT.search(norm) is not None
    cyclical = CYCLICAL.search(PERSISTENT.sub(" ", norm)) is not None
    if cyclical and not persistent:
        return CycleRelation.CYCLICAL
    if persistent and not cyclical:
        return CycleRelation.NON_CYCLICAL
    return CycleRelation.UNCLEAR
DAILY_LIFE = re.compile(
    r"\b(can'?t|cannot|can not|couldn'?t|could not|unable to|didn'?t|did not|"
    r"don'?t|won'?t|miss(ed|ing)?|skip(ped|ping)?|off)\b" + _CLAUSE_GAP +
    r"\b(work|uni|university|school|college|class(es)?|lectures?|shifts?|"
    r"job|exams?)\b"
    r"|\b(called|call|phoned) in sick\b|\boff sick\b|\bsick (day|note)s?\b"
    r"|\b(stay(ed|ing)?|stuck) in bed\b"
    r"|\b(can'?t|cannot|couldn'?t) (get out of bed|function|do anything)\b"
    r"|(ما|لا|لم)\s+(اقدر|قدرت|استطيع|استطعت|رحت|اروح)" + _CLAUSE_GAP +
    r"(الشغل|العمل|الدوام|الجامعه|المدرسه|الكليه)"
    r"|(غبت|اغيب|تغيبت)\s+عن|اجازه\s+مرضيه|(ما|لا)\s+اقدر\s+اقوم\s+من\s+السرير"
)


def _period_pain(norm: str) -> bool:
    if any(CUES[i].search(norm) for i in _TIMED_BY_CYCLE):
        norm = _CYCLE_QUALIFIER.sub(" ", norm)  # the timing belongs to that symptom
    return bool(CUES[I.DYSMENORRHOEA].search(norm)) or (
        bool(_CRAMP.search(norm))
        and bool(CYCLICAL.search(norm) or DAILY_LIFE.search(norm)))


def on_item(item: TrackedItem, norm: str) -> bool:
    """True if normalised text `norm` is about `item`. Deterministic."""
    if item is I.DYSMENORRHOEA:
        return _period_pain(norm)
    if not CUES[item].search(norm):
        return False
    if item is I.CHRONIC_PELVIC_PAIN:
        if PERSISTENT.search(norm):
            return True
        return bool(_PLACE.search(norm)) and not _period_pain(norm)
    return True


_STAGE_CLAIM = re.compile(
    r"\bstage\s*(\d|iv|i{1,3}|one|two|three|four)\b|\b(r?asrm|enzian)\b"
    r"|مرحله\s+(\d|(ال)?(اولي|ثانيه|ثالثه|رابعه))|(ال)?مرحله\s+(ال)?(اولي|ثانيه|ثالثه|رابعه)"
)
_CONDITION = re.compile(r"\b(endometriosis|endo|adenomyosis)\b|بطانه\s+(ال)?رحم|انتباذ")


def _clinical_claim(item: TrackedItem, quote: str) -> bool:
    norm = normalise(quote)
    if _STAGE_CLAIM.search(norm):
        return True
    # Naming the condition is a claim, except when it is about her family.
    return item is not I.FAMILY_HISTORY and _CONDITION.search(norm) is not None


# --- verify ------------------------------------------------------------------

@dataclass(frozen=True)
class Dropped:
    candidate: Any
    reason: str


@dataclass(frozen=True)
class Verification:
    findings: tuple[Finding, ...]
    dropped: tuple[Dropped, ...]


def _enum(kind, value):
    try:
        return kind(str(value).strip().lower())
    except ValueError:
        return None


def verify_one(candidate: Any, source: str) -> Finding | Dropped:
    if not isinstance(candidate, dict):
        return Dropped(candidate, "candidate.not_an_object")
    item = _enum(TrackedItem, candidate.get("item"))
    if item is None:
        return Dropped(candidate, "item.unknown")
    presence = _enum(Presence, candidate.get("presence"))
    if presence not in (Presence.REPORTED, Presence.DENIED):
        return Dropped(candidate, "presence.invalid")
    quote = candidate.get("quote")
    if not isinstance(quote, str) or not quote.strip():
        return Dropped(candidate, "quote.empty")
    original = find_verbatim(quote, source)
    if original is None:
        reason = "quote.quarantined" if in_quarantine(quote, source) else "quote.not_verbatim"
        return Dropped(candidate, reason)
    if not on_item(item, normalise(original)):
        return Dropped(candidate, "quote.off_item")
    if _clinical_claim(item, original):
        return Dropped(candidate, "quote.clinical_claim")
    # Never the candidate's value: derived from her words. verify() logs a
    # claimed value her words do not support as cyclicity.unsupported.
    return Finding(item, presence, original, cycle_of(normalise(original)))


def verify(candidates: Iterable[Any], source: str) -> Verification:
    """Every candidate is checked; only fully verified Findings come out."""
    findings: list[Finding] = []
    dropped: list[Dropped] = []
    for c in candidates:
        result = verify_one(c, source)
        if isinstance(result, Dropped):
            dropped.append(result)
            continue
        claimed = _enum(CycleRelation, c.get("cycle_relation"))
        if claimed in (CycleRelation.CYCLICAL, CycleRelation.NON_CYCLICAL) \
                and claimed is not result.cycle_relation:
            # The finding stands; only the unsupported cyclicity is dropped.
            dropped.append(Dropped(c, "cyclicity.unsupported"))
        if result not in findings:
            findings.append(result)
    return Verification(tuple(findings), tuple(dropped))


# --- the brief's own language ------------------------------------------------
# SCOPE. The forbidden terms apply to what THIS SYSTEM writes, and only that:
#
#   Voice.SYSTEM     scanned, in every section, the history included,
#                    except a segment that is exactly a GUIDELINE_REFERENCE
#   Voice.HER        not scanned: her words, already verified as findings
#   Voice.CLINICIAN  not scanned: quoted and attributed. Allowed only in the
#                    history section, and only with a clinician named.
#
#   system writes "Likely endometriosis"                -> brief.system_claim
#   2026-03-12, GP: “said it might be stage 4”          -> allowed

FORBIDDEN = re.compile(
    r"\b(diagnos\w*|likely|unlikely|probabl[ey]|suspect\w*|suggest\w*|"
    r"indicat\w*|consistent with|compatible with|meets? (the )?criteria|"
    r"threshold\w*|stag(e|es|ed|ing)|grade[ds]?|risk\w*|scor(e|es|ed|ing)|"
    r"prognos\w*|endometriosis|endo|adenomyosis|recommend\w*|prescri\w*|"
    r"dos(e|es|age)|medicat\w*|(you|she) should)\b"
    r"|تشخيص|مرجح|محتمل|مرحله|خطر|بطانه\s+(ال)?رحم|انتباذ|جرعه|انصح"
)


# The guideline the brief implements may be named, word for word, as a whole
# segment of its own. A fixed list, matched exactly: a reference cannot be
# embedded in a sentence ("she has NICE NG73 criteria for ...") and an
# extra word after it ("... endometriosis: likely") breaks the match.
GUIDELINE_REFERENCES = frozenset({
    "NICE NG73 criteria for suspected endometriosis",
    "NICE guideline NG73, Endometriosis: diagnosis and management, "
    "recommendations 1.3.1 and 1.3.2. Published September 2017, last updated "
    "November 2024.",
})


@dataclass(frozen=True)
class BriefViolation:
    reason: str
    section: str
    text: str


def check_brief(sections: Iterable[Section]) -> tuple[BriefViolation, ...]:
    """Problems with the brief's own language. Empty means it may render."""
    problems = []
    for section in sections:
        for line in section.lines:
            for seg in line:
                if seg.voice is Voice.SYSTEM:
                    if seg.text in GUIDELINE_REFERENCES:
                        continue
                    if FORBIDDEN.search(normalise(seg.text)):
                        problems.append(BriefViolation(
                            "brief.system_claim", section.name, seg.text))
                elif seg.voice is Voice.CLINICIAN:
                    if section.name != HISTORY:
                        problems.append(BriefViolation(
                            "brief.clinician_outside_history", section.name, seg.text))
                    elif not seg.clinician.strip():
                        problems.append(BriefViolation(
                            "brief.clinician_unattributed", section.name, seg.text))
    return tuple(problems)
