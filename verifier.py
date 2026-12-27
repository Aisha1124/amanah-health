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
  quote.off_item        the quote mentions the item's topic (cue words)
  quote.clinical_claim  the quote carries no staging or diagnosis claim;
                        those are reports and belong in encounters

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
from schema import CycleRelation, Finding, Presence, TrackedItem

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

_PAIN_EN = r"\b(pain\w*|hurt\w*|ache|aching|achy|cramp\w*|sore|agony|stabbing|throbbing)\b"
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
    if not CUES[item].search(normalise(original)):
        return Dropped(candidate, "quote.off_item")
    if _clinical_claim(item, original):
        return Dropped(candidate, "quote.clinical_claim")
    cycle = _enum(CycleRelation, candidate.get("cycle_relation")) or CycleRelation.UNCLEAR
    return Finding(item, presence, original, cycle)


def verify(candidates: Iterable[Any], source: str) -> Verification:
    """Every candidate is checked; only fully verified Findings come out."""
    findings: list[Finding] = []
    dropped: list[Dropped] = []
    for c in candidates:
        result = verify_one(c, source)
        if isinstance(result, Dropped):
            dropped.append(result)
        elif result not in findings:
            findings.append(result)
    return Verification(tuple(findings), tuple(dropped))
