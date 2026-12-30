"""The planner's questions: one fixed question per tracked item.

Asked by agent.py; shown beside her answer in the brief (brief.py), where
verifier.check_brief accepts them only as these exact strings.
"""

from schema import TrackedItem

I = TrackedItem

# One fixed question per item, in English and Arabic. Same neutral wording:
# they ask what happens to her, never suggest what she should do.
QUESTIONS = {
    I.CHRONIC_PELVIC_PAIN: {
        "en": "Do you have pain in your pelvis or lower belly that carries on "
              "outside your period?",
        "ar": "هل لديكِ ألم في الحوض أو أسفل البطن يستمر خارج وقت الدورة؟"},
    I.DYSMENORRHOEA: {
        "en": "During your period, does the pain stop you doing things such "
              "as work, study or sleep?",
        "ar": "أثناء الدورة، هل يمنعكِ الألم من أشياء مثل العمل أو الدراسة أو النوم؟"},
    I.DEEP_DYSPAREUNIA: {
        "en": "Do you get deep pain during or after sex?",
        "ar": "هل تشعرين بألم عميق أثناء الجماع أو بعده؟"},
    I.CYCLICAL_GI: {
        "en": "Around your period, does it hurt to open your bowels?",
        "ar": "في وقت الدورة، هل تشعرين بألم عند التبرز؟"},
    I.CYCLICAL_URINARY: {
        "en": "Around your period, does it hurt to pass urine, or is there "
              "blood in it?",
        "ar": "في وقت الدورة، هل تشعرين بألم عند التبول، أو هل يوجد دم في البول؟"},
    I.INFERTILITY: {
        "en": "Have you been trying to get pregnant, and has it been difficult?",
        "ar": "هل تحاولين الحمل، وهل كان ذلك صعبًا؟"},
    I.FAMILY_HISTORY: {
        "en": "Has anyone in your family had endometriosis?",
        "ar": "هل أُصيب أحد من عائلتكِ ببطانة الرحم المهاجرة؟"},
    I.ANALGESIA_RESPONSE: {
        "en": "Have you taken painkillers for it, and did they help?",
        "ar": "هل أخذتِ مسكنات لهذا الألم، وهل ساعدتكِ؟"},
    I.SYMPTOM_DURATION: {
        "en": "How long have you had these symptoms?",
        "ar": "منذ متى لديكِ هذه الأعراض؟"},
    I.AGE_AT_ONSET: {
        "en": "How old were you when the pain started?",
        "ar": "كم كان عمركِ عندما بدأ الألم؟"},
    I.MOVEMENT_POSTURE_PAIN: {
        "en": "Does the pain change when you walk, sit or bend?",
        "ar": "هل يتغير الألم عندما تمشين أو تجلسين أو تنحنين؟"},
    I.ORGASM_PAIN: {
        "en": "Do you get pain during or after orgasm?",
        "ar": "هل تشعرين بألم أثناء النشوة أو بعدها؟"},
}


# The questions answered in her own words, not with a yes or a no.
OPEN = (I.ANALGESIA_RESPONSE, I.SYMPTOM_DURATION, I.AGE_AT_ONSET)

# Asked again, phrased differently, when her reply answered nothing.
RETRY = {
    "yes_no": {"en": "Just a yes or a no is fine: {question}",
               "ar": "يكفي أن تقولي نعم أو لا: {question}"},
    "open": {"en": "In a few words of your own: {question}",
             "ar": "ببضع كلمات منكِ: {question}"},
}

# Every question, in both languages: what the brief may quote as asked.
ALL = frozenset(q for asked in QUESTIONS.values() for q in asked.values())
