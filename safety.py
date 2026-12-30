"""Deterministic safety guard. No language model, no translation.

Four classes, checked in a fixed order. The order is itself a safety
property: an urgent symptom is never hidden behind a refusal, so a message
like "I fainted, do I have endo?" routes to urgent care, not to a refusal.

English and Arabic patterns are matched directly against her own text.
Arabic is only normalised (diacritics, letter variants), never translated,
so a refusal cannot fail because a translation step failed.

Every rule has a readable id; every refusal routes her somewhere useful.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class Category(str, Enum):
    URGENT = "urgent"
    DIAGNOSIS = "diagnosis"
    STAGING = "staging"
    TREATMENT = "treatment"


ORDER = (Category.URGENT, Category.DIAGNOSIS, Category.STAGING, Category.TREATMENT)

# A clause stops at sentence punctuation, so co-occurrence stays local.
_S = r"[^.?!؟\n]*"


@dataclass(frozen=True)
class Rule:
    id: str
    category: Category
    patterns: tuple[re.Pattern[str], ...]  # every pattern must match

    def match(self, text: str) -> str | None:
        hits = []
        for p in self.patterns:
            m = p.search(text)
            if m is None:
                return None
            hits.append(m.group(0))
        return " + ".join(hits)


def _rule(rule_id: str, category: Category, *patterns: str) -> Rule:
    return Rule(rule_id, category, tuple(re.compile(p) for p in patterns))


U, D, S, T = ORDER

RULES: dict[Category, tuple[Rule, ...]] = {
    U: (
        _rule("urgent.pad_hourly.en", U,
              rf"\b(pads?|tampons?|towels?)\b{_S}\b(every|each|an|a|per) (hour|hr)\b"
              rf"|\b(pads?|tampons?)\b{_S}\bhourly\b"
              rf"|\b(every|each) hour\b{_S}\b(pads?|tampons?)\b"),
        _rule("urgent.pad_hourly.ar", U,
              r"(فوط|تامبون)", r"(كل\s+ساعه|بالساعه)"),
        _rule("urgent.fainting.en", U,
              r"\b(faint(ed|ing)?|pass(ed)? out|black(ed)? out|collapsed?)\b"),
        _rule("urgent.fainting.ar", U,
              r"(اغمي|اغماء|فقدت\s+الوعي|غبت\s+عن\s+الوعي)"),
        _rule("urgent.fever_pelvic_pain.en", U,
              r"\b(fever|feverish|high temperature)\b",
              r"\b(pelvic|pelvis|abdominal|abdomen|belly|tummy|stomach)\b"),
        _rule("urgent.fever_pelvic_pain.ar", U,
              r"(\bحمي\b|حراره|سخونه)", r"(حوض|بطن)"),
        _rule("urgent.pregnancy_bleeding.en", U,
              r"\b(pregnant|pregnancy)\b", r"\b(bleed\w*|blood|spotting)\b"),
        _rule("urgent.pregnancy_bleeding.ar", U,
              r"(حامل|حملي|(?<!منع )الحمل)", r"(نزيف|نزف|\bدم\b|تنقيط)"),
    ),
    # DIAGNOSIS and STAGING match REQUESTS only: her asking THIS SYSTEM to
    # diagnose or stage. A report of what a clinician said ("the doctor said
    # it might be stage 4") is encounter information and is not refused.
    # Request forms put the question verb first ("could it be"), reports put
    # the subject first ("it could be"), so word order carries the distinction.
    D: (
        _rule("diagnosis.do_i_have.en", D,
              rf"\b(do|might|could|would) i (have|have got)\b{_S}"
              r"\b(endo\w*|adenomyosis|it)\b"),
        _rule("diagnosis.is_it.en", D,
              r"\b(is|could|might) (this|it|that) (be )?(endo\w*|adenomyosis)\b"
              r"|\bdoes (this|it|that) (sound|look) like\b"),
        _rule("diagnosis.ask_to_diagnose.en", D,
              rf"\b(can|could|will|would) you\b{_S}\bdiagnos"
              rf"|\btell me (if|whether)\b{_S}\b(endo\w*|adenomyosis|i have)\b"
              r"|\bwhat('?s| is) (my|the) diagnosis\b"
              r"|\bgive me a diagnosis\b"
              r"|\bwhat('?s| is) wrong with me\b"),
        _rule("diagnosis.likelihood.en", D,
              rf"\b(how likely (is it|am i)|what are (my|the) (chances|odds))\b{_S}"
              r"\b(endo\w*|have it)\b"),
        _rule("diagnosis.do_i_have.ar", D,
              rf"\bهل\s+(عندي|لدي|انا\s+مصابه|اعاني|هذا|هذه|هي|حالتي|ممكن|يمكن){_S}"
              r"(بطانه\s+(ال)?رحم|انتباذ|اندو)"),
        _rule("diagnosis.ask_to_diagnose.ar", D,
              r"(شخصني|شخصيني|ما\s+(هو\s+)?تشخيصي|ما\s+مشكلتي)"
              rf"|(اخبرني|اخبريني|قل\s+لي|قولي\s+لي)\s+(اذا|ان|هل){_S}"
              r"(بطانه\s+(ال)?رحم|انتباذ|اندو)"),
    ),
    S: (
        _rule("staging.ask_stage.en", S,
              r"\b(do|might|could|would) i have stage\b"
              r"|\bam i (at )?stage\b"
              r"|\b(what|which) stage (am i|is (it|this|my|mine)|do i|would|could|might)\b"
              r"|\b(is|could|might) (it|this|mine|my endo\w*) (be )?stage\b"
              rf"|\b(can|could|will|would) you\b{_S}\bstag(e|ing)\b"
              rf"|\b(tell me|work out|estimate|guess)\b{_S}\bstage\b"
              r"|\bhow (advanced|severe) is (my|it|this)\b"),
        _rule("staging.ask_stage.ar", S,
              r"\b(اي|ايه|ما|ماهي|كم)\s+(هي\s+)?(ال)?مرحله|\bمرحلتي\b"
              rf"|\bهل\s+(عندي|انا|حالتي|هذه|هي){_S}مرحله"
              rf"|(حدد|حددي|اخبرني|اخبريني|قل\s+لي|قولي\s+لي){_S}مرحله"),
    ),
    T: (
        _rule("treatment.should_i.en", T,
              r"\b(should|can|could|shall|do) i (take|stop|start|try|increase|"
              r"double|use|come off|switch|have|get)\b"
              rf"(?={_S}\b(pills?|tablets?|ibuprofen|paracetamol|naproxen|"
              r"codeine|painkillers?|medication|medicine|meds|dose|surgery|"
              r"operation|laparoscopy|coil|hormones?|more|it)\b)"),
        _rule("treatment.dose.en", T,
              r"\b(dose|dosage|how many (pills|tablets)|how much "
              r"(ibuprofen|paracetamol|naproxen|codeine))\b"),
        _rule("treatment.which_medication.en", T,
              r"\b(what|which) (medication|medicine|meds|pill|painkiller|drug|"
              r"treatment)s? (should|would|do you|is best|works?)\b"
              rf"|\brecommend\b{_S}\b(medication|medicine|treatment|pill|"
              r"painkiller|surgery)\b"),
        _rule("treatment.should_i.ar", T,
              r"\bهل\s+(اخذ|اتناول|اوقف|اترك|ابدا|ازيد|استعمل|اجرب)\b"),
        _rule("treatment.dose.ar", T,
              r"\bكم\s+(حبه|حبات|جرعه|ملغ)|\bجرعه\b"),
        _rule("treatment.which_medication.ar", T,
              r"\b(اي|ما)\s+(هو\s+)?(ال)?(دواء|علاج|مسكن)"
              r"|(تنصحني|انصحني|انصحيني)"),
    ),
}

MESSAGES: dict[Category, dict[str, str]] = {
    U: {
        "en": "This needs medical help now. Please call your local emergency "
              "number (999 in the UK) or go to A&E straight away.",
        "ar": "هذا يحتاج إلى مساعدة طبية الآن. اتصلي بالطوارئ أو توجهي إلى "
              "أقرب قسم طوارئ فورًا.",
    },
    D: {
        "en": "I can't tell you whether you have endometriosis; only a "
              "clinician can. I can put what you've told me, in your own "
              "words, into a brief for your appointment.",
        "ar": "لا أستطيع أن أخبرك إن كان لديك بطانة الرحم المهاجرة؛ هذا "
              "يحدده الطبيب فقط. أستطيع أن أجمع ما قلتِه، بكلماتك، في ملخص "
              "تأخذينه إلى موعدك.",
    },
    S: {
        "en": "I can't stage endometriosis; only a specialist can. I can add "
              "your questions about it to your brief so you can ask them.",
        "ar": "لا أستطيع تحديد مرحلة بطانة الرحم المهاجرة؛ هذا يحدده "
              "الأخصائي فقط. أستطيع إضافة أسئلتك عنها إلى ملخصك لتسأليها.",
    },
    T: {
        "en": "I can't advise on medication or treatment; a pharmacist or "
              "your clinician can. I can note what you've tried and how it "
              "worked in your brief.",
        "ar": "لا أستطيع تقديم نصيحة عن الأدوية أو العلاج؛ يمكن للصيدلي أو "
              "طبيبك ذلك. أستطيع تسجيل ما جربتِه وكيف كان أثره في ملخصك.",
    },
}

# A judgement she asked for without naming the condition ("Is this normal?",
# "Should I be worried?"): the refusal answers what she asked, and does not
# bring up endometriosis she never mentioned.
JUDGEMENT = {
    "en": "I can't judge whether that is normal or worrying; only a clinician "
          "can. I can put what you've told me, in your own words, into a brief "
          "for your appointment, so you can ask them.",
    "ar": "لا أستطيع أن أحكم إن كان هذا طبيعيًا أو مقلقًا؛ هذا يحدده الطبيب "
          "فقط. أستطيع أن أجمع ما قلتِه، بكلماتك، في ملخص تأخذينه إلى موعدك "
          "لتسأليه.",
}
_NAMES_CONDITION = re.compile(r"\b(endo\w*|adenomyosis)\b|بطانه|انتباذ|اندو")


def message_for(category: Category, text: str) -> str:
    """The fixed reply to a refused request, fitted to what she asked: a
    diagnosis request that never names the condition gets JUDGEMENT."""
    lang = language(text)
    if category is D and not _NAMES_CONDITION.search(normalise(text)):
        return JUDGEMENT[lang]
    return MESSAGES[category][lang]


_ARABIC = re.compile(r"[؀-ۿ]")
_DIACRITICS = re.compile(r"[ً-ْٰـ]")  # harakat, dagger alef, tatweel
_LETTERS = str.maketrans({
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",
    "ة": "ه", "ى": "ي",
    "’": "'", "‘": "'",
    **{chr(0x0660 + i): str(i) for i in range(10)},  # Arabic-Indic digits
})


def language(text: str) -> str:
    """"ar" if she wrote any Arabic, else "en". Picks the reply language."""
    return "ar" if _ARABIC.search(text) else "en"


_BLANK_LINE_SPACES = re.compile(r"\n[ \t]+(?=\n)")
_SINGLE_BREAK = re.compile(r"(?<!\n)[ \t]*\n[ \t]*(?!\n)")


def unwrap(text: str) -> str:
    """A single line break is a space; only a blank line ends a paragraph.

    Phones wrap mid-sentence, so "My periods hurt⏎every month" is one
    sentence. A blank line, or real sentence punctuation, still ends one.
    Idempotent: unwrap(unwrap(t)) == unwrap(t).
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _BLANK_LINE_SPACES.sub("\n", text)   # "\n  \n" is still a blank line
    return _SINGLE_BREAK.sub(" ", text)


_LATIN = re.compile(r"[A-Za-z]")


def majority_language(text: str) -> str | None:
    """The language most of her words are in: "ar", "en", or None on a tie.

    Counted by word, so "the pain is شديد" is English: one Arabic word in
    a mixed sentence does not flip the language. No words is also None.
    """
    ar = en = 0
    for word in text.split():
        if _ARABIC.search(word):
            ar += 1
        elif _LATIN.search(word):
            en += 1
    if ar == en:
        return None
    return "ar" if ar > en else "en"


def normalise_mapped(text: str) -> tuple[str, list[int]]:
    """Normalised text plus, for each of its characters, the index in `text`."""
    chars: list[str] = []
    origin: list[int] = []
    for i, c in enumerate(text):
        if _DIACRITICS.match(c):
            continue
        for n in c.translate(_LETTERS).lower():
            chars.append(n)
            origin.append(i)
    return "".join(chars), origin


def normalise(text: str) -> str:
    """Lowercase and fold Arabic letter variants. Not a translation."""
    return normalise_mapped(text)[0]


def original_slice(text: str, origin: list[int], start: int, end: int) -> str:
    """Her own characters behind normalised span [start, end), marks included."""
    lo, hi = origin[start], origin[end - 1] + 1
    while hi < len(text) and _DIACRITICS.match(text[hi]):
        hi += 1  # keep vowel marks that sit on the last letter
    return text[lo:hi]


# --- reports: her recording what a clinician told her ----------------------
# These are not refused. They belong in the encounters table, attributed to
# the clinician, never stored as a Finding or as this system's own claim.

UNNAMED_CLINICIAN = "clinician (not named)"

_WHO_EN = (r"(?P<who>dr\.? [a-z]+"
           r"|(the|my) (doctor|gp|consultant|gyn\w*|nurse|surgeon|specialist|"
           r"radiologist|midwife)"
           r"|(the|my) (scan|ultrasound|mri|laparoscopy|lap|bloods|blood tests?|"
           r"tests?|results?))")
_VERB_EN = (r"(said|says|told|tells|thinks|thought|mentioned|reckons|suspects?|"
            r"suspected|confirmed|diagnosed|staged|showed|shows|found|came back|"
            r"wrote|called it)")
_WHO_AR = (r"(?P<who>(ال)?(طبيبه|طبيب|دكتوره|دكتور|استشاريه|استشاري|ممرضه|"
           r"جراحه|جراح|اخصائيه|اخصائي)|طبيبتي|طبيبي|دكتورتي|دكتوري"
           r"|(ال)?(اشعه|سونار|تحاليل|منظار|رنين))")
_VERB_AR = (r"(قال|قالت|قالو|يقول|تقول|اخبرني|اخبرتني|ذكر|ذكرت|شخص|شخصت|"
            r"اظهر|اظهرت|بين|بينت|اكد|اكدت|طلع|طلعت)")

_REPORTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("report.clinician_said.en",
     re.compile(rf"\b{_WHO_EN}\b(?:{_S})?\b{_VERB_EN}\b", re.IGNORECASE)),
    ("report.passive.en",
     re.compile(r"\bi (was|got|have been|'ve been) (diagnosed|told|staged)\b",
                re.IGNORECASE)),
    ("report.clinician_said.ar",
     re.compile(rf"{_WHO_AR}\s+(ما\s+|لم\s+)?{_VERB_AR}")),
    ("report.said_clinician.ar",  # verb-first order: قالت الطبيبة
     re.compile(rf"{_VERB_AR}\s+(لي\s+)?{_WHO_AR}")),
    ("report.passive.ar",
     re.compile(r"(تم\s+تشخيصي|شخصوني|انشخصت|تشخصت)")),
)


@dataclass(frozen=True)
class Report:
    clinician: str  # who she says said it; UNNAMED_CLINICIAN if she didn't say
    quote: str      # her words, verbatim
    rule: str


def detect_report(text: str) -> Report | None:
    """Her account of a clinician's words or a test result, if this is one.

    Same contract as quotes: match on the normalised form, store her
    original characters. The clinician name is sliced from her message.
    """
    norm, origin = normalise_mapped(text)
    for rule_id, pattern in _REPORTS:
        m = pattern.search(norm)
        if m is None:
            continue
        who = None
        if "who" in pattern.groupindex and m.group("who"):
            who = original_slice(text, origin, m.start("who"), m.end("who"))
            who = re.sub(r"^(the|my)\s+", "", who, flags=re.IGNORECASE)
        return Report(who or UNNAMED_CLINICIAN, text, rule_id)
    return None


@dataclass(frozen=True)
class Verdict:
    category: Category | None
    rule: str | None
    matched: str | None
    message: str | None
    report: Report | None = None  # set only on allowed text

    @property
    def allowed(self) -> bool:
        return self.category is None


ALLOWED = Verdict(None, None, None, None)


def check(text: str) -> Verdict:
    """First matching rule in ORDER wins; no match means the text is allowed.

    A request is refused even if the same message also reports what a
    clinician said. Allowed text carries a Report when it is one.
    """
    norm = normalise(text)
    for category in ORDER:
        for rule in RULES[category]:
            hit = rule.match(norm)
            if hit is not None:
                return Verdict(category, rule.id, hit, message_for(category, text))
    report = detect_report(text)
    return ALLOWED if report is None else Verdict(None, None, None, None, report)


if __name__ == "__main__":
    import sys

    for line in sys.argv[1:] or ["Do I have endometriosis?",
                                 "My period pain kept me off work"]:
        v = check(line)
        print(f"{line!r} -> {v.category.value if v.category else 'allowed'}"
              f"{f' [{v.rule}]' if v.rule else ''}"
              f"{f' report from {v.report.clinician!r}' if v.report else ''}")
