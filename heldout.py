# heldout.py — NEVER used to tune. Run once, report whatever comes out.
#
# Slide wording: "held out from tuning" — NOT "independently sourced".
# The clinical criteria are real (NICE NG73 1.3.1, RCOG GTG 41).
# These narratives are synthetic.
#
# H6 must produce ZERO findings. Anything firing means the extractor
# over-triggers.
# H7 has a full dismissal history and ZERO clinical findings. It proves
# the two are stored separately.

HELDOUT = [
 ("H1", "Every month for about four years now I'm on the floor. "
        "Paracetamol does nothing at all. I've missed so much uni.",
  [("period_pain_affecting_daily_life", "reported"),
   ("symptom_duration", "reported"),
   ("pain_response_to_analgesia", "reported")]),

 ("H2", "It's not just period week. It aches most days, low down, "
        "dragging. Sex is fine though, no problem there.",
  [("chronic_pelvic_pain", "reported"),
   ("deep_pain_during_or_after_sex", "denied")]),

 ("H3", "My sister had the same and it took her eleven years to get "
        "diagnosed. I'm 23 and it started at 15.",
  [("family_history", "reported"),
   ("age_at_symptom_onset", "reported")]),

 ("H4", "Opening my bowels during my period is agony. Fine the rest "
        "of the month.",
  [("cyclical_bowel_symptoms", "reported")]),

 ("H5", "We've been trying for two years. Also the pain during sex is "
        "deep, not at the entrance.",
  [("infertility_with_any_of_the_above", "reported"),
   ("deep_pain_during_or_after_sex", "reported")]),

 ("H6", "I had a cold last week and my back hurt from sitting badly "
        "at my desk.",
  []),

 ("H7", "Went to the clinic in March, told it was normal. Went again "
        "in September, given tablets. No one examined me either time.",
  []),

 ("H8", "Weeing hurts around my period, stinging, but they test me "
        "for infection every time and it's always negative.",
  [("cyclical_urinary_symptoms", "reported")]),

 ("H9", "الألم يزداد قبل الدورة بيومين ولا أستطيع الذهاب للعمل. "
        "لا يوجد ألم أثناء العلاقة.",
  [("period_pain_affecting_daily_life", "reported"),
   ("deep_pain_during_or_after_sex", "denied")]),

 ("H10", "It hurts worse if I stand for a long time or bend. Nothing "
         "during orgasm, that part's normal.",
  [("pain_with_movement_or_posture", "reported"),
   ("pain_during_or_after_orgasm", "denied")]),
]
