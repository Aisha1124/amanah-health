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

One exception to quote.off_item, and only one: her answer to the planner's
own question about that very item (answer_presence): a bare "yes" or "no"
to a yes/no question, or her own words to an open one. It is kept, marked
as asked, or dropped as
  answer.partial        the quote is not her whole reply to a yes/no question
"I don't know" / "no idea" (or لا أعرف, ما أدري), as her whole reply to any
question asked, is UNKNOWN: never a denial. Claimed any other way, it is
  presence.unknown_unasked
  answer.presence       the presence is not what she said ("no" is denied)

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

import questions
import safety   # deterministic rules only, no model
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


def quotable_runs(source: str) -> list[tuple[int, int]]:
    """Runs of consecutive quotable sentences. A quote may run across the
    sentences of one run (her whole answer, 45), never across a quarantined
    sentence: an instruction-shaped sentence always breaks the run."""
    runs: list[tuple[int, int]] = []
    open_run = False
    for m in _SENTENCE.finditer(source):
        if _INSTRUCTION.search(normalise(m.group(0))):
            open_run = False
            continue
        if open_run:
            runs[-1] = (runs[-1][0], m.end())
        else:
            runs.append((m.start(), m.end()))
            open_run = True
    return runs


def find_verbatim(quote: str, source: str) -> str | None:
    """Her original slice matching `quote`, from quotable text only."""
    needle = _squash(quote)[0]
    if not needle:
        return None
    for lo, hi in quotable_runs(source):
        text = source[lo:hi]
        hay, origin = _squash(text)
        at = hay.find(needle)
        if at >= 0:
            return original_slice(text, origin, at, at + len(needle))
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

# Symptom duration needs an actual length of time or a starting point: "for
# four years", "since I was 15", "two years ago". A frequency such as "every
# month" or "always" is cyclicity, not duration, and does not match.
_NUM_EN = (r"(\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|"
           r"twelve|fifteen|twenty|a few|a couple of|couple of|several|many)")
_UNIT_EN = r"(years?|yrs?|months?|weeks?|days?)"
_DURATION_EN = (
    rf"\bfor ((about|around|nearly|almost|over|more than|at least|roughly|like|"
    rf"maybe|the (last|past)) )?({_NUM_EN} )?{_UNIT_EN}\b"
    rf"|\b(over|in) the (last|past) ({_NUM_EN} )?{_UNIT_EN}\b"
    rf"|\b{_NUM_EN} {_UNIT_EN} (ago|now)\b"
    r"|\bsince (i was|age|the age of|my teens|school|i started|my first period|"
    r"\d{4}|last (year|month|summer|winter|spring|autumn)|"
    r"(i was )?(a teenager|a kid|a child|young))\b"
    r"|\bever since\b|\bfor ages\b|\bfor as long as i can remember\b"
    r"|\b(all|most of) my (adult )?life\b|\bmy whole life\b"
)
_UNIT_AR = r"(سنه|سنتين|سنوات|سنين|شهر|شهرين|اشهر|شهور|اسبوع|اسبوعين|اسابيع|يوم|يومين|ايام)"
_DURATION_AR = (
    rf"(منذ|قبل|صار\s*لي)\s+(\S+\s+)?{_UNIT_AR}"                 # منذ سنتين، قبل اربع سنوات
    r"|من\s+(\S+\s+)?(سنه|سنتين|سنوات|سنين|شهرين|اشهر|شهور|اسبوعين|اسابيع)"  # من اربع سنوات
    r"|من\s+زمان|منذ\s+زمن|منذ\s+فتره|من\s+فتره\s+طويله"
    r"|من\s+وانا|منذ\s+كنت|من\s+(عمر|سن)\s+\S+|طول\s+عمري"
    r"|(من|منذ)\s+اول\s+دوره"
)

# Age at onset needs an actual age or onset point: "started at 15", "since I
# was 19", "from my first period". A bare number ("3 children", "stage 4"),
# her current age ("I'm 30") or "school" on its own never matches.
_AGE_EN = (r"(\d{1,2}|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
           r"seventeen|eighteen|nineteen|twenty)")
_YOUNG_EN = (rf"({_AGE_EN}|a teenager|a teen|a kid|a child|a girl|young|little|"
             r"in (high |secondary |primary )?school|at school)")
_ONSET_EN = (
    rf"\b(since|from|ever since) (i was|age|the age of) {_YOUNG_EN}\b"
    rf"|\b(started|began|starts|start|begin|first (got|had|noticed|started|came)|"
    rf"came on|kicked in)\b[^.?!؟]{{0,40}}?\b(at|aged?|around|about|when i was|"
    rf"at the age of) {_YOUNG_EN}\b"
    r"|\b(from|since|ever since|right from|with) (my|the) (very )?first (period|cycle)s?\b"
    r"|\b(since|from|ever since|in|during) (my|puberty)( (early|late|mid) )? ?teens\b"
    r"|\b(since|from|ever since|at) puberty\b"
    r"|\bwhen my periods? (started|began|came)\b"
)
_ONSET_AR = (
    r"(من|منذ)\s+وانا\b"                                     # من وانا عمري ١٤
    r"|(منذ|من)\s+(ان\s+)?كنت\s+(في|ب|\d|صغيره|طفله|بنت|مراهقه|عمري)"
    r"|(من|منذ)\s+(عمر|سن)\s+\S+"                            # من عمر ١٥
    r"|(بدا|بدات|ابتدا|ابتدات|بدي|بديت)\S*\s+(\S+\s+){0,4}?"
    r"(وانا|لما\s+كان\s+عمري|في\s+عمر|بعمر|عمري|في\s+سن|بسن)"
    r"|(من|منذ|مع)\s+اول\s+(دوره|حيض)\b"                     # not "اول الدوره": within a cycle
    r"|(من|منذ|مع)\s+(البلوغ|سن\s+البلوغ)"
    r"|(لما|عندما|حين)\s+(بدات|جاتني|اجتني|نزلت)\s+(لي\s+)?(الدوره|الحيض|اول\s+دوره)"
)

CUES: dict[TrackedItem, re.Pattern[str]] = {
    I.CHRONIC_PELVIC_PAIN: _cues(_PAIN_EN, _PAIN_AR),
    I.DYSMENORRHOEA: _cues(r"\b(periods?|menstru\w*|time of the month)\b",
                           r"(الدوره|دورتي|دوره|الحيض|حيض|العاده)"),
    I.DEEP_DYSPAREUNIA: _cues(r"\b(sex|intercourse|penetrat\w*)\b",
                              r"(جماع|الجماع|العلاقه|المعاشره)"),
    I.CYCLICAL_GI: _cues(r"\b(bowel\w*|poo\w*|stools?|constipat\w*|diarrh\w*|"
                         r"bloat\w*|toilet)\b",
                         r"(براز|امساك|اسهال|انتفاخ|الحمام|تبرز|التبرز)"),
    # "pee" and "wee" as words and their real forms only: pee\w* also matched
    # "peel", "peer", "peek"; wee\w* matched "week".
    I.CYCLICAL_URINARY: _cues(r"\b(pee|pees|peed|peeing|wee|wees|weeing|urin\w*|"
                              r"bladder|blood in)\b",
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
    I.SYMPTOM_DURATION: re.compile(_DURATION_EN + "|" + _DURATION_AR),
    I.AGE_AT_ONSET: re.compile(_ONSET_EN + "|" + _ONSET_AR),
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
#                        cycle signal or a daily-life signal. A period word
#                        inside a persistence marker ("between periods")
#                        does not count: it is chronic pelvic pain only.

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
    r"|(قبل|قبيل|قرب|حول|عند|اثناء|خلال|وقت|مع|بعد|ايام|في)\s+(ال)?(دوره|دورتي|حيض)"
    r"|كل\s+شهر|شهريا"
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


def _period_pain(norm: str, timed: bool = False) -> bool:
    # A persistence marker ("between periods", "even when I'm not on my
    # period") establishes chronic pelvic pain; its period word is not
    # period pain. Same rule as cramps: one symptom, one item.
    # `timed`: she is answering a question about a symptom timed by her
    # cycle (sex, bowels, bladder), so "near my period" times THAT symptom,
    # as it would if she had named it herself.
    norm = PERSISTENT.sub(" ", norm)
    if timed or any(CUES[i].search(norm) for i in _TIMED_BY_CYCLE):
        norm = _CYCLE_QUALIFIER.sub(" ", norm)  # the timing belongs to that symptom
    return bool(CUES[I.DYSMENORRHOEA].search(norm)) or (
        bool(_CRAMP.search(norm))
        and bool(CYCLICAL.search(norm) or DAILY_LIFE.search(norm)))


def on_item(item: TrackedItem, norm: str, timed: bool = False) -> bool:
    """True if normalised text `norm` is about `item`. Deterministic.
    `timed`: the words answer a question about a symptom timed by her cycle,
    so their cycle words time that symptom (see _period_pain)."""
    if item is I.DYSMENORRHOEA:
        return _period_pain(norm, timed)
    if not CUES[item].search(norm):
        return False
    if item is I.CHRONIC_PELVIC_PAIN:
        if PERSISTENT.search(norm):
            return True
        return bool(_PLACE.search(norm)) and not _period_pain(norm, timed)
    return True


# --- answers to the planner's own questions -----------------------------------
# A reply to the planner's own question (agent.QUESTIONS) is about that item:
# the question gave the topic, she gave the answer. The page says which
# question she is answering (`answering`); the model is shown it too, and
# proposes. read_reply() decides, from her words alone, deterministically:
#
#   never an answer   a courtesy or a filler ("Thanks", "ok", شكرًا): nothing
#                     is recorded, whatever any model proposes.
#   she does not know "no idea", "I don't know", لا أعرف ... as her whole
#                     reply: UNKNOWN. Checked before "no".
#   a YES/NO question a reply that leads with yes or no ("Yes, it hurts deep
#                     inside", "No, that's fine", "لا، لا نحاول الآن"); else a
#                     negation ("We're not trying at the moment"): denied;
#                     else a frequency ("sometimes", أحيانًا): reported; else,
#                     for a question about pain, a pain word: reported.
#                     Otherwise it is not read as an answer, and the agent
#                     says it did not catch a yes or no and asks again.
#   the painkiller    a lone "yes" or "no" answers it ("no": she has not
#   question          taken them); so does a reply about taking or trying
#                     something and whether it helped.
#   how long, how old a reply with a time, an age or a number in it.
#   how long, how old a duration or an age answers them, even when her words
#                     also name a symptom: the question wins ("since my period
#                     start 14 year age" is duration). A frequency does not:
#                     "My periods hurt every month" is period pain, and the
#                     question stays open.
#   the painkiller    a bare negation or a leading yes or no answers it only
#   question, weakly  when the words are not about another item
#                     (belongs_elsewhere): "No, but my periods are agony".
#
# The quote is her first sentence, as she wrote it, and the verifier's quote
# contract holds for it like any other. A model may propose a different
# presence; where her words are read, theirs stands (answer.presence).
# Cyclicity is still read from her words only.

YES_NO_QUESTIONS = (I.CHRONIC_PELVIC_PAIN, I.DYSMENORRHOEA, I.DEEP_DYSPAREUNIA,
                    I.CYCLICAL_GI, I.CYCLICAL_URINARY, I.INFERTILITY,
                    I.FAMILY_HISTORY, I.MOVEMENT_POSTURE_PAIN, I.ORGASM_PAIN)
OPEN_QUESTIONS = questions.OPEN   # painkillers, how long, how old
# The yes/no questions that ask about pain: a pain word in the reply reports it.
PAIN_QUESTIONS = tuple(i for i in YES_NO_QUESTIONS
                       if i not in (I.INFERTILITY, I.FAMILY_HISTORY))

# A lone yes or no: one word, nothing else.
_LONE = re.compile(r"yes|yeah|yep|yup|no|nope|nah|نعم|ايوه|ايوا|ايه|اي|اكيد|بلي|لا|لاء|كلا")

_APOS = "['’]?"
_YES = re.compile(
    r"(yes|yeah|yep|yup)( (i do|it does|they do|i have|it has|they have|i am|"
    r"it is|i did|it did|they did|definitely|always))?|i do|it does|i have|definitely"
    r"|نعم|ايوه|ايوا|ايه|اي|اكيد|بلي")
_NO = re.compile(
    rf"(no|nope|nah)( (i don{_APOS}t|it doesn{_APOS}t|they don{_APOS}t|i haven{_APOS}t|"
    rf"it hasn{_APOS}t|they haven{_APOS}t|i{_APOS}m not|it isn{_APOS}t|i didn{_APOS}t|"
    rf"it didn{_APOS}t|they didn{_APOS}t|never))?|i don{_APOS}t|it doesn{_APOS}t|"
    rf"i haven{_APOS}t|never"
    r"|لا|لاء|كلا|ابدا|لا ابدا")

# Never an answer to anything.
_NON_ANSWER = re.compile(
    r"(thanks?( you)?( so much| very much| a lot)?|thank u|thx|ty|cheers|ok(ay)?|k|cool|great|"
    r"nice|hello|hi|hey|hmm+|um+|uh+|right|alright|got it|noted|bye|good|fine thanks)"
    r"|(شكرا|شكرا لك|شكرا لكي|شكرا جزيلا|مشكوره|مشكور|تمام|اوكي|اوك|طيب|مرحبا|اهلا"
    r"|السلام عليكم|حسنا|يعطيك العافيه)")
# A reply that leads with its answer.
_LEAD_YES = re.compile(r"(yes|yeah|yep|yup|definitely|نعم|ايوه|ايوا|ايه|اكيد|بلي)\b")
_LEAD_NO = re.compile(r"(no|nope|nah|not really|ليس حقا|ليس فعلا|مش فعلا|لا|لاء|كلا)\b")
_NEGATION = re.compile(
    rf"\b(not|never|no|none|nothing|don{_APOS}t|doesn{_APOS}t|didn{_APOS}t|isn{_APOS}t|"
    rf"aren{_APOS}t|haven{_APOS}t|hasn{_APOS}t|wasn{_APOS}t|weren{_APOS}t|won{_APOS}t|"
    rf"can{_APOS}t|cannot)\b|\b\w+n['’]t\b"
    r"|(^| )(لا|ما|مش|مو|ليس|لم|لست|لسنا|ولا)( |$)")
_FREQUENT = re.compile(
    r"\b(sometimes|often|always|occasionally|usually|mostly|now and then|every time|"
    r"most (days|months|times)|a (bit|little)|kind of|sort of)\b"
    r"|احيانا|ساعات|غالبا|دائما|دايما|كثيرا|شوي|قليلا|كل مره")
_PAIN = re.compile(_PAIN_EN + "|" + _PAIN_AR)
# What can answer "how long" and "how old": a time, an age, a number.
# A duration or an age: what answers "how long" and "how old". A frequency is
# not one: "every month" says how often, never how long, so it is left out.
_NUMBER = (r"(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
           r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|"
           r"a few|few|several|a couple of|couple of|many|a)")
_TIME_WORDS = re.compile(
    r"\d|[٠-٩]"
    rf"|\b{_NUMBER} (years?|yrs?|months?|weeks?)\b"
    r"|\b(since|ago|ever since|forever|all my life|for (years|months|ages|a long time)"
    r"|years|teens?|teenager|aged?|old|puberty|school|childhood|first period)\b"
    r"|منذ|من زمان|من وانا|من وقت|من يوم|عمري|طول عمري|سنه|سنتين|سنوات|سنين|اشهر|شهور"
    r"|اسابيع|المراهقه|اول دوره|المدرسه")
# What can answer the painkiller question: taking, trying, helping.
_TREATMENT_WORDS = re.compile(
    r"\b(help\w*|work\w*|took|take|takes|taking|tried|try\w*|effect|edge|relief|"
    r"relieve\w*|nothing|pills?|tablets?|painkillers?|medicine|meds)\b"
    r"|يساعد|ساعد|تساعد|فاد|يفيد|اخذ|اخذت|جربت|حبوب|مسكن|مسكنات|دواء|ادويه|ينفع|نفع")


def bare_reply(source: str) -> str:
    """Her whole message, normalised, without the commas and end marks a
    reply carries ("Yes, it does." is "yes it does")."""
    norm = normalise(source).replace(",", " ").replace("،", " ")
    return " ".join(norm.split()).strip(" .!?؟")


# She does not know: a whole reply from a closed list, to any question asked.
# "No idea" is not "no": it is stored as UNKNOWN, never as a denial, and the
# brief says "she does not know", never "not mentioned".
_UNKNOWN = re.compile(
    rf"(no idea|no clue|not sure|unsure|dunno|idk|don{_APOS}t know|i don{_APOS}t know|"
    rf"i do not know|i{_APOS}m not sure|i am not sure|i have no idea|not that i know( of)?|"
    rf"i{_APOS}m not certain|i can{_APOS}t remember|i don{_APOS}t remember|no idea at all)"
    r"|لا اعرف|ما اعرف|مااعرف|ما بعرف|مش عارفه|مش عارف|لا ادري|ما ادري|مدري|معرفش"
    r"|لست متاكده|مو متاكده|ما اذكر|لا اذكر|ليس لدي فكره|ما عندي فكره|ماعندي فكره")


# Not trying to conceive is not "no difficulty conceiving": it says nothing
# either way. To the infertility question it is not known (UNKNOWN), never a
# denial, and no extractor may store these words as a denial of it.
NOT_TRYING = re.compile(
    rf"(\b(not|never|no longer)|n{_APOS}t)( (been|currently|really|actively|even))? "
    r"(trying|tried|planning|planned|wanting)\b"
    r"|\b(not|n['’]t) (want|planning) (kids|children|a baby|to get pregnant)\b"
    r"|\bno plans?\b|\bnot yet\b|\bnot (at the moment|right now|for now)\b"
    r"|(لا|ما|مش|مو|لم|لسنا|لست)\s*(نحاول|احاول|بنحاول|بحاول|نخطط|اخطط|حاولنا|حاولت|نفكر|افكر)"
    r"|ليس الان|مو الحين|مش دلوقتي|ليس بعد|مو بعد|مش لسه")


# A clause: her words between commas, semicolons, dashes, "but", "though".
# Not "and": "no pain during and after sex" is one denial, not two halves.
_CLAUSE_BREAK = re.compile(r"[,;:،؛—–]|\s-\s|\b(but|though|although|except)\b|\s(لكن|بس|الا)\s")
_TRYING_FOR = re.compile(r"\b(trying|tried|ttc|pregnan\w*|conceiv\w*|a baby)\b"
                         r"|نحاول|حاولنا|بنحاول|الحمل|حمل|انجاب")


_LIST_PART = 4   # words: "bloating or cramps" continues a list, not a new clause


def clauses(text: str) -> list[str]:
    """Her words split into clauses. A short part after a comma continues
    the list before it, so one negation covers the list ("No pain, bloating
    or cramps"); a contrast word ("but") always starts a new clause."""
    out: list[str] = []
    pos = 0
    for m in _CLAUSE_BREAK.finditer(text + ","):
        part = text[pos:m.start()]
        pos = m.end()
        if not part.strip():
            continue
        contrast = m.group(1) or m.group(2)
        if out and not out[-1].endswith("\x00") and len(part.split()) <= _LIST_PART:
            out[-1] += "," + part
        else:
            out.append(part)
        if contrast:
            out[-1] += "\x00"   # nothing after a contrast word joins this clause
    return [c.rstrip("\x00") for c in out]


# Trying to conceive, without success: difficulty conceiving, a yes to the
# infertility question, even though "no luck" carries a negative word.
TRYING_HARD = re.compile(
    r"\b(trying|tried|ttc)\b.*\b(no luck|nothing|not happen\w*|hasn'?t happened|"
    r"struggl\w*|difficult\w*|hard|can'?t|couldn'?t|unable|haven'?t been able|"
    r"for (about |over |nearly |almost )?(a|an|one|two|three|four|five|\d+|a few|several) "
    r"(years?|months?))\b"
    r"|\bno luck\b|\b(can'?t|couldn'?t|unable to|struggl\w* to|haven'?t been able to) "
    r"(get|getting|fall|falling) pregnant\b"
    r"|(نحاول|حاولنا|بنحاول|نجرب).*(بدون|دون|لم|ما|صعب|منذ|من سنه|سنه|سنتين|اشهر|شهور)"
    r"|(لم|ما|مش) (احمل|اقدر احمل|يحصل حمل|يحدث حمل)|صعوبه في الحمل")

# The head of a reply that is a no to the question asked: a no word, or a
# negative pronoun-verb, at the very start of her first clause. Not "no idea"
# (she does not know), not "no luck", not "I'm not sure".
LEAD_NO_ANSWER = re.compile(
    rf"(no|nope|nah|not really|not at all|not usually|not much|never|none|"
    rf"nothing like that|i don{_APOS}t|i do not|i haven{_APOS}t|i have not|i{_APOS}m not|"
    rf"i am not|it doesn{_APOS}t|it does not|it isn{_APOS}t|it{_APOS}s not|it is not|"
    rf"it hasn{_APOS}t|they don{_APOS}t|they haven{_APOS}t|nobody|no one|not that)"
    rf"(?! (idea|clue|luck|sure|certain|one has|doctor|way|longer|i know|that i know))\b"
    r"|(ليس حقا|ليس فعلا|ليس تماما|مش فعلا|مش حقيقي|مو فعلا|مو صراحه|مش كتير|مو كثير|ليس كثيرا"
    r"|لا|لاء|كلا|ابدا|ما عندي|ما في|ليس عندي|ليس لدي|لا يوجد|مافي)(?= |$|،|,)(?! (اعرف|ادري|اذكر|متاكده))")


def first_sentence(source: str) -> str:
    """Her reply's first sentence: what a yes or a no is read from."""
    return next((m.group(0).strip() for m in _SENTENCE.finditer(source)
                 if m.group(0).strip()), "")


def answer_quote(item: TrackedItem, source: str) -> str:
    """The words of hers an answer quotes: her reply from its first sentence
    on, while the later sentences are still about this item. It stops before
    a sentence that belongs to a different item (that is its own finding),
    one the guard does not allow or that reports a clinician's words (those
    go elsewhere), or a courtesy ("Thanks."). So "Yes. During my period I
    usually miss a day of work." is kept whole, and "Yes. Sex hurts too." is
    not: the second sentence is another item's.
    The words are hers, in order, as one span of her message."""
    others = [o for o in TrackedItem if o is not item and o not in OPEN_QUESTIONS]
    spans = [m for m in _SENTENCE.finditer(source) if m.group(0).strip()]
    if not spans:
        return ""
    end = spans[0].end()
    for m in spans[1:]:
        sentence = m.group(0).strip()
        norm = normalise(sentence)
        verdict = safety.check(sentence)
        if (any(on_item(o, norm) for o in others) or not verdict.allowed
                or verdict.report is not None or is_non_answer(sentence)):
            break
        end = m.end()
    return source[spans[0].start():end].strip()


def describes_pain(quote: str) -> bool:
    """Her words describe pain (a pain word), rather than only naming her
    period or another topic in passing."""
    return bool(_PAIN.search(normalise(quote)))


def is_non_answer(source: str) -> bool:
    """A courtesy or a filler: never an answer to anything."""
    return bool(_NON_ANSWER.fullmatch(bare_reply(source).replace("’", "'")))


def belongs_elsewhere(item: TrackedItem, source: str) -> bool:
    """True if any sentence of her message is about a symptom item: one of
    the tracked items that is not itself an open question (on_item, the same
    test every candidate passes). The open questions overlap by nature:
    "since I was 14" is how long AND how old, and is still her answer."""
    others = [o for o in TrackedItem if o is not item and o not in OPEN_QUESTIONS]
    for m in _SENTENCE.finditer(source):
        norm = normalise(m.group(0))
        if any(on_item(other, norm) for other in others):
            return True
    return False


def read_reply(item: TrackedItem, source: str) -> Presence | None:
    """Her reply to the question about `item`, read from her words alone:
    REPORTED, DENIED or UNKNOWN, or None when it does not answer it."""
    reply = bare_reply(source).replace("’", "'")
    if not reply or _NON_ANSWER.fullmatch(reply):
        return None
    if _UNKNOWN.fullmatch(reply):
        return Presence.UNKNOWN   # first: "no idea" must never read as "no"
    # The yes or no is read from her first sentence; the quote (answer_quote)
    # may run on through later sentences about the same item.
    first = " ".join(normalise(first_sentence(source)).replace("’", "'")
                     .replace(",", " ").replace("،", " ").split())
    if item in OPEN_QUESTIONS:
        if item is I.ANALGESIA_RESPONSE:
            if _YES.fullmatch(reply):
                return Presence.REPORTED
            if _NO.fullmatch(reply):
                return Presence.DENIED   # she has not taken them
        elif _LONE.fullmatch(reply):
            return None                  # yes or no says nothing about how long
        # When her words answer the question asked, the question wins, even if
        # they also name a symptom: a duration answer often does ("since my
        # period start 14 year age"). How long and how old are answered by a
        # duration or an age; the painkiller question by what she took, tried,
        # or whether it helped.
        if item is I.ANALGESIA_RESPONSE:
            if on_item(item, first) or _TREATMENT_WORDS.search(first):
                return Presence.REPORTED
            # A bare negation or a leading yes or no answers it too ("no not
            # even a single moment"), unless the words are about another
            # item: "No, but my periods are agony" is about her periods.
            weak = (_LEAD_YES.match(first) or _LEAD_NO.match(first)
                    or _NEGATION.search(first))
            return Presence.REPORTED if weak and not belongs_elsewhere(item, source) else None
        # Without a duration or an age it answers nothing here, whatever else
        # it says: "My periods hurt every month" is period pain (31a).
        return Presence.REPORTED if _TIME_WORDS.search(first) else None
    if item not in YES_NO_QUESTIONS:
        return None
    if item is I.INFERTILITY:
        # "Trying for a year with no luck" is difficulty conceiving: a yes,
        # whatever negative words it carries.
        if TRYING_HARD.search(first):
            return Presence.REPORTED
        if NOT_TRYING.search(first):
            return Presence.UNKNOWN   # "not trying at the moment": not a denial
    if _YES.fullmatch(reply):
        return Presence.REPORTED
    if _NO.fullmatch(reply):
        return Presence.DENIED
    if _LEAD_YES.match(first):
        return Presence.REPORTED
    # A denial needs an unambiguous no that answers the question: "No",
    # "Not really", "I don't", at the head of her reply's first clause
    # ("Not really, it's mostly just around my period" says no to THIS
    # question). A negative word anywhere else is never a no: "Sometimes,
    # but not every month" is not one, nor "I can't go to work".
    if LEAD_NO_ANSWER.match(first):
        return Presence.DENIED
    words = PERSISTENT.sub(" ", DAILY_LIFE.sub(" ", first))
    if _FREQUENT.search(words):
        return Presence.REPORTED
    if item in PAIN_QUESTIONS and _PAIN.search(words):
        return Presence.REPORTED
    if item is I.DYSMENORRHOEA and DAILY_LIFE.search(first):
        return Presence.REPORTED   # "I can't go to work": the question asks just that
    # Not a clear yes or no: nothing is recorded, and the question is asked
    # again in plainer words (answer.not_yes_no). Never a guessed denial.
    return None


def answer_presence(item: TrackedItem, source: str,
                    answering: TrackedItem | None) -> Presence | None:
    """How her message answers the question asked about `item`, or None if
    it is not an answer to it (see read_reply)."""
    if answering is None or item is not answering:
        return None
    return read_reply(item, source)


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


def verify_one(candidate: Any, source: str,
               answering: TrackedItem | None = None) -> Finding | Dropped:
    if not isinstance(candidate, dict):
        return Dropped(candidate, "candidate.not_an_object")
    item = _enum(TrackedItem, candidate.get("item"))
    if item is None:
        return Dropped(candidate, "item.unknown")
    presence = _enum(Presence, candidate.get("presence"))
    if presence not in (Presence.REPORTED, Presence.DENIED, Presence.UNKNOWN):
        return Dropped(candidate, "presence.invalid")
    quote = candidate.get("quote")
    if not isinstance(quote, str) or not quote.strip():
        return Dropped(candidate, "quote.empty")
    original = find_verbatim(quote, source)
    if original is None:
        reason = "quote.quarantined" if in_quarantine(quote, source) else "quote.not_verbatim"
        return Dropped(candidate, reason)
    if item is I.INFERTILITY and presence is Presence.DENIED and \
            NOT_TRYING.search(normalise(original).replace("’", "'")):
        return Dropped(candidate, "infertility.not_trying")
    answer = answer_presence(item, source, answering)
    whole = answer is not None and \
        bare_reply(original) == bare_reply(answer_quote(item, source))
    # While she answers a question, the only denial her reply can carry is
    # her clear no to THAT question (read_reply). Never a denial of another
    # item, never one guessed from a negative word: a false denial is worse
    # than an unanswered item.
    if answering is not None and presence is Presence.DENIED and \
            not (whole and answer is Presence.DENIED):
        return Dropped(candidate, "denial.not_her_answer")
    if presence is Presence.DENIED and not whole:
        # How long and how old are a time or an age; they are not denied.
        if item in OPEN_QUESTIONS and item is not I.ANALGESIA_RESPONSE:
            return Dropped(candidate, "denial.open_item")
        # Negation is scoped to its clause: the negative word must be in the
        # clause that names the item. "Not really, it's mostly just around my
        # period": the period clause carries no negation, so it denies nothing.
        if not any(on_item(item, normalise(c)) and _NEGATION.search(normalise(c).replace("’", "'"))
                   for c in clauses(original)):
            return Dropped(candidate, "denial.negation_elsewhere")
    # "Trying for about a year": how long she has been trying to conceive,
    # never how long she has had symptoms.
    if item is I.SYMPTOM_DURATION and not whole and \
            _TRYING_FOR.search(normalise(original)):
        return Dropped(candidate, "duration.not_symptoms")
    if answer is not None and item in YES_NO_QUESTIONS and not whole:
        return Dropped(candidate, "answer.partial")
    if whole:
        # Her message answers the question asked about this item. The quote
        # is all of her answer, and the presence must be what she said.
        if presence is not answer:
            return Dropped(candidate, "answer.presence")
        if _clinical_claim(item, original):
            return Dropped(candidate, "quote.clinical_claim")
        return Finding(item, presence, original, cycle_of(normalise(original)),
                       asked=True)
    # "She does not know" comes only from her whole answer to our question:
    # no other candidate, from the rules or a model, may claim it.
    if presence is Presence.UNKNOWN:
        return Dropped(candidate, "presence.unknown_unasked")
    # An open answer quoted only in part ("since I was 14" out of a longer
    # reply) is checked like any other candidate, below. Words of her answer
    # to a question about sex, bowels or bladder: their cycle words ("near my
    # period") time THAT symptom, as the question named it. They are not
    # period pain on their own.
    timed = (answering in _TIMED_BY_CYCLE and
             _squash(original)[0] in _squash(answer_quote(answering, source))[0])
    if not on_item(item, normalise(original), timed):
        return Dropped(candidate, "quote.off_item")
    if _clinical_claim(item, original):
        return Dropped(candidate, "quote.clinical_claim")
    # Never the candidate's value: derived from her words. verify() logs a
    # claimed value her words do not support as cyclicity.unsupported.
    # Words about the very item she was asked about are her answer to it, so
    # the brief says "when asked" and shows the question ("My aunt has it I
    # think", to the family question).
    return Finding(item, presence, original, cycle_of(normalise(original)),
                   asked=item is answering)


def verify(candidates: Iterable[Any], source: str,
           answering: TrackedItem | None = None) -> Verification:
    """Every candidate is checked; only fully verified Findings come out.
    `answering` is the item whose question her message answers, if any."""
    findings: list[Finding] = []
    dropped: list[Dropped] = []
    for c in candidates:
        result = verify_one(c, source, answering)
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
#   Voice.QUESTION   the planner's own question she answered (questions.py),
#                    shown beside her answer. Allowed only as one of those
#                    exact strings: anything else is brief.question_unknown.
#
#   system writes "Likely endometriosis"                -> brief.system_claim
#   2026-03-12, GP: “said it might be stage 4”          -> allowed

FORBIDDEN_EN = (
    r"diagnos\w*", "likely", "unlikely", r"probabl[ey]", r"suspect\w*", r"suggest\w*",
    r"indicat\w*", "consistent with", "compatible with", r"meets? (the )?criteria",
    r"threshold\w*", r"stag(e|es|ed|ing)", r"grade[ds]?", r"risk\w*", r"scor(e|es|ed|ing)",
    r"prognos\w*", "endometriosis", "endo", "adenomyosis", r"recommend\w*", r"prescri\w*",
    r"dos(e|es|age)", r"medicat\w*", "(you|she) should",
)
FORBIDDEN_AR = ("تشخيص", "مرجح", "محتمل", "مرحله", "خطر", r"بطانه\s+(ال)?رحم", "انتباذ",
                "جرعه", "انصح")
FORBIDDEN = re.compile(r"\b(" + "|".join(FORBIDDEN_EN) + r")\b|" + "|".join(FORBIDDEN_AR))


# The guideline the brief implements may be named, word for word, as a whole
# segment of its own. A fixed list, matched exactly: a reference cannot be
# embedded in a sentence ("she has NICE NG73 criteria for ...") and an
# extra word after it ("... endometriosis: likely") breaks the match.
GUIDELINE_REFERENCES = frozenset({
    "NICE NG73 criteria for suspected endometriosis",
    "NICE guideline NG73, Endometriosis: diagnosis and management, "
    "recommendations 1.3.1 and 1.3.2. Published September 2017, last updated "
    "November 2024.",
    # The same source line in Arabic, for the Arabic brief.
    "إرشادات NICE رقم NG73، الانتباذ البطاني الرحمي: التشخيص والتدبير، "
    "التوصيتان 1.3.1 و1.3.2. نُشرت في سبتمبر 2017، وآخر تحديث في نوفمبر 2024.",
})


@dataclass(frozen=True)
class BriefViolation:
    reason: str
    section: str
    text: str


def scan_stats(sections: Iterable[Section]) -> dict:
    """What check_brief scanned: for showing the verifier's work, not deciding."""
    segs = [s for section in sections for line in section.lines for s in line]
    system = [s for s in segs if s.voice is Voice.SYSTEM]
    return {"forbidden_terms": len(FORBIDDEN_EN) + len(FORBIDDEN_AR),
            "system_segments_scanned": sum(1 for s in system
                                           if s.text not in GUIDELINE_REFERENCES),
            "guideline_references_exempt": sum(1 for s in system
                                               if s.text in GUIDELINE_REFERENCES),
            "quoted_segments_not_scanned": sum(1 for s in segs
                                               if s.voice in (Voice.HER, Voice.CLINICIAN)),
            "planner_questions_exact": sum(1 for s in segs if s.voice is Voice.QUESTION),
            "forbidden_found": sum(1 for s in system
                                   if s.text not in GUIDELINE_REFERENCES
                                   and FORBIDDEN.search(normalise(s.text)))}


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
                elif seg.voice is Voice.QUESTION:
                    # The question she was answering, shown beside her answer.
                    # Only the planner's own fixed questions, word for word:
                    # anything else in this voice would be a claim in disguise.
                    if seg.text not in questions.ALL:
                        problems.append(BriefViolation(
                            "brief.question_unknown", section.name, seg.text))
                elif seg.voice is Voice.CLINICIAN:
                    if section.name != HISTORY:
                        problems.append(BriefViolation(
                            "brief.clinician_outside_history", section.name, seg.text))
                    elif not seg.clinician.strip():
                        problems.append(BriefViolation(
                            "brief.clinician_unattributed", section.name, seg.text))
    return tuple(problems)
