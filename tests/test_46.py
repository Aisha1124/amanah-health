"""46: no false denials.

A denial needs an unambiguous no that answers the question asked. A
negative word elsewhere is not one; negation belongs to its own clause; a
reply never denies an item it was not answering; and when her words are not
a clear yes or no, nothing is recorded and the question is asked again.
A false denial is far worse than an unanswered item."""

import json
import os
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta

import run_pipeline
import store
import verifier
from schema import Presence as P, TrackedItem as I

TODAY = date(2027, 1, 5)


def run(text, answering=None, model=None):
    with tempfile.TemporaryDirectory() as tmp, \
            closing(store.connect(os.path.join(tmp, "t.db"))) as conn:
        store.add_encounter(conn, TODAY + timedelta(days=21), "GP", "", "")
        r = run_pipeline.pipeline(text, conn, TODAY, model=model, use_default_model=False,
                                  answering=answering)
        return {s["name"]: s for s in r["stages"]}, store.brief(conn).findings


def denials(findings, but=None):
    return [(f.item, f.source_quote) for f in findings
            if f.presence is P.DENIED and f.item is not but]


def proposing(*findings):
    """A stand-in model that proposes exactly these findings, quoting her."""
    def model(messages):
        return json.dumps({"category": "none", "quote": "", "findings": [
            {"item": item, "presence": presence, "quote": quote, "cycle_relation": "unclear"}
            for item, presence, quote in findings]})
    return model


YES_NO = verifier.YES_NO_QUESTIONS


class NotReallyAroundMyPeriod(unittest.TestCase):
    TEXTS = ("Not really, it's mostly just around my period.",
             "ليس حقًا، إنه غالبًا حول موعد الدورة فقط.")

    def test_it_says_no_to_the_pelvic_question_and_denies_nothing_else(self):
        for text in self.TEXTS:
            with self.subTest(text=text):
                _, found = run(text, I.CHRONIC_PELVIC_PAIN)
                self.assertEqual(denials(found, but=I.CHRONIC_PELVIC_PAIN), [])
                self.assertNotIn(I.DYSMENORRHOEA, {f.item for f in found
                                                   if f.presence is P.DENIED})

    def test_even_when_a_model_proposes_the_period_pain_denial(self):
        text = self.TEXTS[0]
        st, found = run(text, I.CHRONIC_PELVIC_PAIN, model=proposing(
            ("dysmenorrhoea", "denied", "Not really, it's mostly just around my period")))
        self.assertEqual(denials(found, but=I.CHRONIC_PELVIC_PAIN), [])
        self.assertIn("denial.not_her_answer", [d["reason"] for d in st["enforce"]["dropped"]])

    def test_and_as_a_message_with_no_question(self):
        for text in self.TEXTS:
            with self.subTest(text=text):
                _, found = run(text, model=proposing(
                    ("dysmenorrhoea", "denied", text.rstrip("."))))
                self.assertEqual(denials(found), [])


class TryingWithNoLuck(unittest.TestCase):
    TEXTS = ("We've been trying for about a year with no luck.", "نحاول منذ سنة بدون نتيجة.")

    def test_it_reports_difficulty_and_answers_nothing_about_duration(self):
        for text in self.TEXTS:
            with self.subTest(text=text):
                _, found = run(text, I.INFERTILITY)
                self.assertEqual(denials(found), [])
                self.assertIn((I.INFERTILITY, P.REPORTED, True),
                              {(f.item, f.presence, f.asked) for f in found})
                self.assertNotIn(I.SYMPTOM_DURATION, {f.item for f in found})

    def test_even_when_a_model_proposes_both_denials(self):
        text = self.TEXTS[0]
        st, found = run(text, I.INFERTILITY, model=proposing(
            ("infertility", "denied", text), ("symptom_duration", "denied", text.rstrip(".")),
            ("symptom_duration", "reported", "trying for about a year")))
        self.assertEqual(denials(found), [])
        self.assertNotIn(I.SYMPTOM_DURATION, {f.item for f in found})


class SometimesButNotEveryMonth(unittest.TestCase):
    def test_to_any_yes_no_question_it_is_not_a_denial(self):
        for text in ("Sometimes, but not every month.", "أحيانًا، لكن ليس كل شهر."):
            for item in YES_NO:
                with self.subTest(text=text, item=item):
                    _, found = run(text, item)
                    self.assertEqual(denials(found), [])


class APlainNoIsStillADenial(unittest.TestCase):
    def test_plain_no(self):
        for text in ("No.", "no", "Nope.", "No, never.", "لا", "لا، أبدًا"):
            for item in YES_NO:
                with self.subTest(text=text, item=item):
                    _, found = run(text, item)
                    self.assertEqual([(f.item, f.presence, f.asked) for f in found],
                                     [(item, P.DENIED, True)])

    def test_a_no_at_the_head_of_her_answer(self):
        for text, item in (("Not really.", I.MOVEMENT_POSTURE_PAIN),
                           ("No, only during my period.", I.CHRONIC_PELVIC_PAIN),
                           ("I don't, no.", I.DEEP_DYSPAREUNIA)):
            with self.subTest(text=text):
                _, found = run(text, item)
                self.assertIn((item, P.DENIED), {(f.item, f.presence) for f in found})


class UnclearIsNotADenial(unittest.TestCase):
    def test_nothing_is_recorded_and_it_asks_again(self):
        for text, item in (("It's complicated, not like before.", I.CYCLICAL_URINARY),
                           ("No idea, maybe.", I.FAMILY_HISTORY),
                           ("I'm not sure, possibly.", I.DEEP_DYSPAREUNIA)):
            with self.subTest(text=text):
                st, found = run(text, item)
                self.assertEqual(denials(found), [])
                self.assertEqual(st["store"]["nothing_stored"]["rule"], "answer.not_yes_no")

    def test_a_negative_word_elsewhere_is_not_a_no(self):
        for text, item in (("I can't go to work on the first day.", I.DYSMENORRHOEA),
                           ("It never really goes away.", I.CHRONIC_PELVIC_PAIN)):
            with self.subTest(text=text):
                _, found = run(text, item)
                self.assertEqual(denials(found), [])


class NegationIsScopedToItsClause(unittest.TestCase):
    def test_a_free_message_denies_only_what_its_negation_governs(self):
        _, found = run("No pain during sex, but the cramps are unbearable and I cannot go to work")
        self.assertEqual({(f.item, f.presence) for f in found},
                         {(I.DEEP_DYSPAREUNIA, P.DENIED), (I.DYSMENORRHOEA, P.REPORTED)})

    def test_a_proposed_denial_whose_negation_is_in_another_clause_is_dropped(self):
        text = "Not really, my period pain is the worst part."
        st, found = run(text, model=proposing(("dysmenorrhoea", "denied", text.rstrip("."))))
        self.assertEqual(denials(found), [])
        self.assertIn("denial.negation_elsewhere", [d["reason"] for d in st["enforce"]["dropped"]])


class EveryAnswerCarriesItsQuestion(unittest.TestCase):
    def test_when_asked_and_the_question(self):
        import brief as B
        for text, item in (("My aunt has it I think.", I.FAMILY_HISTORY),
                           ("Sitting for long makes it worse.", I.MOVEMENT_POSTURE_PAIN)):
            with self.subTest(text=text):
                _, found = run(text, item)
                [f] = [f for f in found if f.item is item]
                self.assertTrue(f.asked)
                self.assertIsNotNone(B.question_for(f))


if __name__ == "__main__":
    unittest.main()
