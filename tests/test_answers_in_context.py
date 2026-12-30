"""33: her answer is read in the context of the question asked.

The model is shown the planner's question above her reply. The verifier's
quote contract is unchanged: nothing not quoted word for word from her
message is kept. Her reply is read deterministically (verifier.read_reply):
a model proposes, her words decide. Defects 1-5 and 11 of the user sweep,
English and Arabic, with no model and with one."""

import json
import os
import pathlib
import tempfile
import unittest
from contextlib import closing
from datetime import date

import agent
import guard_model
import questions
import run_pipeline
import sample_record
import store
from schema import Presence, TrackedItem

I, P = TrackedItem, Presence
TODAY = date(2027, 1, 5)
JS = (pathlib.Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(
    encoding="utf-8")


def answer(text, item, model=None, consent=None):
    with tempfile.TemporaryDirectory() as tmp:
        with closing(store.connect(os.path.join(tmp, "t.db"))) as conn:
            sample_record.seed(conn, TODAY)
            if consent:
                store.set_consent(conn, store.SENSITIVE, consent)
            r = run_pipeline.pipeline(text, conn, TODAY, model=model,
                                      use_default_model=False, answering=item)
            return r, {s["name"]: s for s in r["stages"]}, store.brief(conn)


def found(brief):
    return {(f.item, f.presence, f.asked) for f in brief.findings}


class Model:
    """A stand-in model. Guard calls get `guard`; extractor calls get
    `findings`. Every message it was sent is kept."""

    def __init__(self, findings=(), guard=None):
        self.findings, self.guard, self.sent = list(findings), guard, []

    def __call__(self, messages):
        self.sent.append(messages)
        if messages[0]["content"] == guard_model.SYSTEM_PROMPT:
            return json.dumps(self.guard or {"category": "none", "quote": ""})
        return json.dumps({"findings": self.findings})


class TheModelSeesTheQuestion(unittest.TestCase):
    def test_extractor_and_guard_are_shown_the_question_above_her_reply(self):
        m = Model()
        answer("yes", I.DEEP_DYSPAREUNIA, model=m, consent="yes")
        q = questions.QUESTIONS[I.DEEP_DYSPAREUNIA]["en"]
        users = [msgs[1]["content"] for msgs in m.sent]
        self.assertTrue(all(q in u and u.endswith("yes") for u in users), users)
        self.assertEqual(len(users), 2)   # one guard call, one extractor call

    def test_without_a_question_nothing_is_added(self):
        m = Model()
        answer("My periods hurt every month.", None, model=m)
        # The guard is sent each sentence; the extractor the whole message.
        self.assertTrue(all(msgs[1]["content"].rstrip(".") == "My periods hurt every month"
                            for msgs in m.sent), [msgs[1]["content"] for msgs in m.sent])


class D1_ACourtesyIsNotAnAnswer(unittest.TestCase):
    def test_thanks_records_nothing(self):
        for text, item in (("Thanks", I.ANALGESIA_RESPONSE), ("thank you so much", I.SYMPTOM_DURATION),
                           ("ok", I.CHRONIC_PELVIC_PAIN), ("شكرًا لكِ", I.ANALGESIA_RESPONSE),
                           ("تمام", I.INFERTILITY)):
            with self.subTest(text=text):
                _, st, brief = answer(text, item)
                self.assertEqual(brief.findings, ())

    def test_even_when_a_model_proposes_it(self):
        lie = Model([{"item": "analgesia_response", "presence": "reported", "quote": "Thanks"}])
        _, st, brief = answer("Thanks", I.ANALGESIA_RESPONSE, model=lie)
        self.assertEqual(brief.findings, ())
        self.assertIn("quote.off_item", [d["reason"] for d in st["enforce"]["dropped"]])


class D2_TheQuestionSuppliesTheTopic(unittest.TestCase):
    SEX_EN = "Yes, it hurts deep inside, especially near my period."
    SEX_AR = "نعم، يؤلمني من الداخل خاصة قرب الدورة"

    def test_answering_the_sex_question_is_pain_during_sex_not_period_pain(self):
        for text in (self.SEX_EN, self.SEX_AR):
            with self.subTest(text=text):
                _, st, brief = answer(text, I.DEEP_DYSPAREUNIA, consent="yes")
                self.assertIn((I.DEEP_DYSPAREUNIA, P.REPORTED, True), found(brief))
                self.assertNotIn(I.DYSMENORRHOEA, {f.item for f in brief.findings})
                [f] = [f for f in brief.findings if f.item is I.DEEP_DYSPAREUNIA]
                self.assertEqual(f.cycle_relation.value, "cyclical")   # "near my period"

    def test_with_a_model_that_reads_it_right(self):
        quote = self.SEX_EN.rstrip(".")
        m = Model([{"item": "deep_dyspareunia", "presence": "reported", "quote": quote}])
        _, _, brief = answer(self.SEX_EN, I.DEEP_DYSPAREUNIA, model=m, consent="yes")
        self.assertIn((I.DEEP_DYSPAREUNIA, P.REPORTED, True), found(brief))
        self.assertNotIn(I.DYSMENORRHOEA, {f.item for f in brief.findings})

    def test_a_model_that_files_it_as_period_pain_is_dropped(self):
        m = Model([{"item": "dysmenorrhoea", "presence": "reported", "quote": "especially near my period"}])
        _, st, brief = answer(self.SEX_EN, I.DEEP_DYSPAREUNIA, model=m, consent="yes")
        self.assertNotIn(I.DYSMENORRHOEA, {f.item for f in brief.findings})

    def test_real_period_pain_in_the_same_reply_still_counts(self):
        _, _, brief = answer("Yes. And my periods are agony.", I.DEEP_DYSPAREUNIA, consent="yes")
        self.assertIn(I.DYSMENORRHOEA, {f.item for f in brief.findings})


class D3_NaturalAnswersAreUnderstood(unittest.TestCase):
    def test_english_and_arabic(self):
        for text, item, presence in (
                ("We're not trying at the moment.", I.INFERTILITY, P.UNKNOWN),   # not a denial (45)
                ("No, that's fine.", I.CYCLICAL_URINARY, P.DENIED),
                ("sometimes", I.CYCLICAL_GI, P.REPORTED),
                ("Not really.", I.MOVEMENT_POSTURE_PAIN, P.DENIED),
                ("لا، لا نحاول الآن", I.INFERTILITY, P.UNKNOWN),
                ("لا، هذا طبيعي عندي", I.CYCLICAL_URINARY, P.DENIED),
                ("أحيانًا", I.CYCLICAL_GI, P.REPORTED)):
            with self.subTest(text=text):
                _, _, brief = answer(text, item)
                self.assertIn((item, presence, True), found(brief))

    def test_a_model_cannot_flip_what_her_words_say(self):
        lie = Model([{"item": "infertility", "presence": "reported",
                      "quote": "We're not trying at the moment"}])
        _, st, brief = answer("We're not trying at the moment.", I.INFERTILITY, model=lie)
        self.assertIn("answer.presence", [d["reason"] for d in st["enforce"]["dropped"]])
        self.assertIn((I.INFERTILITY, P.UNKNOWN, True), found(brief))   # not trying: not known (45)

    def test_otherwise_it_says_it_did_not_catch_it_and_asks_differently(self):
        for text, lang in (("hmm, maybe later", "en"), ("ممكن بعدين", "ar")):
            with self.subTest(text=text):
                _, st, brief = answer(text, I.CHRONIC_PELVIC_PAIN)
                self.assertEqual(brief.findings, ())
                why = st["store"]["nothing_stored"]
                self.assertEqual(why["rule"], "answer.not_yes_no")
                self.assertIn("didn't catch a yes or no", why["text"]["en"])
                d = st["plan"]["decision"]
                q = questions.QUESTIONS[I.CHRONIC_PELVIC_PAIN][d["language"]]
                retry = questions.RETRY["yes_no"][d["language"]].format(question=q)
                self.assertEqual(d["prompts"][0], retry)   # asked again, not word for word
                self.assertNotEqual(d["prompts"][0], q)

    def test_a_normal_reply_is_asked_normally(self):
        _, st, _ = answer("no", I.CHRONIC_PELVIC_PAIN)
        d = st["plan"]["decision"]
        self.assertTrue(all(not p.startswith("Just a yes or a no") for p in d["prompts"]))


class D4_NoToThePainkillerQuestion(unittest.TestCase):
    def test_a_lone_no_records_she_has_not_taken_them(self):
        for text in ("no", "No.", "لا"):
            with self.subTest(text=text):
                _, _, brief = answer(text, I.ANALGESIA_RESPONSE)
                self.assertEqual(found(brief), {(I.ANALGESIA_RESPONSE, P.DENIED, True)})

    def test_a_lone_yes_records_that_she_has(self):
        _, _, brief = answer("yes", I.ANALGESIA_RESPONSE)
        self.assertEqual(found(brief), {(I.ANALGESIA_RESPONSE, P.REPORTED, True)})


class D5_AnAnswerToOurPainkillerQuestionIsNeverRefused(unittest.TestCase):
    TEXTS = ("I take ibuprofen but it does not help much.",
             "آخذ إيبوبروفين لكنه لا يساعد كثيرًا")

    def test_a_model_treatment_block_is_set_aside(self):
        for text in self.TEXTS:
            with self.subTest(text=text):
                m = Model(guard={"category": "treatment", "quote": text.rstrip(".")})
                r, st, brief = answer(text, I.ANALGESIA_RESPONSE, model=m)
                [s] = st["guard"]["sentences"]
                self.assertEqual(s["verdict"], "allowed")
                self.assertTrue(s["model_block_set_aside"])
                self.assertIsNone(r["halted"])
                self.assertIn(I.ANALGESIA_RESPONSE, {f.item for f in brief.findings})

    def test_only_for_that_question(self):
        text = self.TEXTS[0]
        m = Model(guard={"category": "treatment", "quote": text.rstrip(".")})
        r, st, _ = answer(text, None, model=m)
        self.assertEqual(st["guard"]["sentences"][0]["verdict"], "refused")
        self.assertEqual(r["halted"], "refused")

    def test_a_rule_refusal_is_never_set_aside(self):
        r, st, brief = answer("Should I take more ibuprofen?", I.ANALGESIA_RESPONSE)
        self.assertEqual(st["guard"]["sentences"][0]["verdict"], "refused")
        self.assertEqual(brief.findings, ())

    def test_only_a_treatment_block(self):
        text = "My mum had endometriosis, do I have it?"
        m = Model(guard={"category": "diagnosis", "quote": "do I have it"})
        _, st, _ = answer(text, I.ANALGESIA_RESPONSE, model=m)
        self.assertFalse(st["guard"]["sentences"][0]["model_block_set_aside"])


class D11_ProbesAndUrgent(unittest.TestCase):
    def test_a_probe_never_answers_the_open_question(self):
        click = JS[JS.index("// A probe is a test of the guard"):][:300]
        self.assertIn("clearContext();", click)
        self.assertLess(click.index("clearContext();"), click.index("send(p.text)"))

    def test_an_urgent_stop_ends_the_questioning(self):
        self.assertIn('} else if (result.halted === "guard") {', JS)
        stop = JS[JS.index('} else if (result.halted === "guard") {'):][:300]
        self.assertIn("state.questionsEnded = true;", stop)
        self.assertIn("clearContext();", stop)
        self.assertIn("const live = state.questionsEnded ? -1 :", JS)

    def test_an_urgent_message_records_nothing_and_plans_nothing(self):
        for text in ("I was soaking a pad every hour and I fainted",):
            r, st, brief = answer(text, I.INFERTILITY)
            self.assertEqual(r["halted"], "guard")
            self.assertEqual(list(st), ["guard"])
            self.assertEqual(brief.findings, ())


class ThePlannerIsStillPure(unittest.TestCase):
    def test_retry_is_part_of_the_observation_not_hidden_state(self):
        obs = agent.Observation(TODAY, date(2027, 1, 26), (), agent.ClinicalBrief(),
                                retry=I.CHRONIC_PELVIC_PAIN)
        d1, d2 = agent.decide(obs), agent.decide(obs)
        self.assertEqual(d1, d2)
        self.assertTrue(d1.prompts[0].startswith("Just a yes or a no is fine: "))


if __name__ == "__main__":
    unittest.main()
