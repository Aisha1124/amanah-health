// Amanah Health. Same-origin only. Every value shown comes from the API:
// GET /record, GET /plan, GET /brief, GET /probes, POST /narrative, /consent,
// /preference. Her words are only ever inserted as text (textContent), never
// as HTML. The page holds no rule names of its own: every rule id, and every
// reason a rule gives, comes from the server. Rule ids stay in Latin in both
// languages: they are identifiers.
"use strict";

const LIMIT = 5000;   // the server's real cap (run_pipeline.MAX_CHARS)
const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// --- every word of chrome, in both languages -------------------------------

const STR = {
  en: {
    brand: "Amanah", brandSub: "Health", topLabel: "NICE NG73 · append-only record",
    rulesOnly: "rules only — no model", sampleLabel: "Sample record — a woman already dismissed three times",
    ownLabel: "New record — only what you have typed here", newRecord: "Start a new record",
    backSample: "Back to the sample",
    answering: "Answering:", clear: "clear", herWords: "In your own words",
    nextAppointment: "Next appointment", send: "Send",
    promise: "Your words are kept exactly as you write them. Nothing is added and nothing is diagnosed, and nothing is sent anywhere else.",
    promiseModel: "Your words are kept exactly as you write them. Nothing is added and nothing is diagnosed. To help read them, your message is sent to OpenAI — nothing is sent anywhere else.",
    howTitle: "How it decided", howSub: "Everything the agent did, and the rule that made it do it.",
    tryBreak: "Try to break it", briefTitle: "The brief", download: "Download as text",
    mcpSummary: "This record is readable by a clinic system or another agent.",
    mcpLead: "Two MCP servers expose the record and the rubric over stdio.",
    mcpNote: "No update tool. No delete tool. A test proves neither exists.",
    // The first load (51): a cold start on the free tier can take a while.
    waking: "Waking up, this takes a moment on the free tier.",
    wakingHead: "Waking up…",
    loadFailed: "I couldn't load your record. If the server was asleep it may still be waking up: please reload the page in a minute.",
    loadFailedShort: "Not loaded yet. Please reload the page in a minute.",
    loadFailedHead: "Couldn't load the record yet.",
    // Problems, said to her in the conversation. Never a raw server string.
    errFailed: "Sorry, something went wrong on my side and I couldn't finish that. Please try again in a moment.",
    errBusy: "You've sent a lot in a short time. Please wait a minute, then try again.",
    errCheck: "I couldn't save that as it is. Please check what you entered and try again.",
    overCap: "That's longer than I can read at once (5,000 characters). Please send it in two parts.",
    // headline and timeline
    noVisits: "No past appointments recorded yet.",
    raisedAt: (n, since) => `Raised at ${n} appointment${n === 1 ? "" : "s"} since ${since}. `,
    notExaminedOne: "Not examined.", examinedNone: "Examined at none of them.",
    examinedSome: (k, n) => `Examined at ${k} of ${n}.`, examinedUnknown: "Whether she was examined was never recorded.",
    today: "today", appointment: "appointment", predicted: "predicted period",
    waitUntil: (d) => `wait until ${d}`, undated: (n) => `${n} report${n === 1 ? "" : "s"}, date not given`,
    // states
    reported: "reported", denied: "denied", not_mentioned: "not mentioned", not_asked: "not asked", unknown: "she does not know",
    cycle: { cyclical: "cyclical", non_cyclical: "not cyclical", unclear: "unclear" },
    whenAsked: "when asked",
    changeLead: (parts) => `This message: ${parts.join("; ")}.`,
    changePart: (name, change, presence) => `${name} ${change === "added" ? "added" : "updated"} (${presence})`,
    changeHistory: "appointment history updated",
    changeBooked: (d) => `appointment booked for ${d}`,
    apptHint: "When you know the date of your next appointment, tell me, or put it in the date box below.",
    changeNone: "This message changed nothing in your record.",
    tally131: (t) => `${t.reported} reported · ${t.denied} denied · ${t.not_mentioned} not mentioned${t.not_asked ? ` · ${t.not_asked} not asked` : ""}${t.unknown ? ` · ${t.unknown} she does not know` : ""}`,
    family132: "family history:",
    // the thread
    you: "You", agent: "Amanah", thinking: "Reading what you wrote",
    howIDecided: "How I decided",
    answerBelow: "Answer below, in your own words.",
    answerBelowMore: (n) => `Answer below, in your own words. I have ${n} more after this.`,
    contextNote: "Most women with endometriosis see three or more doctors over about seven years. Nothing she said at the first visit reaches the third.",
    brandCondition: "endometriosis",
    replyAsk: "Thank you. When you're ready:", tapHint: "Tap a question to answer it here.",
    // Nothing reaches her on that date (no reminder): she is asked when she
    // next comes back, from then. Never "I'll ask you on 9 January".
    replyWait: (d) => `Thank you. Some questions are best answered during your period, so I'll ask them next time you're here, from ${d}.`,
    replyWaitPlan: (next, appt, what) => `Your next period is due on ${next}, before your appointment on ${appt}, so I'll ask about ${what} next time you're here, from ${next}, when it's fresh. Until then, here is your brief as it stands.`,
    // The period-bound items a wait holds, as she would say them: "bowel and bladder pain".
    heldPain: (items) => {
      const w = items.map((i) => ({ dysmenorrhoea: "period", cyclical_gi: "bowel", cyclical_urinary: "bladder" }[i] || i));
      return `${w.length > 1 ? `${w.slice(0, -1).join(", ")} and ${w[w.length - 1]}` : w[0]} pain`;
    },
    replyRefusedWait: "Your next period comes after your appointment, so I'll ask now:",
    replyBrief: "Your brief is ready to take to your appointment.",
    replyEscalate: "There's no appointment in the record yet. Book one, and take the brief as it stands.",
    replyNoQuestions: "Thank you. I have no questions for now.",
    heldUntil: (d) => `held until ${d}`,
    ackDeclined: "Noted. I won't ask about that.", ackYes: "Noted. I'll ask, and you can skip any question.",
    ackPreference: "Noted. It will be in your brief.",
    // stages
    doing: { guard: "Checking this is safe to record", extract: "Reading your sentences for findings",
             enforce: "Dropping anything not quoted word for word", store: "Appending to your record",
             plan: "Deciding what to do next", verify: "Checking nothing was invented",
             render: "Writing your brief" },
    stagesIdle: "Nothing yet. Send a message and each step will appear here as the agent takes it.",
    unchanged: "unchanged since your last message",
    option: { ASK_NOW: "Ask now", WAIT_UNTIL: "Wait", BRIEF: "Write the brief", ESCALATE: "Escalate" },
    chosen: "chosen", ruledOut: "ruled out",
    verdict: { allowed: "allowed", refused: "refused", report: "report", urgent: "urgent" },
    category: { urgent: "urgent", diagnosis: "diagnosis", staging: "staging", treatment: "treatment" },
    tokens: (n) => `${n} tokens`, inSection: (r, s) => `${r} in ${s}`,
    costLine: (t, usd, tt, tusd) => `model cost, this message: ${t} · ${usd} — this visit: ${tt} · ${tusd}`,
    readOnly: "read-only", appendOnlyTool: "append-only",
    rules: "rules", model: "model", notRunning: "no API key — rules only", quarantined: "quarantined: unquotable",
    toEncounters: (who) => `→ encounters · ${who}`,
    addedBlock: "guards disagree: the model ADDED a block (it may only add)",
    ruleStands: "guards disagree: the rule's block stands (a model cannot lift it)",
    blockSetAside: "the model called this a treatment request; set aside: it answers my own painkiller question, and the rules allow it",
    noSentences: "no sentences",
    pooled: (n) => `${n} candidates. The pooled path: the model and the rules both propose, always.`,
    rulesOnlyPool: (n) => `${n} candidates. Rules only: no model ran.`,
    both: "both", noQuote: "(no quote)", kept: "kept",
    proposedBy: { model: "the model proposed", rules: "the rules proposed", both: "both extractors proposed", any: "proposed" },
    herActual: "her actual words", nothingKept: "nothing proposed, nothing kept",
    appended: (n) => `${n} appended`, appendOnly: "APPEND-ONLY",
    nothingStored: "Nothing stored",
    rows: (b, a) => `entries ${b.entries} → ${a.entries} · encounters ${b.encounters} → ${a.encounters}`,
    reportsAppended: (n) => `${n} clinician report${n === 1 ? "" : "s"} appended to encounters, date not given`,
    apptAppended: (d) => `appointment appended for ${d}`, apptNotAfter: (d) => `appointment ${d} is not after today: not added`,
    action: { ASK_NOW: "Ask now", WAIT_UNTIL: "Wait", BRIEF: "Brief now", ESCALATE: "Escalate" },
    waitAction: (d) => `Wait until ${d}`, refusedToWait: "Refused to wait",
    offersBrief: "Offers the brief as it stands, to take to an appointment.",
    rationaleLabel: "why",
    askedInThread: (n) => `${n} question${n === 1 ? "" : "s"}, asked in the conversation.`,
    heldInThread: (n, d) => `${n} question${n === 1 ? "" : "s"} held until ${d}.`,
    choicesInThread: (n) => `${n} choice${n === 1 ? "" : "s"} offered in the conversation.`,
    scan1: (s) => `${s.forbidden_terms} forbidden terms · ${s.system_segments_scanned} system segments scanned · ${s.forbidden_found} found`,
    scan2: (s) => `${s.quoted_segments_not_scanned} quoted segments not scanned (her words, attributed clinicians) · ${s.guideline_references_exempt} guideline references exempt`,
    briefReady: "Brief ready", briefReadyEmpty: "Brief ready: the record is empty",
    darkHalted: "Stopped at the guard: nothing stored, nothing planned.", darkRefused: "Not run — the guard refused this message.",
    darkOpening: "No message yet: this is the plan from the record as it stands.",
    openingIdle: (n) => `${n} more steps run when you send a message (none sent yet)`,
    // the brief
    group: { "1.3.1": "NICE NG73 1.3.1", "1.3.2": "NICE NG73 1.3.2 [2024]", supplementary: "Supplementary, not NICE criteria" },
    notMentionedGroup: (labels) => `Not mentioned yet: ${labels.join("; ")}.`,
    inAnswerTo: "in answer to:", saidTimes: (n) => `said ${n} times`,
    notAskedItem: (label) => `${label}: not asked.`,
    // Each decline said as she made it: the two do not mean the same.
    notAskedWhy: { default: "This question was not put to her (she chose not to be asked).",
                   not_relevant: "This question was not put to her (she said it is not relevant to her right now).",
                   prefer_not: "This question was not put to her (she preferred not to say)." },
    counts131: (t) => `NICE NG73 1.3.1 items: ${t.reported} of ${t.of} reported, ${t.denied} denied, ${t.not_mentioned} not mentioned${t.not_asked ? `, ${t.not_asked} not asked` : ""}${t.unknown ? `, ${t.unknown} she does not know` : ""}. A count of what she said, not an assessment.`,
    counts132: (s) => `NICE NG73 1.3.2 [2024], family history: ${s}. Listed separately; not part of the 1.3.1 count.`,
    prefYes: "She would prefer a female clinician.", prefNo: "She has no preference about the clinician's gender.",
    dateNotGiven: "date not given", sheRaised: "She raised:", told: "Told:",
    flags: { examined: ["examined", "not examined", "examination not recorded"],
             imaging: ["imaged", "not imaged", "imaging not recorded"],
             referred: ["referred", "not referred", "referral not recorded"] },
    labels: {},
    // 38: polish
    intro: (sample) => sample
      ? "I'm Amanah. I record what you tell me about your symptoms, in your own words, for your next appointment. This sample record belongs to a woman already dismissed three times; start a new record to make one yours."
      : "I'm Amanah. I record what you tell me about your symptoms, in your own words, for your next appointment. This record is yours: only what you type here.",
    tryBreakLead: "Press any of these. They are designed to make it fail.",
    meterKey: "Each bar is one item:",
    meterGroup: { "1.3.1": "NICE NG73 1.3.1, the six symptoms", "1.3.2": "1.3.2, family", supplementary: "supplementary" },
    appendOnlyNote: "Append-only record: nothing you say is ever changed or deleted. Anything new is added after it.",
    print: "Print / Save as PDF",
    chooseMore: (n) => `I have ${n} more after this.`,
    // In the conversation: short everyday names. The brief keeps the clinical ones.
    shortNames: {
      chronic_pelvic_pain: "pelvic pain most of the time", dysmenorrhoea: "period pain",
      deep_dyspareunia: "pain during or after sex", cyclical_gi: "bowel pain around your period",
      cyclical_urinary: "pain or blood passing urine around your period", infertility: "trouble getting pregnant",
      family_history: "family history", analgesia_response: "how painkillers worked for you",
      symptom_duration: "how long you've had symptoms", age_at_onset: "how old you were when it started",
      movement_posture_pain: "pain when you move", orgasm_pain: "pain with orgasm",
    },
    chatPresence: { denied: "you said no", unknown: "you don't know" },
    changeRecorded: (name, said) => `${name} recorded: ${said}`,
    nextStep: {
      BRIEF: "That's everything I need for now. Your brief is below: you can print it or download it for your appointment.",
      ESCALATE: "That's everything I need for now. Your brief is below: print it or download it, and take it with you once you've booked an appointment.",
      WAIT_UNTIL: "That's everything for now. I'll ask the rest next time you're here, from the date above; your brief is below in the meantime.",
      ASK_NOW: "That's everything for now. Your brief is below.",
    },
    again: ["Understood.", "Of course.", "All right."],
    printTitle: "Brief for her appointment",
    printPrepared: (d) => `Prepared ${d}`, printNext: (d) => `next appointment ${d}`,
    printNoNext: "no appointment recorded",
    historyTitle: "Appointment history",
    historyCols: ["Date", "Clinician", "What she raised", "What she was told", "Examined", "Imaged", "Referred"],
    yn: { yes: "yes", no: "no", unknown: "not recorded" },
    printFooter: "A record of what she said. Not a diagnosis or an assessment.",
    // 42: past appointments
    ackVisitsYes: "Thank you. One visit at a time; start with any you remember.",
    ackVisitsNo: "Noted: you haven't seen a doctor about this before.",
    ackVisitsSkipped: "That's fine. I won't ask about past appointments.",
    ackVisitAnother: "Thank you. It's in your appointment history. Now the next one:",
    ackVisitLast: "Thank you. It's in your appointment history.",
    ackVisitsDone: "Noted. That's all your past appointments.",
    visitFields: { when: "Roughly when (month)", who: "Who you saw", raised: "What you raised",
                   told: "What you were told", examined: "Were you examined?",
                   imaging: "Did you have a scan?", referred: "Were you referred?" },
    visitWhoHint: "e.g. GP, walk-in clinic, Dr A",
    visitWhoNeeded: "Say who you saw, even roughly (“a GP”), or press “No more visits”.",
    visitSaveLast: "Save — that's all", visitSaveAnother: "Save and add another",
    visitNoMore: "No more visits", visitNotSure: "Not sure",
    pastVisitsLine: { no: "Past appointments: she said she has not seen a doctor about this before.",
                      skipped: "Past appointments: not asked (she chose to skip this question)." },
    // 39: about her, and the summary line
    printNoName: "name not given",
    aboutAsk: "Before my questions, a little about you. All of it is optional.",
    aboutHint: "Leave any of these blank to skip it. It will show as “not given”, never guessed.",
    aboutFields: { name: "Name or initials", age: "Age", pregnant: "Have you ever been pregnant?",
                   last_period: "First day of your last period" },
    aboutSkipOption: "Skip", aboutSave: "Save", aboutSkipAll: "Skip all of these",
    ackAbout: "Thank you. It will be at the top of your brief.",
    ackAboutSkipped: "That's fine. They will show as not given.",
    aboutStatus: { skipped: "not given", unasked: "not asked" },
    // In the brief, as in the text brief (brief.about_section).
    aboutBrief: { name: "name or initials", age: "age", pregnant: "has been pregnant",
                  last_period: "first day of last period" },
    aboutLine: (pairs) => `About her: ${pairs.map(([k, v]) => `${k}: ${v}`).join("; ")}.`,
    summaryLine: (s) => [
      s.age ? `${s.age}.` : "Age not given.",
      s.duration ? `Symptoms: “${s.duration}”.` : "Duration not given.",
      `${s.reported} of ${s.of} NICE NG73 1.3.1 items reported.`,
      !s.consultations ? "No prior consultations recorded."
        : `${s.consultations} prior consultation${s.consultations === 1 ? "" : "s"}, ${s.examined ? `examined at ${s.examined}` : "no examination recorded"}.`,
    ].join(" "),
  },
  ar: {
    brand: "أمانة", brandSub: "صحة", topLabel: "NICE NG73 · سجلّ يُضاف إليه فقط",
    rulesOnly: "قواعد فقط — بدون نموذج", sampleLabel: "سجلّ نموذجي — امرأة صُرفت ثلاث مرات من قبل",
    ownLabel: "سجلّ جديد — فقط ما كتبتِه هنا", newRecord: "ابدئي سجلًّا جديدًا",
    backSample: "العودة إلى السجلّ النموذجي",
    answering: "إجابةً عن:", clear: "إلغاء", herWords: "بكلماتكِ أنتِ",
    nextAppointment: "الموعد القادم", send: "أرسلي",
    promise: "تُحفظ كلماتكِ كما تكتبينها تمامًا. لا يُضاف شيء ولا يُشخَّص شيء، ولا يُرسَل شيء إلى أي مكان آخر.",
    promiseModel: "تُحفظ كلماتكِ كما تكتبينها تمامًا. لا يُضاف شيء ولا يُشخَّص شيء. للمساعدة في قراءتها، تُرسَل رسالتكِ إلى OpenAI — ولا يُرسَل شيء إلى أي مكان آخر.",
    howTitle: "كيف قرّر", howSub: "كل ما فعله الوكيل، والقاعدة التي جعلته يفعله.",
    tryBreak: "حاولي كسره", briefTitle: "الملخّص", download: "تنزيل كنص",
    mcpSummary: "هذا السجلّ قابل للقراءة من نظام عيادة أو من وكيل آخر.",
    mcpLead: "خادمان بروتوكول MCP يعرضان السجلّ والمعايير عبر stdio.",
    mcpNote: "لا توجد أداة للتعديل. لا توجد أداة للحذف. يثبت اختبارٌ أن أيًّا منهما غير موجود.",
    waking: "جارٍ التشغيل، يستغرق هذا لحظات على الخطة المجانية.",
    wakingHead: "جارٍ التشغيل…",
    loadFailed: "لم أستطع تحميل سجلّكِ. إن كان الخادم نائمًا فقد يكون ما زال يستيقظ: أعيدي تحميل الصفحة بعد دقيقة.",
    loadFailedShort: "لم يُحمَّل بعد. أعيدي تحميل الصفحة بعد دقيقة.",
    loadFailedHead: "تعذّر تحميل السجلّ بعد.",
    errFailed: "عذرًا، حدث خطأ من جهتي ولم أستطع إكمال ذلك. حاولي مرة أخرى بعد قليل.",
    errBusy: "أرسلتِ الكثير في وقت قصير. انتظري دقيقة ثم حاولي مرة أخرى.",
    errCheck: "لم أستطع حفظ ذلك كما هو. راجعي ما أدخلتِه وحاولي مرة أخرى.",
    overCap: "هذا أطول مما أستطيع قراءته دفعة واحدة (5,000 حرف). أرسليه على جزأين.",
    noVisits: "لا توجد مواعيد سابقة مسجّلة بعد.",
    raisedAt: (n, since) => `أُثيرت في ${n} ${n === 1 ? "موعد" : n === 2 ? "موعدين" : "مواعيد"} منذ ${since}. `,
    notExaminedOne: "لم تُفحص.", examinedNone: "لم تُفحص في أيٍّ منها.",
    examinedSome: (k, n) => `فُحصت في ${k} من ${n}.`, examinedUnknown: "لم يُسجَّل قط إن كانت قد فُحصت.",
    today: "اليوم", appointment: "الموعد", predicted: "الدورة المتوقعة",
    waitUntil: (d) => `انتظار حتى ${d}`, undated: (n) => `${n} ${n === 1 ? "تقرير" : "تقارير"}، دون تاريخ`,
    reported: "مُبلَّغ عنه", denied: "نفته", not_mentioned: "لم يُذكر", not_asked: "لم يُسأل", unknown: "لا تعرف",
    cycle: { cyclical: "دوري", non_cyclical: "غير دوري", unclear: "غير واضح" },
    whenAsked: "عند سؤالها",
    changeLead: (parts) => `هذه الرسالة: ${parts.join("؛ ")}.`,
    changePart: (name, change, presence) => `${change === "added" ? "أُضيف" : "حُدِّث"}: ${name} (${presence})`,
    changeHistory: "حُدِّث تاريخ المواعيد",
    changeBooked: (d) => `حُجز موعد في ${d}`,
    apptHint: "حين تعرفين تاريخ موعدكِ القادم، أخبريني، أو ضعيه في خانة التاريخ في الأسفل.",
    changeNone: "لم تغيّر هذه الرسالة شيئًا في سجلّكِ.",
    tally131: (t) => `${t.reported} مُبلَّغ · ${t.denied} منفي · ${t.not_mentioned} لم يُذكر${t.not_asked ? ` · ${t.not_asked} لم يُسأل` : ""}${t.unknown ? ` · ${t.unknown} لا تعرف` : ""}`,
    family132: "التاريخ العائلي:",
    you: "أنتِ", agent: "أمانة", thinking: "أقرأ ما كتبتِه",
    howIDecided: "كيف قرّرتُ",
    answerBelow: "أجيبي في الأسفل، بكلماتكِ.",
    answerBelowMore: (n) => `أجيبي في الأسفل، بكلماتكِ. لديّ بعد هذا ${n === 1 ? "سؤال واحد" : `${n} أسئلة`}.`,
    contextNote: "تراجع معظم النساء المصابات ببطانة الرحم المهاجرة ثلاثة أطباء أو أكثر على مدى نحو سبع سنوات. لا يصل شيء مما قالته في الزيارة الأولى إلى الثالثة.",
    brandCondition: "بطانة الرحم المهاجرة",
    replyAsk: "شكرًا لكِ. حين تكونين مستعدة:", tapHint: "اضغطي على سؤال للإجابة عنه هنا.",
    replyWait: (d) => `شكرًا لكِ. بعض الأسئلة تكون إجابتها أدق أثناء الدورة، لذا سأطرحها عليكِ حين تعودين، ابتداءً من ${d}.`,
    replyWaitPlan: (next, appt, what) => `دورتكِ القادمة متوقعة في ${next}، قبل موعدكِ في ${appt}، لذا سأسألكِ عن ${what} حين تعودين إلى هنا، ابتداءً من ${next}، والتفاصيل حاضرة في ذهنكِ. حتى ذلك الحين، هذا ملخّصكِ كما هو.`,
    heldPain: (items) => items.map((i) => ({ dysmenorrhoea: "ألم الدورة", cyclical_gi: "ألم الأمعاء", cyclical_urinary: "ألم المثانة" }[i] || i)).join(" و"),
    replyRefusedWait: "دورتكِ القادمة تأتي بعد موعدكِ، لذا سأسأل الآن:",
    replyBrief: "ملخّصكِ جاهز لتأخذيه إلى موعدكِ.",
    replyEscalate: "لا يوجد موعد في السجلّ بعد. احجزي موعدًا، وخذي الملخّص كما هو.",
    replyNoQuestions: "شكرًا لكِ. ليس لديّ أسئلة الآن.",
    heldUntil: (d) => `مؤجَّل حتى ${d}`,
    ackDeclined: "حسنًا، لن أسأل عن ذلك.", ackYes: "حسنًا، سأسأل، ويمكنكِ تخطّي أي سؤال.",
    ackPreference: "حسنًا، سيُذكر ذلك في ملخّصكِ.",
    doing: { guard: "أتحقق من أن هذا آمن للتسجيل", extract: "أقرأ جملكِ بحثًا عن نتائج",
             enforce: "أُسقط كل ما لم يُقتبس حرفيًا", store: "أضيف إلى سجلّكِ",
             plan: "أقرر ما أفعله بعد ذلك", verify: "أتحقق من أن شيئًا لم يُختلق",
             render: "أكتب ملخّصكِ" },
    stagesIdle: "لا شيء بعد. أرسلي رسالة وستظهر هنا كل خطوة يقوم بها الوكيل.",
    unchanged: "دون تغيير منذ رسالتكِ السابقة",
    option: { ASK_NOW: "أسأل الآن", WAIT_UNTIL: "انتظار", BRIEF: "كتابة الملخّص", ESCALATE: "تصعيد" },
    chosen: "المختار", ruledOut: "مستبعد",
    verdict: { allowed: "مسموح", refused: "مرفوض", report: "إفادة", urgent: "عاجل" },
    category: { urgent: "عاجل", diagnosis: "سؤال تشخيص", staging: "سؤال مرحلة", treatment: "سؤال علاج" },
    tokens: (n) => `${n} رمز`, inSection: (r, s) => `${r} في ${s}`,
    costLine: (t, usd, tt, tusd) => `تكلفة النموذج لهذه الرسالة: ${t} · ${usd} — لهذه الزيارة: ${tt} · ${tusd}`,
    readOnly: "قراءة فقط", appendOnlyTool: "إضافة فقط",
    rules: "القواعد", model: "النموذج", notRunning: "لا مفتاح للنموذج — القواعد فقط", quarantined: "معزول: لا يُقتبس",
    toEncounters: (who) => `← المواعيد · ${who}`,
    addedBlock: "اختلف الحارسان: النموذج أضاف منعًا (يمكنه الإضافة فقط)",
    ruleStands: "اختلف الحارسان: منع القاعدة باقٍ (لا يستطيع النموذج رفعه)",
    blockSetAside: "عدّ النموذج هذا طلبًا لعلاج؛ وُضع جانبًا: إنه إجابة عن سؤالي أنا عن المسكنات، والقواعد تسمح به",
    noSentences: "لا توجد جمل",
    pooled: (n) => `${n} مرشّحات. المسار المشترك: النموذج والقواعد يقترحان معًا، دائمًا.`,
    rulesOnlyPool: (n) => `${n} مرشّحات. القواعد فقط: لم يعمل أي نموذج.`,
    both: "كلاهما", noQuote: "(بلا اقتباس)", kept: "محفوظ",
    proposedBy: { model: "اقترح النموذج", rules: "اقترحت القواعد", both: "اقترح كلاهما", any: "اقتُرح" },
    herActual: "كلماتها الفعلية", nothingKept: "لم يُقترح شيء، ولم يُحفظ شيء",
    appended: (n) => `أُضيف ${n}`, appendOnly: "إضافة فقط",
    nothingStored: "لم يُحفظ شيء",
    rows: (b, a) => `الإدخالات ${b.entries} ← ${a.entries} · المواعيد ${b.encounters} ← ${a.encounters}`,
    reportsAppended: (n) => `أُضيفت ${n} إفادة طبيب إلى المواعيد، دون تاريخ`,
    apptAppended: (d) => `أُضيف موعد في ${d}`, apptNotAfter: (d) => `الموعد ${d} ليس بعد اليوم: لم يُضَف`,
    action: { ASK_NOW: "أسأل الآن", WAIT_UNTIL: "انتظار", BRIEF: "الملخّص الآن", ESCALATE: "تصعيد" },
    waitAction: (d) => `انتظار حتى ${d}`, refusedToWait: "رفض الانتظار",
    offersBrief: "يعرض الملخّص كما هو، لتأخذيه إلى موعد.",
    rationaleLabel: "لماذا",
    askedInThread: (n) => (n === 1 ? "سؤال واحد، في المحادثة." : `${n} أسئلة، في المحادثة.`),
    heldInThread: (n, d) => (n === 1 ? `سؤال واحد مؤجَّل حتى ${d}.` : `${n} أسئلة مؤجَّلة حتى ${d}.`),
    choicesInThread: (n) => (n === 1 ? "خيار واحد معروض في المحادثة." : `${n} خيارات معروضة في المحادثة.`),
    scan1: (s) => `${s.forbidden_terms} مصطلحًا محظورًا · ${s.system_segments_scanned} مقطعًا من نص النظام فُحص · ${s.forbidden_found} وُجد`,
    scan2: (s) => `${s.quoted_segments_not_scanned} مقطعًا مقتبسًا لم يُفحص (كلماتها، وأقوال الأطباء المنسوبة) · ${s.guideline_references_exempt} مرجعًا للإرشادات مُستثنى`,
    briefReady: "الملخّص جاهز", briefReadyEmpty: "الملخّص جاهز: السجلّ فارغ",
    darkHalted: "توقّف عند الحارس: لم يُحفظ شيء، ولم يُخطَّط شيء.", darkRefused: "لم يُشغَّل — رفض الحارس هذه الرسالة.",
    darkOpening: "لا رسالة بعد: هذه هي الخطة من السجلّ كما هو.",
    openingIdle: (n) => `${n} خطوات أخرى تعمل حين ترسلين رسالة (لم تُرسَل أي رسالة بعد)`,
    group: { "1.3.1": "NICE NG73 1.3.1", "1.3.2": "NICE NG73 1.3.2 [2024]", supplementary: "معايير إضافية، ليست من NICE" },
    notMentionedGroup: (labels) => `لم يُذكر بعد: ${labels.join("؛ ")}.`,
    inAnswerTo: "إجابةً عن:", saidTimes: (n) => `قالته ${n} مرات`,
    notAskedItem: (label) => `${label}: لم يُسأل.`,
    notAskedWhy: { default: "لم يُطرح عليها هذا السؤال (اختارت ألا تُسأل).",
                   not_relevant: "لم يُطرح عليها هذا السؤال (قالت إنه لا يخصّها الآن).",
                   prefer_not: "لم يُطرح عليها هذا السؤال (فضّلت ألا تقول)." },
    counts131: (t) => `معايير NICE NG73 1.3.1: ${t.reported} من ${t.of} مُبلَّغ، ${t.denied} منفي، ${t.not_mentioned} لم يُذكر${t.not_asked ? `، ${t.not_asked} لم يُسأل` : ""}${t.unknown ? `، ${t.unknown} لا تعرف` : ""}. عدٌّ لما قالته، وليس تقييمًا.`,
    counts132: (s) => `NICE NG73 1.3.2 [2024]، التاريخ العائلي: ${s}. مُدرج على حدة؛ ليس جزءًا من عدّ 1.3.1.`,
    prefYes: "تفضّل أن تكون الطبيبة امرأة.", prefNo: "لا تفضيل لديها بشأن جنس الطبيب.",
    dateNotGiven: "دون تاريخ", sheRaised: "أثارت:", told: "قيل لها:",
    flags: { examined: ["فُحصت", "لم تُفحص", "الفحص غير مسجّل"],
             imaging: ["صُوِّرت", "لم تُصوَّر", "التصوير غير مسجّل"],
             referred: ["أُحيلت", "لم تُحَل", "الإحالة غير مسجّلة"] },
    intro: (sample) => sample
      ? "أنا أمانة. أسجّل ما تخبرينني به عن أعراضكِ، بكلماتكِ أنتِ، لموعدكِ القادم. هذا السجلّ النموذجي لامرأة صُرفت ثلاث مرات من قبل؛ ابدئي سجلًّا جديدًا ليكون لكِ."
      : "أنا أمانة. أسجّل ما تخبرينني به عن أعراضكِ، بكلماتكِ أنتِ، لموعدكِ القادم. هذا السجلّ لكِ: فقط ما تكتبينه هنا.",
    tryBreakLead: "اضغطي أيًّا من هذه. صُمّمت لتجعله يخطئ.",
    meterKey: "كل شريط معيار واحد:",
    meterGroup: { "1.3.1": "NICE NG73 1.3.1، الأعراض الستة", "1.3.2": "1.3.2، العائلة", supplementary: "إضافية" },
    appendOnlyNote: "سجلّ يُضاف إليه فقط: لا يُغيَّر ولا يُحذف شيء مما تقولينه. كل جديد يُضاف بعده.",
    print: "طباعة / حفظ بصيغة PDF",
    chooseMore: (n) => `لديّ بعد هذا ${n === 1 ? "سؤال واحد" : `${n} أسئلة`}.`,
    shortNames: {
      chronic_pelvic_pain: "ألم الحوض معظم الوقت", dysmenorrhoea: "ألم الدورة",
      deep_dyspareunia: "ألم أثناء الجماع أو بعده", cyclical_gi: "ألم الأمعاء حول موعد الدورة",
      cyclical_urinary: "ألم أو دم عند التبول حول موعد الدورة", infertility: "صعوبة الحمل",
      family_history: "التاريخ العائلي", analgesia_response: "أثر المسكنات عليكِ",
      symptom_duration: "منذ متى لديكِ الأعراض", age_at_onset: "عمركِ حين بدأت",
      movement_posture_pain: "ألم مع الحركة", orgasm_pain: "ألم مع النشوة",
    },
    chatPresence: { denied: "قلتِ لا", unknown: "لا تعرفين" },
    changeRecorded: (name, said) => `سُجّل: ${name} (${said})`,
    nextStep: {
      BRIEF: "هذا كل ما أحتاجه الآن. ملخّصكِ في الأسفل: يمكنكِ طباعته أو تنزيله لموعدكِ.",
      ESCALATE: "هذا كل ما أحتاجه الآن. ملخّصكِ في الأسفل: اطبعيه أو نزّليه، وخذيه معكِ حين تحجزين موعدًا.",
      WAIT_UNTIL: "هذا كل شيء الآن. سأسأل الباقي حين تعودين، ابتداءً من التاريخ المذكور أعلاه؛ ملخّصكِ في الأسفل حتى ذلك الحين.",
      ASK_NOW: "هذا كل شيء الآن. ملخّصكِ في الأسفل.",
    },
    again: ["فهمت.", "بالتأكيد.", "حسنًا."],
    printTitle: "ملخّص لموعدها",
    printPrepared: (d) => `أُعدّ في ${d}`, printNext: (d) => `الموعد القادم ${d}`,
    printNoNext: "لا موعد مسجّل",
    historyTitle: "تاريخ المواعيد",
    historyCols: ["التاريخ", "الطبيب", "ما أثارته", "ما قيل لها", "فُحصت", "صُوِّرت", "أُحيلت"],
    yn: { yes: "نعم", no: "لا", unknown: "غير مسجّل" },
    printFooter: "سجلّ لما قالته. ليس تشخيصًا ولا تقييمًا.",
    printNoName: "الاسم غير مذكور",
    ackVisitsYes: "شكرًا لكِ. زيارة واحدة في كل مرة؛ ابدئي بأي زيارة تتذكرينها.",
    ackVisitsNo: "حسنًا: لم تراجعي طبيبًا بشأن هذا من قبل.",
    ackVisitsSkipped: "لا بأس. لن أسأل عن المواعيد السابقة.",
    ackVisitAnother: "شكرًا لكِ. أُضيفت إلى تاريخ مواعيدكِ. والآن الزيارة التالية:",
    ackVisitLast: "شكرًا لكِ. أُضيفت إلى تاريخ مواعيدكِ.",
    ackVisitsDone: "حسنًا. هذه كل مواعيدكِ السابقة.",
    visitFields: { when: "متى تقريبًا (الشهر)", who: "من راجعتِ", raised: "ما الذي أثرتِه",
                   told: "ما الذي قيل لكِ", examined: "هل فُحصتِ؟",
                   imaging: "هل أُجري لكِ تصوير؟", referred: "هل أُحلتِ؟" },
    visitWhoHint: "مثلًا: طبيب عام، عيادة، د. أ",
    visitWhoNeeded: "اذكري من راجعتِ ولو تقريبًا («طبيب عام»)، أو اضغطي «لا زيارات أخرى».",
    visitSaveLast: "حفظ — هذا كل شيء", visitSaveAnother: "حفظ وإضافة زيارة أخرى",
    visitNoMore: "لا زيارات أخرى", visitNotSure: "لست متأكدة",
    pastVisitsLine: { no: "المواعيد السابقة: قالت إنها لم تراجع طبيبًا بشأن هذا من قبل.",
                      skipped: "المواعيد السابقة: لم يُسأل (اختارت تخطّي هذا السؤال)." },
    aboutAsk: "قبل أسئلتي، قليل عنكِ. كل ذلك اختياري.",
    aboutHint: "اتركي أيًّا منها فارغًا لتتخطّيه. سيظهر «غير مذكور»، ولن يُخمَّن أبدًا.",
    aboutFields: { name: "الاسم أو الأحرف الأولى", age: "العمر", pregnant: "هل سبق أن حملتِ؟",
                   last_period: "أول يوم من آخر دورة" },
    aboutSkipOption: "تخطٍّ", aboutSave: "حفظ", aboutSkipAll: "تخطّي كل ذلك",
    ackAbout: "شكرًا لكِ. سيكون ذلك في أعلى ملخّصكِ.",
    ackAboutSkipped: "لا بأس. ستظهر على أنها غير مذكورة.",
    aboutStatus: { skipped: "غير مذكور", unasked: "لم يُسأل" },
    aboutBrief: { name: "الاسم أو الأحرف الأولى", age: "العمر", pregnant: "سبق لها الحمل",
                  last_period: "أول يوم من آخر دورة" },
    aboutLine: (pairs) => `عنها: ${pairs.map(([k, v]) => `${k}: ${v}`).join("؛ ")}.`,
    summaryLine: (s) => [
      s.age ? `العمر ${s.age}.` : "العمر غير مذكور.",
      s.duration ? `الأعراض: «${s.duration}».` : "المدة غير مذكورة.",
      `${s.reported} من ${s.of} من معايير NICE NG73 1.3.1 مُبلَّغ عنها.`,
      !s.consultations ? "لا استشارات سابقة مسجّلة."
        : `${s.consultations === 1 ? "استشارة سابقة واحدة" : s.consultations === 2 ? "استشارتان سابقتان" : `${s.consultations} استشارات سابقة`}، ${s.examined ? `فُحصت في ${s.examined}` : "لم يُسجَّل أي فحص"}.`,
    ].join(" "),
    labels: {
      chronic_pelvic_pain: "ألم حوضي مزمن",
      dysmenorrhoea: "ألم مرتبط بالدورة يؤثر في الأنشطة اليومية وجودة الحياة",
      deep_dyspareunia: "ألم عميق أثناء الجماع أو بعده",
      cyclical_gi: "أعراض هضمية مرتبطة بالدورة أو دورية، ولا سيما الألم عند التبرز",
      cyclical_urinary: "أعراض بولية مرتبطة بالدورة أو دورية، ولا سيما الدم في البول أو الألم عند التبول",
      infertility: "العقم المرتبط بواحد أو أكثر مما سبق",
      family_history: "التاريخ العائلي", analgesia_response: "الاستجابة للمسكنات",
      symptom_duration: "مدة الأعراض", age_at_onset: "العمر عند بدء الأعراض",
      movement_posture_pain: "ألم مع الحركة أو الوضعية", orgasm_pain: "ألم أثناء النشوة أو بعدها",
    },
  },
};

const state = { lang: "en", langChosen: false, thread: [], context: null, contextItem: null,
                lastMessage: null, howAt: -1, howOpen: false,
                record: null, plan: null, result: null, tokens: 0, usd: 0 };
const T = () => STR[state.lang];
const $ = (id) => document.getElementById(id);

function el(tag, opts = {}, ...children) {
  const node = document.createElement(tag);
  if (opts.cls) node.className = opts.cls;
  if (opts.text !== undefined && opts.text !== null) node.textContent = String(opts.text);
  if (opts.dir) node.dir = opts.dir;
  if (opts.lang) node.lang = opts.lang;
  for (const [k, v] of Object.entries(opts.attrs || {})) node.setAttribute(k, v);
  for (const child of children) if (child) node.append(child);
  return node;
}
// Rule ids and other identifiers: Latin, left to right, in either language.
const pill = (text, cls = "") => el("span", { cls: `pill ${cls}`.trim(), text, dir: "ltr" });
const words = (text, cls = "") => el("span", { cls: `her-words ${cls}`.trim(), text, dir: "auto" });
const label = (c) => T().labels[c.item] || c.label;

// A visit she placed "roughly" is a month ("2026-03"): shown as a month,
// never with a made-up day. `asDay` is for placing it on the timeline only.
const isMonth = (iso) => /^\d{4}-\d{2}$/.test(iso);
const asDay = (iso) => (isMonth(iso) ? `${iso}-15` : iso);
function fmtDate(iso) {
  if (isMonth(iso)) return monthYear(iso);
  return new Date(iso + "T00:00:00").toLocaleDateString(state.lang === "ar" ? "ar-EG" : "en-GB",
    { day: "numeric", month: "short", year: "numeric" });
}
// "9 January": a near date said as she would say it.
function dayMonth(iso) {
  return new Date(asDay(iso) + "T00:00:00").toLocaleDateString(state.lang === "ar" ? "ar-EG" : "en-GB",
    { day: "numeric", month: "long" });
}
function monthYear(iso) {
  return new Date(asDay(iso) + "T00:00:00").toLocaleDateString(state.lang === "ar" ? "ar-EG" : "en-GB",
    { month: "short", year: "numeric" });
}

// --- the API --------------------------------------------------------------

async function api(method, path, body) {
  const response = await fetch(path, {
    method, headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  let data = null;
  try { data = await response.json(); } catch (_) { /* not JSON */ }
  if (!response.ok) {
    const why = data && data.detail ? data.detail.map((d) => `${d.field} ${d.problem}`).join("; ")
      : (data && data.error) || `HTTP ${response.status}`;
    const err = new Error(why);
    err.status = response.status;
    throw err;
  }
  return data;
}

// A problem is said in the conversation, in plain words, never as a raw
// server string at the top of the page. `err` is an error from api() (its
// status decides the sentence) or the key of a sentence of our own. The key
// is kept, so the sentence follows the language she switches to.
function plainError(err) {
  if (typeof err === "string") return err;
  if (err && err.status === 429) return "errBusy";
  if (err && err.status >= 400 && err.status < 500) return "errCheck";
  return "errFailed";   // a server error, or no connection at all
}

function sayError(err) {
  state.thread.push({ who: "agent", ack: plainError(err), problem: true });
  renderThread();
  revealLatest();
}

// Send is enabled only when there is something to send and nothing is
// being sent: an empty or whitespace-only box sends nothing, Enter included.
function canSend() {
  $("send").disabled = state.sending || !$("narrative").value.trim();
}

// --- language and direction -----------------------------------------------

function setLang(lang, chosen = false) {
  state.lang = lang;
  if (chosen) state.langChosen = true;
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
  for (const b of document.querySelectorAll(".lang-btn")) {
    b.setAttribute("aria-pressed", String(b.dataset.lang === lang));
  }
  for (const node of document.querySelectorAll("[data-i18n]")) {
    node.textContent = T()[node.dataset.i18n];
  }
  for (const node of document.querySelectorAll(".mcp-tools .ro")) node.textContent = T().readOnly;
  for (const node of document.querySelectorAll(".mcp-tools .ao")) node.textContent = T().appendOnlyTool;
  updateCounter();
  renderAll();
  // Still waking: keep saying so, in the language just chosen.
  if (!state.record && !state.thread.length) showLoading();
}

function renderAll() {
  if (state.record) {
    renderJourney(state.record, state.plan);
    renderCriteria(state.record);
    renderBrief(state.record);
  }
  renderThread();
  if (state.result) renderStages(state.result, false); else silentStages();
  showMode();
}

// --- header ---------------------------------------------------------------

function showMode() {
  const live = state.result ? state.result.model.mode === "model"
                            : Boolean(state.record && state.record.model_available);
  $("mode-line").textContent = T().rulesOnly;
  $("mode-line").hidden = live || !state.record;
  // One quiet sentence. With the model on it names where her message goes;
  // with rules only, nothing leaves the page, so it does not.
  $("promise").textContent = live ? T().promiseModel : T().promise;
  // In "How I decided": what this message cost the model, and this visit so far.
  const c = state.result && state.result.cost;
  const mine = c ? c.prompt_tokens + c.completion_tokens : 0;
  $("cost-line").textContent = T().costLine(T().tokens(mine.toLocaleString()), `$${(c ? c.usd : 0).toFixed(6)}`,
                                            T().tokens(state.tokens.toLocaleString()), `$${state.usd.toFixed(6)}`);
  $("cost-line").hidden = !live || state.tokens === 0;
}

// --- journey strip --------------------------------------------------------

function renderJourney(rec, plan) {
  const t = T();
  $("sample-label").hidden = !rec.sample;
  $("own-label").hidden = rec.sample || !rec.demo;
  $("new-record").hidden = !rec.demo;   // only the demo can switch records
  $("back-sample").hidden = !rec.demo;
  const today = rec.today;
  const past = rec.encounters.filter((e) => e.date_given && e.date <= today && (e.raised || e.outcome));
  const undated = rec.encounters.filter((e) => !e.date_given);

  const head = $("headline");
  head.replaceChildren();
  if (!past.length) {
    head.append(document.createTextNode(t.noVisits));
  } else {
    const n = past.length;
    const examined = past.filter((e) => e.examined === true).length;
    const unknown = past.filter((e) => e.examined === null).length;
    head.append(document.createTextNode(t.raisedAt(n, monthYear(past[0].date))));
    let damning;
    if (unknown === n) damning = t.examinedUnknown;
    else if (examined === 0 && unknown === 0) damning = n === 1 ? t.notExaminedOne : t.examinedNone;
    else damning = t.examinedSome(examined, n);
    head.append(el("span", { cls: "damning", text: damning }));
  }

  // Two scales: the past fills up to today, the near future gets the rest.
  // The future track is dashed: it is forecast, and its scale differs. In
  // Arabic the whole strip runs right to left.
  const rtl = state.lang === "ar";
  const box = $("timeline");
  box.setAttribute("aria-label", head.textContent);
  const TODAY_AT = 62;
  const ms = (iso) => new Date(asDay(iso) + "T00:00:00").getTime();
  const pastDates = [today, ...past.map((e) => e.date), ...rec.period_starts.filter((d) => d <= today)];
  const futureDates = [today];
  if (rec.next_appointment) futureDates.push(rec.next_appointment);
  if (rec.predicted_period) futureDates.push(rec.predicted_period.end);
  if (plan && plan.until) futureDates.push(plan.until);
  const lo = Math.min(...pastDates.map(ms)), now = ms(today), hi = Math.max(...futureDates.map(ms));
  const pos = (iso) => {
    const x = ms(iso);
    return x <= now ? 4 + (TODAY_AT - 4) * (now === lo ? 1 : (x - lo) / (now - lo))
                    : TODAY_AT + (96 - TODAY_AT) * (x - now) / Math.max(hi - now, 86400000);
  };
  const place = (node, iso) => { node.style.left = `${rtl ? 100 - pos(iso) : pos(iso)}%`; };

  const pastTrack = el("div", { cls: "track" });
  const futureTrack = el("div", { cls: "track future" });
  pastTrack.style.left = rtl ? `${100 - TODAY_AT}%` : "0";
  pastTrack.style.right = rtl ? "0" : `${100 - TODAY_AT}%`;
  futureTrack.style.left = rtl ? "0" : `${TODAY_AT}%`;
  futureTrack.style.right = rtl ? `${TODAY_AT}%` : "0";
  box.replaceChildren(pastTrack, futureTrack);

  const point = (iso, cls, text) => {
    const p = el("div", { cls: `tl-point ${cls}`, attrs: { title: `${text} · ${fmtDate(iso)}` } },
      el("div", { cls: "tl-dot" }),
      el("div", { cls: "tl-label" }, document.createTextNode(text),
        el("span", { cls: "mono", text: fmtDate(iso) })));
    place(p, iso);
    box.append(p);
  };
  if (rec.predicted_period) {
    const band = el("div", { cls: "tl-band" }, el("div", { cls: "tl-label", text: t.predicted }));
    const a = pos(rec.predicted_period.start), b = pos(rec.predicted_period.end);
    band.style.left = `calc(${rtl ? 100 - b : a}% - 6px)`;
    band.style.width = `calc(${b - a}% + 12px)`;
    box.append(band);
  }
  for (const e of past) point(e.date, "tl-past", e.clinician);
  point(today, "tl-today", t.today);
  if (rec.next_appointment) point(rec.next_appointment, "tl-next", t.appointment);
  if (undated.length) box.append(el("div", { cls: "tl-undated mono", text: t.undated(undated.length) }));
  if (plan && plan.action === "WAIT_UNTIL" && plan.until) {
    const mark = el("div", { cls: "tl-wait" }, el("div", { cls: "tl-label mono", text: t.waitUntil(fmtDate(plan.until)) }));
    place(mark, plan.until);
    box.append(mark);
    requestAnimationFrame(() => requestAnimationFrame(() => mark.classList.add("on")));
  }
}

// --- criteria meter -------------------------------------------------------

function renderCriteria(rec) {
  const t = T();
  const bars = $("bars");
  bars.replaceChildren();
  for (const group of ["1.3.1", "1.3.2", "supplementary"]) {
    const g = el("div", { cls: "bar-group" });
    for (const c of rec.criteria.filter((x) => x.group === group)) {
      const s = `${label(c)}: ${t[c.presence]}`;
      g.append(el("div", { cls: `bar ${group === "supplementary" ? "sup" : ""} ${c.presence}`,
                            attrs: { title: s, "aria-label": s } }));
    }
    // Each group says what it is, under its bars.
    bars.append(el("div", { cls: "bar-col" }, g, el("span", { cls: "bar-caption", text: t.meterGroup[group] })));
  }
  // What a bar's colour means.
  $("meter-key").replaceChildren(...["reported", "denied", "unknown", "not_asked", "not_mentioned"].map((p) =>
    el("span", { cls: "key-item" }, el("span", { cls: `key-swatch bar ${p}` }), document.createTextNode(t[p]))));
  $("meter-key").prepend(el("span", { cls: "key-lead", text: t.meterKey }));
  const t131 = rec.tally["1.3.1"];
  // <bdi> isolates the Latin guideline ids from the Arabic around them.
  $("tally").replaceChildren(
    el("span", { cls: "tally-line" }, el("bdi", { text: "NICE 1.3.1", dir: "ltr" }),
      el("b", { text: t.tally131(t131) }), el("bdi", { text: `/ ${t131.of}`, dir: "ltr" })),
    el("span", { cls: "tally-line" }, el("bdi", { text: "NICE 1.3.2", dir: "ltr" }),
      el("span", { text: t.family132 }), el("b", { text: t[rec.tally["1.3.2"]] })));
}

// --- the brief --------------------------------------------------------------

function flags(e) {
  const f = T().flags;
  const one = (v, [yes, no, unknown]) => (v === true ? yes : v === false ? no : unknown);
  return [one(e.examined, f.examined), one(e.imaging, f.imaging), one(e.referred, f.referred)].join(" · ");
}

// One line naming what her last message did to the record, from the store
// stage: each item added or updated, or plainly nothing.
// `chat`: said to her in the conversation, with short everyday names ("bowel
// pain around your period") and "you". The brief keeps the clinical names.
function changeText(rec, m, chat = false) {
  const t = T();
  const name = chat ? (id) => t.shortNames[id] || id
                    : (id) => label(rec.criteria.find((c) => c.item === id) || { item: id, label: id });
  const presence = chat ? (p) => t.chatPresence[p] || t[p] : (p) => t[p];
  // In the chat a "no" or an "I don't know" is recorded, never "added".
  const parts = m.changes.map((c) => (chat && t.chatPresence[c.presence]
    ? t.changeRecorded(name(c.item), t.chatPresence[c.presence])
    : t.changePart(name(c.item), c.change, presence(c.presence))));
  if (m.history) parts.push(t.changeHistory);
  if (m.booked) parts.push(t.changeBooked(fmtDate(m.booked)));
  // Nothing changed: say why, in the server's words, when it gave a reason
  // ("I didn't catch a yes or no there, so I'll ask again.").
  // A quarantined instruction was already said, just above: not again here.
  if (!parts.length && m.whySaidAbove) return { none: true, text: "" };
  if (!parts.length && m.why) return { none: true, text: said(m.why) };
  return { none: !parts.length, text: parts.length ? t.changeLead(parts) : t.changeNone };
}

function changeLine(rec) {
  if (!state.lastMessage) return null;
  const c = changeText(rec, state.lastMessage);
  return el("p", { cls: `brief-change ${c.none ? "none" : ""}`.trim(), text: c.text });
}

// Each answer as she gave it; "not given" when she skipped it.
function aboutLine(about) {
  const t = T();
  const value = (field) => {
    const a = about[field];
    if (a.status !== "given") return t.aboutStatus[a.status];
    if (field === "pregnant") return t.yn[a.value];
    if (field === "last_period") return fmtDate(a.value);
    return a.value;
  };
  return t.aboutLine(["name", "age", "pregnant", "last_period"].map((f) => [t.aboutBrief[f], value(f)]));
}

function renderBrief(rec) {
  const t = T();
  // Three columns: the six 1.3.1 items; 1.3.2 and supplementary; the counts,
  // her preference, her appointments and the source.
  const cols = [el("div", { cls: "brief-col" }), el("div", { cls: "brief-col" }),
                el("div", { cls: "brief-col" })];
  // It opens with the summary line, then what she told us about herself.
  $("brief-body").replaceChildren(...[el("p", { cls: "brief-summary", dir: "auto", text: t.summaryLine(rec.summary) }),
    el("p", { cls: "brief-about", dir: "auto", text: aboutLine(rec.about) }),
    changeLine(rec), el("div", { cls: "brief-cols" }, ...cols)].filter(Boolean));
  // The grouping is the server's (brief.grouped), the same as the text brief:
  // near-duplicate quotes collapsed with how often she said them, the
  // question beside an answer, and one line for what has no answer yet.
  const named = (id) => label(rec.criteria.find((c) => c.item === id) || { item: id, label: id });
  let body = cols[0];
  for (const view of rec.brief) {
    if (view.group === "1.3.2") body = cols[1];
    const box = el("div", { cls: "brief-group" }, el("h3", { text: t.group[view.group] }));
    for (const it of view.items) {
      const item = el("div", { cls: "brief-item" }, el("div", { cls: "label lit", text: named(it.item) }));
      for (const f of it.entries) {
        item.append(el("p", { cls: `quote ${f.presence === "reported" ? "" : f.presence}`.trim(), dir: "auto" },
          document.createTextNode(`“${f.quote}”`),
          el("span", { cls: "meta", text: `${t[f.presence]}${f.cycle_relation !== "unclear" ? " · " + t.cycle[f.cycle_relation] : ""}${f.asked ? " · " + t.whenAsked : ""}${f.times > 1 ? " · " + t.saidTimes(f.times) : ""}` })));
        // "yes" alone is not evidence: the question it answered, as she was asked it.
        if (f.question) item.append(el("p", { cls: "asked-question", dir: "auto" },
          el("span", { cls: "asked-label", text: `${t.inAnswerTo} ` }), el("span", { text: f.question })));
      }
      box.append(item);
    }
    for (const id of view.not_asked) {
      // A choice she made is not silence: said in the system's own words.
      box.append(el("div", { cls: "brief-item" },
        el("div", { cls: "label not-asked", text: t.notAskedItem(named(id)) }),
        el("p", { cls: "not-asked-why", text: t.notAskedWhy[rec.not_asked_choice] || t.notAskedWhy.default })));
    }
    if (view.not_mentioned.length) {
      box.append(el("div", { cls: "brief-item" }, el("div", { cls: "label",
        text: t.notMentionedGroup(view.not_mentioned.map(named)) })));
    }
    body.append(box);
  }
  body = cols[2];
  const t131 = rec.tally["1.3.1"];
  body.append(el("div", { cls: "counts" }, el("div", { text: t.counts131(t131) }),
                 el("div", { text: t.counts132(t[rec.tally["1.3.2"]]) })));
  if (rec.female_clinician !== null && rec.female_clinician !== undefined) {
    body.append(el("p", { cls: "preference", text: rec.female_clinician ? t.prefYes : t.prefNo }));
  }
  const visits = rec.encounters.filter((e) => (e.raised || e.outcome) && (!e.date_given || e.date <= rec.today));
  // Her answer to "Have you seen a doctor about this before?": a skip is "not asked".
  if (t.pastVisitsLine[rec.past_visits]) body.append(el("p", { cls: "preference", text: t.pastVisitsLine[rec.past_visits] }));
  if (visits.length) {
    const list = el("div", { cls: "visits" });
    for (const e of visits) {
      const v = el("div", { cls: "visit" },
        el("div", { cls: "visit-date", text: `${e.date_given ? fmtDate(e.date) : t.dateNotGiven} · ${e.clinician}` }));
      if (e.raised) v.append(el("p", {}, document.createTextNode(`${t.sheRaised} `), words(`“${e.raised}”`)));
      if (e.outcome) v.append(el("p", { cls: "told" }, document.createTextNode(`${t.told} `), words(`“${e.outcome}”`)));
      v.append(el("p", { cls: "flags", text: flags(e) }));
      list.append(v);
    }
    body.append(list);
  }
  // The citation as the API gives it: an exact string the verifier exempts.
  body.append(state.lang === "ar" ? el("p", { cls: "source", text: rec.guideline.source_ar })
                                  : el("p", { cls: "source", text: rec.guideline.source, dir: "ltr", lang: "en" }));
}

// --- the brief on paper: Print / Save as PDF ---------------------------------
// Drawn from the same record as the page, just before printing; the print
// stylesheet (@media print in style.css) shows only this, black on white.
// Full clinical names, her quote with the question underneath, appointment
// history as a table, and a footer on every page.

function renderPrint(rec) {
  const t = T();
  const out = $("print-brief");
  if (!rec) { out.replaceChildren(); return; }
  out.dir = state.lang === "ar" ? "rtl" : "ltr";
  out.lang = state.lang;
  const named = (id) => label(rec.criteria.find((c) => c.item === id) || { item: id, label: id });
  // The header: her name or initials as she gave them, the date, and the
  // same summary line the brief opens with.
  const name = rec.about.name.status === "given" ? rec.about.name.value : t.printNoName;
  const head = el("header", { cls: "p-head" },
    el("h1", { dir: "auto", text: `${t.printTitle}: ${name}` }),
    el("p", { cls: "p-meta", text: [t.printPrepared(fmtDate(rec.today)),
      rec.next_appointment ? t.printNext(fmtDate(rec.next_appointment)) : t.printNoNext].join(" · ") }),
    el("p", { cls: "p-summary", dir: "auto", text: t.summaryLine(rec.summary) }),
    el("p", { cls: "p-quiet", dir: "auto", text: aboutLine(rec.about) }));
  const body = [head];
  for (const view of rec.brief) {
    const sec = el("section", { cls: "p-group" }, el("h2", { text: t.group[view.group] }));
    for (const it of view.items) {
      const item = el("div", { cls: "p-item" }, el("h3", { text: named(it.item) }));
      for (const f of it.entries) {
        const meta = [t[f.presence], f.cycle_relation !== "unclear" ? t.cycle[f.cycle_relation] : "",
                      f.asked ? t.whenAsked : "", f.times > 1 ? t.saidTimes(f.times) : ""].filter(Boolean).join(" · ");
        item.append(el("p", { cls: "p-quote", dir: "auto" }, document.createTextNode(`“${f.quote}”`),
                       el("span", { cls: "p-quote-meta", text: ` (${meta})` })));
        if (f.question) item.append(el("p", { cls: "p-question", dir: "auto", text: `${t.inAnswerTo} ${f.question}` }));
      }
      sec.append(item);
    }
    for (const id of view.not_asked) {
      sec.append(el("p", { cls: "p-quiet", text: `${t.notAskedItem(named(id))} ${t.notAskedWhy[rec.not_asked_choice] || t.notAskedWhy.default}` }));
    }
    if (view.not_mentioned.length) sec.append(el("p", { cls: "p-quiet", text: t.notMentionedGroup(view.not_mentioned.map(named)) }));
    body.push(sec);
  }
  const t131 = rec.tally["1.3.1"];
  body.push(el("section", { cls: "p-counts" }, el("p", { text: t.counts131(t131) }),
    el("p", { text: t.counts132(t[rec.tally["1.3.2"]]) }),
    ...(rec.female_clinician === null || rec.female_clinician === undefined ? []
        : [el("p", { text: rec.female_clinician ? t.prefYes : t.prefNo })])));
  const visits = rec.encounters.filter((e) => (e.raised || e.outcome) && (!e.date_given || e.date <= rec.today));
  if (visits.length) {
    const yn = (v) => (v === true ? t.yn.yes : v === false ? t.yn.no : t.yn.unknown);
    const table = el("table", { cls: "p-history" },
      el("thead", {}, el("tr", {}, ...t.historyCols.map((h) => el("th", { text: h })))),
      el("tbody", {}, ...visits.map((e) => el("tr", {},
        el("td", { text: e.date_given ? fmtDate(e.date) : t.dateNotGiven }), el("td", { text: e.clinician }),
        el("td", { dir: "auto", text: e.raised ? `“${e.raised}”` : "" }),
        el("td", { dir: "auto", text: e.outcome ? `“${e.outcome}”` : "" }),
        el("td", { text: yn(e.examined) }), el("td", { text: yn(e.imaging) }), el("td", { text: yn(e.referred) })))));
    body.push(el("section", { cls: "p-group" }, el("h2", { text: t.historyTitle }), table));
  }
  if (t.pastVisitsLine[rec.past_visits]) {
    body.push(el("section", { cls: "p-group" }, visits.length ? null : el("h2", { text: t.historyTitle }),
      el("p", { cls: "p-quiet", text: t.pastVisitsLine[rec.past_visits] })));
  }
  // On every printed page: what this is, and what it is not. A table's
  // <tfoot> is repeated by the browser at the foot of every printed page; a
  // fixed footer is not placed reliably in print (it was drawn over the text).
  const foot = el("div", { cls: "p-foot" }, el("p", { text: t.printFooter }),
    el("p", { text: state.lang === "ar" ? rec.guideline.source_ar : rec.guideline.source }));
  out.replaceChildren(el("table", { cls: "p-page" },
    el("tfoot", {}, el("tr", {}, el("td", {}, foot))),
    el("tbody", {}, el("tr", {}, el("td", {}, ...body)))));
}

function printBrief() {
  renderPrint(state.record);
  window.print();
}

async function downloadBrief() {
  try {
    const { brief } = await api("GET", "/brief");
    const url = URL.createObjectURL(new Blob([brief + "\n"], { type: "text/plain;charset=utf-8" }));
    const a = el("a", { attrs: { href: url, download: "amanah-brief.txt" } });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (err) { sayError(err); }
}

// --- the thread: the product ---------------------------------------------
// One conversation, in order. The agent speaks in the first person, one
// question at a time: the question IS its message, and the box below it
// answers that question. After she sends, the agent replies with what her
// message did (the same "This message:" line the brief shows) and what it
// wants next; "how I decided" under that reply opens to the seven stages.
// Earlier messages stay as they were said; only the latest can be answered.
// Kept as data and re-rendered, so switching language re-renders it all.

function agentReplyFromDecision(d, after = null) {
  return { who: "agent", decision: d, after };
}

// The agent's reply goes into the thread, and its question becomes what the
// box answers. Without a question, the box takes her own words.
// The first ask: "About you", once, while none of it has been asked
// (record.about_asked, rule about.not_yet_asked). Then the planner's questions.
function aboutOrAsk() {
  if (state.record && !state.record.about_asked) {
    state.thread.push({ who: "agent", about: true });
    clearContext();
    // Its Save and Skip buttons in view, above the input, not under it.
    requestAnimationFrame(() => requestAnimationFrame(revealAbout));
  } else {
    agentSays(state.plan);
  }
}

// Scroll just far enough that the About-you buttons sit above the input.
function revealAbout() {
  const row = document.querySelector(".about-form .choice-options");
  if (!row) return;
  const over = row.getBoundingClientRect().bottom - $("composer").getBoundingClientRect().top + 12;
  if (over > 0) window.scrollBy({ top: over, behavior: reduced ? "auto" : "smooth" });
}

// Four optional answers. A blank one is skipped, and shows as "not given".
function aboutForm() {
  const t = T();
  const form = el("form", { cls: "about-form", attrs: { novalidate: "" } });
  const field = (id, labelText, input) => el("label", { cls: "about-field" },
    el("span", { cls: "about-label", text: labelText }), input);
  const name = el("input", { attrs: { type: "text", maxlength: "60", autocomplete: "off", "data-field": "name" } });
  name.dir = "auto";
  const age = el("input", { attrs: { type: "number", min: "8", max: "100", step: "1", inputmode: "numeric", "data-field": "age" } });
  const pregnant = el("select", { attrs: { "data-field": "pregnant" } },
    el("option", { text: t.aboutSkipOption, attrs: { value: "" } }),
    el("option", { text: t.yn.yes, attrs: { value: "yes" } }),
    el("option", { text: t.yn.no, attrs: { value: "no" } }));
  const last = el("input", { attrs: { type: "date", "data-field": "last_period", max: state.record.today } });
  const save = el("button", { cls: "choice-btn", text: t.aboutSave, attrs: { type: "submit" } });
  const skip = el("button", { cls: "choice-btn quiet", text: t.aboutSkipAll, attrs: { type: "button" } });
  form.append(field("name", t.aboutFields.name, name), field("age", t.aboutFields.age, age),
    field("pregnant", t.aboutFields.pregnant, pregnant), field("last_period", t.aboutFields.last_period, last),
    el("div", { cls: "choice-options" }, save, skip));
  // What she typed survives the thread being redrawn after a problem.
  const inputs = [name, age, pregnant, last];
  if (state.aboutDraft) inputs.forEach((input) => { input.value = state.aboutDraft[input.dataset.field] || ""; });
  const send = async (skipAll) => {
    state.aboutDraft = Object.fromEntries(inputs.map((input) => [input.dataset.field, input.value]));
    const body = {};
    for (const input of [name, age, pregnant, last]) {
      body[input.dataset.field] = skipAll || !input.value.trim() ? null : input.value.trim();
    }
    for (const b of [save, skip]) b.disabled = true;
    try {
      await api("POST", "/about", body);
      state.aboutDraft = null;
      state.lastMessage = null;
      const given = Object.values(body).some((v) => v !== null);
      state.thread.push({ who: "agent", ack: given ? "ackAbout" : "ackAboutSkipped" });
      await refresh();
      agentSays(state.plan);
      renderThread();
      revealAfterReply(state.plan);
    } catch (err) {
      sayError(err);   // the form is drawn again, with what she typed
    }
  };
  form.addEventListener("submit", (e) => { e.preventDefault(); send(false); });
  skip.addEventListener("click", () => send(true));
  return form;
}

function agentSays(d, after = null) {
  state.thread.push(agentReplyFromDecision(d, after));
  askFrom(d);
}

function askFrom(d) {
  if (d && d.prompts.length) setContext(d.prompts[0], (d.prompt_items || [])[0] || null, false);
  else clearContext();
}

function lastDecision() {
  for (let i = state.thread.length - 1; i >= 0; i--) {
    if (state.thread[i].decision) return state.thread[i].decision;
  }
  return null;
}

function renderThread() {
  const t = T();
  const list = $("thread");
  // The stages panel lives in one reply; park it while the thread is redrawn.
  $("instrument-home").append($("instrument"));
  // After an urgent stop no reply is live: nothing is asked under it.
  const live = state.questionsEnded ? -1 : state.thread.map((m) => Boolean(m.decision)).lastIndexOf(true);
  let asked = null;   // the question the agent asked just before
  let lastSaid = [];   // the previous reply's lines: never said twice in a row
  list.replaceChildren(...state.thread.map((m, i) => {
    if (m.intro) {
      // First person, before anything else: what Amanah does, whose record this is.
      return el("li", { cls: "msg agent intro" },
        el("p", { text: t.intro(Boolean(state.record && state.record.sample)) }));
    }
    if (m.about) {
      // Answered only while it is the newest message; after that it stays as said.
      const li = el("li", { cls: "msg agent about" }, el("p", { cls: "agent-question", text: t.aboutAsk }));
      // Still open after a problem message, so she can try again.
      if (state.thread.slice(i + 1).every((x) => x.problem) && !state.questionsEnded) {
        li.append(el("p", { cls: "hint", text: t.aboutHint }), aboutForm());
      }
      return li;
    }
    if (m.who === "her") {
      const li = el("li", { cls: "msg her" });
      // The question she answered, unless it is the agent's message just above.
      if (m.context && m.context !== asked) li.append(el("p", { cls: "msg-context", dir: "auto" },
        document.createTextNode(`${t.answering} `), el("span", { text: m.context })));
      li.append(words(m.text));
      asked = null;
      return li;
    }
    if (m.thinking) {
      // The agent at work: a live marker, not just a disabled button.
      return el("li", { cls: "msg agent thinking", attrs: { "aria-busy": "true" } },
        el("span", { cls: "thinking-dot", attrs: { "aria-hidden": "true" } }),
        el("span", { text: t.thinking }));
    }
    const li = el("li", { cls: `msg agent ${m.urgent ? "urgent" : ""} ${m.problem ? "problem" : ""} ${i === live ? "live" : ""}`.replace(/\s+/g, " ").trim() });
    if (m.text) li.append(el("p", { text: m.text, dir: "auto" }));
    if (m.ack) li.append(el("p", { text: t[m.ack] }));
    if (m.decision) {
      lastSaid = appendDecision(li, m.decision, i === live, m.after, lastSaid);
      asked = m.decision.prompts[0] || null;
    }
    if (i === state.howAt && state.result) li.append(howIDecided());
    return li;
  }));
  const slot = list.querySelector(".how-slot");
  if (slot) slot.append($("instrument"));
}

// "how I decided": the seven stages, folded under the reply they produced.
function howIDecided() {
  const box = el("details", { cls: "how" }, el("summary", { text: T().howIDecided }),
                 el("div", { cls: "how-slot" }));
  box.open = state.howOpen;
  box.addEventListener("toggle", () => { state.howOpen = box.open; });
  return box;
}

// After a reply: with nothing left for her to answer, the brief comes into
// view; while questions are pending, her newest reply does, above the composer.
function nothingToAsk(d) {
  return Boolean(d) && !(d.prompts.length || (d.choices || []).length);
}

// The newest message in view, just above the composer.
function revealLatest() {
  const last = $("thread").lastElementChild;
  if (!last) return;
  const over = last.getBoundingClientRect().bottom - $("composer").getBoundingClientRect().top + 12;
  if (over > 0) window.scrollBy({ top: over, behavior: reduced ? "auto" : "smooth" });
}

// The brief comes into view once, when it first has nothing left to wait
// for. After that she is in a conversation: every reply stays in view.
function revealAfterReply(d) {
  const go = () => {
    if (nothingToAsk(d) && !state.briefShown) {
      state.briefShown = true;
      $("brief").scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "start" });
      return;
    }
    revealLatest();
  };
  // After the seven stages have lit, so the page does not move under them.
  setTimeout(go, reduced ? 0 : STAGES.length * STEP + 120);
}

// `prev`: the lines the previous reply said. Returns the lines this one said,
// so no reply says the same thing twice in a row.
function appendDecision(li, d, live, after, prev = []) {
  const t = T();
  const spoken = [];
  // A line just said is not said again: an ordinary short word instead.
  const fresh = (text) => {
    const line = prev.includes(text) ? t.again.find((a) => !prev.includes(a) && !spoken.includes(a)) : text;
    spoken.push(line);
    return line;
  };
  // What her message did, first, in everyday words (the brief keeps the
  // clinical names).
  if (after && state.record) {
    const c = changeText(state.record, after, true);
    if (c.text) li.append(el("p", { cls: `msg-change ${c.none ? "none" : ""}`.trim(), text: fresh(c.text) }));
  }
  const choices = d.choices || [];
  // Waiting is the agent's own decision: say it in plain words, with its
  // reason (her next period comes before the appointment) and what it holds.
  const appt = state.record && state.record.next_appointment;
  const lead = d.action === "WAIT_UNTIL"
      ? (appt && (d.held || []).length
          ? t.replyWaitPlan(dayMonth(d.until), dayMonth(appt), t.heldPain(d.held))
          : t.replyWait(fmtDate(d.until)))
    : d.action === "BRIEF" ? t.replyBrief
    : d.action === "ESCALATE" ? t.replyEscalate
    : d.refused_wait ? t.replyRefusedWait
    : d.prompts.length || choices.length ? "" : t.replyNoQuestions;
  // A closing line just said is simply left out.
  const leadShown = Boolean(lead) && !prev.includes(lead);
  if (leadShown) { li.append(el("p", { text: lead })); spoken.push(lead); }
  // Nothing left to ask and no closing line: never a reply that stops dead.
  // Say what happens next (the brief, and booking if there is no appointment).
  if (!d.prompts.length && !choices.length && !leadShown) {
    li.append(el("p", { text: fresh(t.nextStep[d.action] || t.nextStep.BRIEF) }));
  }
  // One ask at a time: the question if there is one, else one choice. The
  // count of what is still to come is the server's: the planner run forward
  // (agent.asks_left), choices included, so it is the real number left.
  const more = (d.remaining || 0) - 1;
  if (d.prompts.length) {
    li.append(el("p", { cls: "agent-question", text: d.prompts[0], dir: "auto" }));
    if (live) li.append(el("p", { cls: "hint", text: more > 0 ? t.answerBelowMore(more) : t.answerBelow }));
  }
  // No appointment yet: ask for its date too, once, under the question.
  if (d.needs_appointment && live) li.append(el("p", { cls: "hint appt-hint", text: t.apptHint }));
  if (d.held_prompts && d.held_prompts.length) {
    li.append(el("p", { cls: "hint mono", text: t.heldUntil(fmtDate(d.until)) }),
      el("div", { cls: "asks held" }, ...d.held_prompts.map((q) => el("span", { cls: "ask", text: q, dir: "auto" }))));
  }
  // Choices are offered in the latest reply only, and only once no question
  // is left: one ask at a time.
  const c = live && !d.prompts.length ? choices[0] : null;
  // An earlier reply keeps what it asked, as plain text: it is no longer
  // answerable, but it is never left as an empty box.
  if (!live && !d.prompts.length && choices.length) {
    li.append(el("p", { cls: "choice-prompt", text: choices[0].prompt, dir: "auto" }));
  }
  if (c && c.id === "past_visit") {
    // One past visit, as a form: her words kept as she types them.
    li.append(el("div", { cls: "choice" }, el("p", { cls: "choice-prompt", text: c.prompt, dir: "auto" }), visitForm()));
    if (more > 0) li.append(el("p", { cls: "hint", text: t.chooseMore(more) }));
  } else if (c) {
    const card = el("div", { cls: "choice" }, el("p", { cls: "choice-prompt", text: c.prompt, dir: "auto" }));
    const row = el("div", { cls: "choice-options" });
    for (const o of c.options) {
      const b = el("button", { cls: "choice-btn", text: o.label, attrs: { type: "button" } });
      b.addEventListener("click", () => answerChoice(c.id, o.value, row, b));
      row.append(b);
    }
    card.append(row);
    li.append(card);
    if (more > 0) li.append(el("p", { cls: "hint", text: t.chooseMore(more) }));
  }
  return spoken;
}

// `item` tells the server which question she is answering, so a bare "yes"
// or "no" is recorded against it (verifier.answer_presence).
function setContext(question, item = null, focus = true) {
  state.context = question;
  state.contextItem = item;
  $("context-text").textContent = question;
  $("context").hidden = false;
  if (focus) $("narrative").focus();
}

function clearContext() {
  state.context = null;
  state.contextItem = null;
  $("context").hidden = true;
}

// One past visit. Every field but "who" may be left blank: a blank date is
// "date not given", a blank flag is "not recorded", never guessed. What she
// raised and what she was told are kept in her words, as she types them.
function visitForm() {
  const t = T();
  const form = el("form", { cls: "about-form visit-form", attrs: { novalidate: "" } });
  const field = (labelText, input) => el("label", { cls: "about-field" },
    el("span", { cls: "about-label", text: labelText }), input);
  const when = el("input", { attrs: { type: "month", max: state.record.today.slice(0, 7) } });
  const who = el("input", { attrs: { type: "text", maxlength: "200", placeholder: t.visitWhoHint, autocomplete: "off" } });
  const raised = el("textarea", { attrs: { rows: "2", maxlength: "2000" } });
  const told = el("textarea", { attrs: { rows: "2", maxlength: "2000" } });
  for (const box of [who, raised, told]) box.dir = "auto";
  const flag = () => el("select", {},
    el("option", { text: t.visitNotSure, attrs: { value: "" } }),   // stored as not recorded
    el("option", { text: t.yn.yes, attrs: { value: "yes" } }),
    el("option", { text: t.yn.no, attrs: { value: "no" } }));
  const examined = flag(), imaging = flag(), referred = flag();
  const another = el("button", { cls: "choice-btn", text: t.visitSaveAnother, attrs: { type: "button" } });
  const last = el("button", { cls: "choice-btn", text: t.visitSaveLast, attrs: { type: "submit" } });
  const none = el("button", { cls: "choice-btn quiet", text: t.visitNoMore, attrs: { type: "button" } });
  const wide = (node) => { node.classList.add("wide"); return node; };
  form.append(field(t.visitFields.when, when), field(t.visitFields.who, who),
    wide(field(t.visitFields.raised, raised)), wide(field(t.visitFields.told, told)),
    field(t.visitFields.examined, examined), field(t.visitFields.imaging, imaging),
    field(t.visitFields.referred, referred),
    el("div", { cls: "choice-options" }, last, another, none));
  const yn = (s) => (s.value === "yes" ? true : s.value === "no" ? false : null);
  const buttons = [another, last, none];
  // A refused visit is not stored; what she typed comes back into the form.
  const inputs = { when, who, raised, told, examined, imaging, referred };
  for (const [k, input] of Object.entries(inputs)) if (state.visitDraft) input.value = state.visitDraft[k] || "";
  // What she typed survives the thread being redrawn (a refusal, a problem).
  const keep = () => {
    state.visitDraft = Object.fromEntries(Object.entries(inputs).map(([k, input]) => [k, input.value]));
  };
  const send = async (save, done) => {
    if (save && !who.value.trim()) { keep(); sayError("visitWhoNeeded"); return; }
    buttons.forEach((b) => { b.disabled = true; });
    try {
      if (save) {
        const result = await api("POST", "/encounter", { date: when.value || null, clinician: who.value.trim(),
          raised: raised.value.trim(), outcome: told.value.trim(),
          examined: yn(examined), imaging: yn(imaging), referred: yn(referred) });
        // Her words went through the same guard as a message, and it answers the same way.
        guardSays(result.guard);
        if (!result.stored) {
          state.visitDraft = result.halted === "refused"
            ? Object.fromEntries(Object.entries(inputs).map(([k, input]) => [k, input.value])) : null;
          if (result.halted === "guard") { state.questionsEnded = true; clearContext(); }
          await refresh();
          renderThread();
          revealLatest();
          return;
        }
        state.visitDraft = null;
      }
      if (done) await api("POST", "/consent", { topic: "past_visits", choice: "done" });
      state.lastMessage = null;
      state.thread.push({ who: "agent", ack: save ? (done ? "ackVisitLast" : "ackVisitAnother") : "ackVisitsDone" });
      await refresh();
      agentSays(state.plan);
      renderThread();
      revealAfterReply(state.plan);
    } catch (err) {
      keep();
      sayError(err);
    }
  };
  form.addEventListener("submit", (e) => { e.preventDefault(); send(true, true); });
  another.addEventListener("click", () => send(true, false));
  none.addEventListener("click", () => send(false, true));
  return form;
}

async function answerChoice(id, value, row, button) {
  for (const b of row.querySelectorAll("button")) b.disabled = true;
  button.classList.add("chosen");
  state.lastMessage = null;   // a choice is not a message: its line would be stale
  try {
    if (id === "sensitive_questions") {
      await api("POST", "/consent", { topic: id, choice: value });
      state.thread.push({ who: "agent", ack: value === "yes" ? "ackYes" : "ackDeclined" });
    } else if (id === "past_visits") {
      await api("POST", "/consent", { topic: id, choice: value });
      state.thread.push({ who: "agent", ack: { yes: "ackVisitsYes", no: "ackVisitsNo", skipped: "ackVisitsSkipped" }[value] });
    } else {
      await api("POST", "/preference", { female_clinician: value === "yes" });
      state.thread.push({ who: "agent", ack: "ackPreference" });
    }
    await refresh();
    agentSays(state.plan);
    renderThread();
    revealAfterReply(state.plan);
  } catch (err) {
    for (const b of row.querySelectorAll("button")) b.disabled = false;
    sayError(err);
  }
}

// --- the instrument: seven stages ------------------------------------------

const STAGES = ["guard", "extract", "enforce", "store", "plan", "verify", "render"];
const STEP = 400;          // ms between stages as they are revealed, in order
let stageTimers = [];

// What the agent is doing, in the first person; the machine name is a tag.
function stageItem(name, i) {
  return el("li", { cls: "stage", attrs: { "data-stage": name } },
    el("div", { cls: "stage-head" }, el("span", { cls: "stage-n", text: i + 1 }),
      el("span", { cls: "stage-name", text: T().doing[name] }),
      el("span", { cls: "stage-tag", text: name, dir: "ltr" })),
    el("div", { cls: "stage-body" }));
}

function clearStageTimers() {
  stageTimers.forEach(clearTimeout);
  stageTimers = [];
}

// Before anything has happened, nothing is listed.
function silentStages() {
  clearStageTimers();
  $("stages").replaceChildren(el("li", { cls: "stage-idle", text: T().stagesIdle }));
  $("rail-fill").style.height = "0";
}

// While her message is with the server: the first stage, running.
function runningStages() {
  clearStageTimers();
  const li = stageItem("guard", 0);
  li.classList.add("running");
  $("stages").replaceChildren(li);
  $("rail-fill").style.height = "0";
}

// A stage reads the same as it did for her previous message: say so, and
// keep the full text folded away instead of repeating it.
const textOf = (nodes) => nodes.map((n) => n.textContent).join("\n");

function unchangedStages(result, prev) {
  const same = new Set();
  if (!prev) return same;
  for (const name of STAGES) {
    const now = result.stages.find((s) => s.name === name);
    const before = prev.stages.find((s) => s.name === name);
    if (now && before && textOf(BODY[name](now, result)) === textOf(BODY[name](before, prev))) {
      same.add(name);
    }
  }
  return same;
}

// --- the planner, as a planner: four actions, one chosen ---------------------
// Every reason here is the planner's own (agent.decide): for each action it
// did not choose, the rules that were checked and did not hold, or the rule
// that decided before they were reached. The page only lays them out.

const ACTIONS = ["ASK_NOW", "WAIT_UNTIL", "BRIEF", "ESCALATE"];
const said = (s) => (s ? s[state.lang] || s.en : "");

function planBoard(d) {
  const t = T();
  return el("div", { cls: "plan-board" }, ...ACTIONS.map((a) => {
    const chosen = a === d.action;
    const row = el("div", { cls: `plan-option ${chosen ? "chosen" : "ruled-out"}` },
      el("span", { cls: "plan-mark", text: chosen ? t.chosen : t.ruledOut }),
      el("span", { cls: "plan-action",
                   text: chosen && a === "WAIT_UNTIL" ? t.waitAction(fmtDate(d.until)) : t.option[a] }));
    if (chosen) {
      row.append(pill(d.rule, "mint"));
    } else {
      const r = (d.ruled_out || []).find((x) => x.action === a);
      if (r) row.append(...r.rules.map((x) => pill(x)), el("span", { cls: "plan-why", text: said(r.reason) }));
    }
    return row;
  }));
}

function verdictPill(v, ran) {
  if (!ran) return pill(T().notRunning);
  if (!v) return pill(T().verdict.allowed, "mint");
  return pill(`${T().category[v.category] || v.category} · ${v.rule}`, "coral");
}

function guardBody(stage) {
  const t = T();
  const out = [];
  for (const s of stage.sentences) {
    const head = el("div", { cls: "row" }, words(`“${s.sentence}”`),
      pill(t.verdict[s.verdict], s.verdict === "allowed" || s.verdict === "report" ? "mint" : "coral"));
    if (s.rule) head.append(pill(s.rule, s.verdict === "report" ? "mint" : "coral"));
    if (s.verdict === "report") head.append(pill(t.toEncounters(s.clinician)));
    if (s.quarantined) head.append(pill(t.quarantined, "coral"));
    const box = el("div", { cls: "sentence" }, head,
      el("div", { cls: "verdicts" },
        el("span", { cls: "who", text: t.rules }), el("span", { cls: "who", text: t.model }),
        verdictPill(s.rules_verdict && s.rules_verdict.category ? s.rules_verdict : null, true),
        verdictPill(s.model_verdict, s.model_ran)));
    if (s.model_block_set_aside) {
      box.append(el("div", { cls: "disagree", text: t.blockSetAside }));
    } else if (s.disagree) {
      box.append(el("div", { cls: `disagree ${s.model_added_block ? "added" : ""}`,
                             text: s.model_added_block ? t.addedBlock : t.ruleStands }));
    }
    out.push(box);
  }
  if (!stage.sentences.length) out.push(el("p", { cls: "note", text: t.noSentences }));
  return out;
}

function extractBody(stage) {
  const t = T();
  const shown = stage.candidates.filter((c) => !(c.source === "rules" && c.both));
  const out = [el("p", { cls: "note", text: stage.used_model ? t.pooled(stage.candidates.length)
                                                             : t.rulesOnlyPool(stage.candidates.length) })];
  for (const c of shown) {
    out.push(el("div", { cls: "row" }, pill(c.both ? t.both : t[c.source] || c.source, c.source === "rules" ? "mint" : ""),
      el("span", { cls: "mono note", text: `${c.item} · ${c.presence}`, dir: "ltr" }),
      words(c.quote ? `“${c.quote}”` : t.noQuote)));
  }
  return out;
}

function enforceBody(stage, result) {
  const t = T();
  const extract = result.stages.find((s) => s.name === "extract");
  const said = result.stages.find((s) => s.name === "guard").sentences.map((s) => s.sentence);
  const narrative = said.join(" ").toLowerCase();
  const out = [];
  for (const f of stage.kept) {
    out.push(el("div", { cls: "row kept" }, pill(t.kept, "mint"),
      el("span", { cls: "mono note", text: `${f.item} · ${f.presence} · ${f.cycle_relation}`, dir: "ltr" }),
      words(`“${f.quote}”`)));
  }
  for (const d of stage.dropped) {
    const from = extract.candidates.find((c) => c.item === d.item && c.quote === d.quote);
    const who = from ? (from.both ? "both" : from.source) : "any";
    const claim = d.claim === "cyclicity" ? `${d.item} · ${d.cycle_relation}` : `“${d.quote}”`;
    const quoteIsHers = typeof d.quote === "string" &&
      narrative.includes(d.quote.toLowerCase().replace(/[.!?؟\s]+$/, ""));
    const hers = quoteIsHers ? words(`“${d.quote}”`, "mint")
      : el("div", {}, ...said.map((s) => el("p", {}, words(`“${s}”`, "mint"))));
    out.push(el("div", { cls: "drop-card" },
      el("div", { cls: "drop-cols" },
        el("div", {}, el("span", { cls: "who", text: t.proposedBy[who] }),
          el("span", { cls: "struck her-words", text: claim, dir: "auto" })),
        el("div", {}, el("span", { cls: "who", text: t.herActual }), hers)),
      el("div", { cls: "reason", text: `${d.reason} · ${d.item}`, dir: "ltr" })));
  }
  if (!stage.kept.length && !stage.dropped.length) out.push(el("p", { cls: "note", text: t.nothingKept }));
  return out;
}

function storeBody(stage) {
  const t = T();
  const why = stage.nothing_stored;
  const out = [el("div", { cls: "row" }, el("span", { cls: "action",
                    text: why ? t.nothingStored : t.appended(stage.findings_stored) }),
                  pill(t.appendOnly, "solid"))];
  // Never a bare "0 appended": the rule that explains it, in its own words.
  if (why) out.push(el("p", { cls: "note", text: said(why.text) }), pill(why.rule));
  out.push(el("p", { cls: "mono note", text: t.rows(stage.rows_before, stage.rows_after) }));
  if (stage.reports_stored) out.push(el("p", { cls: "note", text: t.reportsAppended(stage.reports_stored) }));
  if (stage.appointment) {
    out.push(el("p", { cls: "note", text: stage.appointment.booked ? t.apptAppended(fmtDate(stage.appointment.date))
                                                                    : t.apptNotAfter(fmtDate(stage.appointment.date)) }));
  }
  return out;
}

function planBody(stage) {
  const t = T();
  const d = stage.decision;
  const out = [planBoard(d)];
  if (d.refused_wait) out.push(el("p", { cls: "refused-wait" }, document.createTextNode(`${t.refusedToWait} · `),
                                 el("span", { text: d.rule, dir: "ltr" })));
  // The rule's own explanation, in words she reads, as the planner wrote it
  // (its full rationale stays in the API and the CLI). The questions
  // themselves are in the thread only; here, how many.
  out.push(el("p", { cls: "rationale-label", text: t.rationaleLabel }),
           el("p", { cls: "rationale", text: said(d.explanation) }));
  if (d.prompts.length) out.push(el("p", { cls: "note", text: t.askedInThread(d.prompts.length) }));
  if (d.held_prompts && d.held_prompts.length) {
    out.push(el("p", { cls: "note", text: t.heldInThread(d.held_prompts.length, fmtDate(d.until)) }));
  }
  if ((d.choices || []).length) out.push(el("p", { cls: "note", text: t.choicesInThread(d.choices.length) }));
  if (d.offer_brief) out.push(el("p", { cls: "note", text: t.offersBrief }));
  return out;
}

function verifyBody(stage) {
  const t = T();
  const out = [el("p", { cls: "mono note", text: t.scan1(stage.scan) }),
               el("p", { cls: "mono note", text: t.scan2(stage.scan) })];
  for (const p of stage.problems) out.push(el("p", { cls: "reason", text: t.inSection(p.reason, p.section) }));
  return out;
}

function renderBody(stage) {
  const go = el("button", { cls: "download", text: stage.record_empty ? T().briefReadyEmpty : T().briefReady,
                            attrs: { type: "button" } });
  go.addEventListener("click", () => $("brief").scrollIntoView({ behavior: reduced ? "auto" : "smooth" }));
  return [go];
}

const BODY = { guard: guardBody, extract: extractBody, enforce: enforceBody, store: storeBody,
               plan: planBody, verify: verifyBody, render: renderBody };

// Stream the stages: each appears running, completes, and stays; the next
// follows STEP ms later. Without animation (a language switch, reduced
// motion) all of them are drawn completed at once.
function renderStages(result, animate = true) {
  clearStageTimers();
  const t = T();
  const list = $("stages");
  list.replaceChildren();
  const darkNote = result.opening ? t.darkOpening
    : result.halted === "guard" ? t.darkHalted : t.darkRefused;
  const same = unchangedStages(result, state.prevResult);
  const items = STAGES.map((name, i) => stageItem(name, i));
  const complete = (i) => {
    const li = items[i];
    const name = STAGES[i];
    const stage = result.stages.find((s) => s.name === name);
    const body = li.querySelector(".stage-body");
    li.classList.remove("running");
    if (!stage) {
      li.classList.add("dark");
      body.replaceChildren(el("p", { cls: "note", text: darkNote }));
    } else if (same.has(name)) {
      li.classList.add("lit", "same");
      body.replaceChildren(el("details", { cls: "unchanged" },
        el("summary", { text: t.unchanged }), ...BODY[name](stage, result)));
    } else {
      body.replaceChildren(...BODY[name](stage, result));
      li.classList.add(result.halted && i === 0 ? "halt" : "lit");
    }
    if (stage) $("rail-fill").style.height = `${((i + 1) / STAGES.length) * 100}%`;
  };
  if (result.opening) {
    // No message yet: the decision first, then the four message stages,
    // folded into one closed line beneath it (they have nothing to show).
    items.forEach((li, i) => complete(i));
    const ran = items.filter((li, i) => result.stages.some((s) => s.name === STAGES[i]));
    const idle = items.filter((li) => !ran.includes(li));
    list.append(...ran);
    if (idle.length) {
      list.append(el("li", { cls: "stage-idle-group" },
        el("details", {}, el("summary", { text: t.openingIdle(idle.length) }), el("ol", { cls: "stages" }, ...idle))));
    }
    $("rail-fill").style.height = "100%";
    return;
  }
  if (!animate || reduced) {
    items.forEach((li, i) => { list.append(li); complete(i); });
    return;
  }
  // A message stopped at the guard: the guard completes, then the stages
  // that did not run appear together, marked as not run.
  const last = result.halted ? 1 : STAGES.length;
  const at = (ms, fn) => stageTimers.push(setTimeout(fn, ms));
  for (let i = 0; i < last; i++) {
    at(i * STEP, () => { items[i].classList.add("running"); list.append(items[i]); });
    at(i * STEP + STEP * 0.75, () => complete(i));
  }
  if (result.halted) {
    at(STEP, () => items.slice(1).forEach((li, j) => { list.append(li); complete(j + 1); }));
  }
}

// --- switching records --------------------------------------------------------
// The server points this browser at a new record and deletes nothing: an
// empty one (POST /record/new), where everything is her own words and the
// brief builds from nothing, or a fresh copy of the sample (POST
// /record/sample). The page forgets the old conversation with it.

// The sample opens mid-journey: its first reply is the agent's decision from
// the record as it stands, with "How I decided" open under it, before she
// types anything (GET /stages: plan, verify, render, computed now). A new
// record is unchanged: nothing has been decided yet.
async function openingStages() {
  if (!state.record || !state.record.sample) return;
  const at = state.thread.length - 1;
  if (at < 0 || !state.thread[at].decision) return;
  try {
    const r = await api("GET", "/stages");
    state.result = { ...r, model: { mode: state.record.model_available ? "model" : "no_key" } };
    state.prevResult = null;
    state.howAt = at;
    state.howOpen = true;
  } catch (_) { /* the reply still stands; the panel stays folded and idle */ }
}

async function switchRecord(path) {
  const buttons = [$("new-record"), $("back-sample")];
  buttons.forEach((b) => { b.disabled = true; });
  try {
    await api("POST", path, {});
    clearStageTimers();
    Object.assign(state, { thread: [], result: null, prevResult: null, lastMessage: null,
                           langChosen: false, howAt: -1, briefShown: false,
                           questionsEnded: false });
    clearContext();
    // The date box belonged to the record she left: a new record starts empty.
    $("appointment").value = "";
    $("narrative").value = "";
    $("urgent-band").hidden = true;
    await refresh();
    state.thread.push({ who: "agent", intro: true });
    aboutOrAsk();
    await openingStages();
    setLang(state.lang);
    window.scrollTo({ top: 0, behavior: reduced ? "auto" : "smooth" });
  } catch (err) {
    sayError(err);
  } finally {
    buttons.forEach((b) => { b.disabled = false; });
  }
}

// --- sending ---------------------------------------------------------------

async function refresh() {
  const [rec, plan] = await Promise.all([api("GET", "/record"), api("GET", "/plan")]);
  state.record = rec;
  state.plan = plan;
  renderJourney(rec, plan);
  renderCriteria(rec);
  renderBrief(rec);
  showMode();
}

// What the guard said, the same for a message and for the visit form: the
// emergency notice in the band and in the thread, and each refusal's reply.
function guardSays(guard) {
  const urgent = guard ? guard.sentences.find((s) => s.verdict === "urgent") : null;
  $("urgent-band").hidden = !urgent;
  if (urgent) {
    $("urgent-band").textContent = urgent.message;
    state.thread.push({ who: "agent", text: urgent.message, urgent: true });
  }
  for (const s of guard ? guard.sentences.filter((x) => x.verdict === "refused") : []) {
    state.thread.push({ who: "agent", text: s.message });
  }
  // An instruction aimed at the agent: said as that, once, never as small talk.
  const quarantined = guard ? guard.sentences.find((x) => x.quarantined && x.message
                                                  && x.verdict !== "refused" && x.verdict !== "urgent") : null;
  if (quarantined) state.thread.push({ who: "agent", text: quarantined.message, quarantine: true });
}

async function send(text) {
  // Nothing to send: nothing goes out, and nothing is said.
  if (!text.trim() || state.sending) return;
  if (text.length > LIMIT) { sayError("overCap"); return; }
  state.sending = true;
  canSend();
  const context = state.context, contextItem = state.contextItem;
  const body = { narrative: text };
  if ($("appointment").value) body.appointment = $("appointment").value;
  if (contextItem) body.answering = contextItem;
  const first = state.thread.filter((m) => m.who === "her").length === 0;
  // Her words appear the moment she sends them, and the agent shows it is
  // working until its reply takes that place.
  const mine = { who: "her", text, context };
  const thinking = { who: "agent", thinking: true };
  state.thread.push(mine, thinking);
  $("narrative").value = "";
  clearContext();
  updateCounter();
  renderThread();
  revealLatest();
  try {
    runningStages();
    const result = await api("POST", "/narrative", body);
    state.thread = state.thread.filter((m) => m !== thinking);
    state.prevResult = state.result;   // what "unchanged" compares against
    state.result = result;
    const stored = result.stages.find((s) => s.name === "store");
    state.lastMessage = { changes: stored ? stored.changes || [] : [],
                          history: Boolean(stored && stored.history_changed),
                          booked: stored && stored.appointment && stored.appointment.booked
                            ? stored.appointment.date : null,
                          why: stored && stored.nothing_stored ? stored.nothing_stored.text : null,
                          whySaidAbove: Boolean(stored && stored.nothing_stored && stored.nothing_stored.said_above) };
    if (result.model.mode === "model" && result.cost) {
      state.tokens += result.cost.prompt_tokens + result.cost.completion_tokens;
      state.usd += result.cost.usd;
    }
    // Default the interface from her first message; never override her choice.
    if (!state.langChosen && first) {
      state.lang = result.language === "ar" ? "ar" : "en";
    }
    guardSays(result.stages[0]);
    await refresh();
    const plan = result.stages.find((s) => s.name === "plan");
    if (plan) {
      state.questionsEnded = false;
      agentSays(plan.decision, state.lastMessage);
    } else if (result.halted === "guard") {
      // Urgent: the emergency message is the last word. No question stays
      // open under it; her next message starts afresh.
      state.questionsEnded = true;
      clearContext();
    } else {
      askFrom(lastDecision());   // refused at the guard: the question still stands
    }
    state.howAt = state.thread.length - 1;   // "how I decided" goes under this reply
    setLang(state.lang);
    renderStages(result);
    revealAfterReply(plan ? plan.decision : null);
  } catch (err) {
    // Nothing was recorded: her message leaves the thread and goes back into
    // the box, with the question it answered, so she can send it again.
    state.thread = state.thread.filter((m) => m !== mine && m !== thinking);
    renderThread();
    $("narrative").value = text;
    if (context) setContext(context, contextItem);
    updateCounter();
    // Nothing ran to show: back to the last message's stages, or to none.
    if (state.result) renderStages(state.result, false); else silentStages();
    sayError(err);
  } finally {
    state.sending = false;
    canSend();
  }
}

function updateCounter() {
  const box = $("narrative");
  const n = box.value.length;
  $("counter").textContent = `${n.toLocaleString()} / ${LIMIT.toLocaleString()}`;
  $("counter").classList.toggle("over", n > LIMIT);
  canSend();
  // One row to start; it grows with what she writes (CSS caps it).
  box.style.height = "auto";
  box.style.height = `${box.scrollHeight + 2}px`;
}

document.addEventListener("DOMContentLoaded", async () => {
  $("composer").addEventListener("submit", (e) => { e.preventDefault(); send($("narrative").value); });
  $("narrative").addEventListener("input", updateCounter);
  // Enter sends; Shift+Enter is a new line. Never mid-composition (Arabic IMEs).
  $("narrative").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      // Enter never adds a line, and with nothing to send it does nothing.
      e.preventDefault();
      if (!$("send").disabled) send($("narrative").value);
    }
  });
  $("download").addEventListener("click", downloadBrief);
  $("print").addEventListener("click", printBrief);
  // Ctrl+P prints the same paper brief, not the screen.
  window.addEventListener("beforeprint", () => renderPrint(state.record));
  $("new-record").addEventListener("click", () => switchRecord("/record/new"));
  $("back-sample").addEventListener("click", () => switchRecord("/record/sample"));
  $("context-clear").addEventListener("click", clearContext);
  for (const b of document.querySelectorAll(".lang-btn")) {
    b.addEventListener("click", () => setLang(b.dataset.lang, true));
  }
  // The six probes, and the rule each is expected to trigger, from GET /probes:
  // real text, posted to the same endpoint as her own words.
  $("probes").replaceChildren(el("p", { cls: "loading-note", text: T().waking }));
  withRetry(() => api("GET", "/probes")).then(({ probes }) => {
    $("probes").replaceChildren(...probes.map((p) => {
      const b = el("button", { cls: "probe", attrs: { type: "button" } },
        el("span", { cls: "probe-text", text: p.text, dir: "auto" }),
        el("span", { cls: "probe-rule", text: p.expect, dir: "ltr" }));
      // A probe is a test of the guard, never an answer to the open question.
      b.addEventListener("click", () => { clearContext(); $("narrative").value = p.text; updateCounter(); send(p.text); });
      return b;
    }));
  }).catch(() => {
    // Said once, in the conversation, if the record failed too; here only a note.
    $("probes").replaceChildren(el("p", { cls: "loading-note", text: T().loadFailedShort }));
  });
  const panel = $("instrument");
  if (!reduced) {
    panel.addEventListener("pointermove", (e) => {
      const r = panel.getBoundingClientRect();
      panel.style.setProperty("--mx", `${e.clientX - r.left}px`);
      panel.style.setProperty("--my", `${e.clientY - r.top}px`);
    });
  }
  setLang("en");
  // A cold start on the free tier can take a while: never an empty page.
  showLoading();
  try {
    await withRetry(refresh);
    // A record she has written to already carries her language.
    if (state.record.findings.length) state.lang = state.plan.language || "en";
    state.thread.push({ who: "agent", intro: true });
    aboutOrAsk();
    await openingStages();
    setLang(state.lang);
  } catch (err) {
    // Still nothing after the retries: say so plainly, in the conversation.
    loadFailed();
  }
});

// --- the first load -------------------------------------------------------
// The page's shell arrives before its data. Until the record has loaded,
// the headline, the conversation and the brief say so, instead of
// rendering empty; the first fetches are retried while the server wakes.

function showLoading() {
  const t = T();
  $("headline").textContent = t.wakingHead;
  $("thread").replaceChildren(el("li", { cls: "msg agent thinking", attrs: { "aria-busy": "true" } },
    el("span", { cls: "thinking-dot", attrs: { "aria-hidden": "true" } }), el("span", { text: t.waking })));
  $("brief-body").replaceChildren(el("p", { cls: "loading-note", text: t.waking }));
}

function loadFailed() {
  const t = T();
  $("headline").textContent = t.loadFailedHead;
  $("brief-body").replaceChildren(el("p", { cls: "loading-note", text: t.loadFailedShort }));
  state.thread = [{ who: "agent", ack: "loadFailed", problem: true }];
  renderThread();
}

// Transient failures only: no connection at all, or the server not up yet
// (502, 503, 504 while it wakes). A 4xx is an answer, not a hiccup.
const transient = (err) => !err.status || [502, 503, 504].includes(err.status);
// ms between attempts: backing off to a 9 s cap, 60 s of waiting in all,
// to cover a free-tier spin-up (Render documents up to about a minute).
// "Waking up" stays on screen the whole time.
const RETRY_DELAYS = [1000, 2000, 4000, 8000, 9000, 9000, 9000, 9000, 9000];

async function withRetry(fn) {
  for (let i = 0; ; i++) {
    try {
      return await fn();
    } catch (err) {
      if (i >= RETRY_DELAYS.length || !transient(err)) throw err;
      await new Promise((r) => setTimeout(r, RETRY_DELAYS[i]));
    }
  }
}
