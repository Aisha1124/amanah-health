"""36: when her words answer the open question, the question wins.

A duration answer often names the symptom ("since my period start 14 year
age"). The 31a guard rejected it for that, filed it as period pain and asked
again. Now a real duration or age answers "how long" and "how old" even when
a symptom is named; a frequency ("every month") still does not."""

import json
import os
import tempfile
import unittest
from contextlib import closing
from datetime import date

import run_pipeline
import store
from schema import Presence, TrackedItem

I, P = TrackedItem, Presence
TODAY = date(2027, 1, 5)


def run(text, answering=None, model=None):
    with tempfile.TemporaryDirectory() as tmp:
        with closing(store.connect(os.path.join(tmp, "t.db"))) as conn:
            store.add_encounter(conn, date(2027, 1, 26), "GP", "", "")
            r = run_pipeline.pipeline(text, conn, TODAY, model=model,
                                      use_default_model=False, answering=answering)
            st = {s["name"]: s for s in r["stages"]}
            return st, store.brief(conn)


def items(brief):
    return {(f.item, f.asked) for f in brief.findings}


class TheDurationQuestionWins(unittest.TestCase):
    def test_a_duration_that_names_the_period_is_duration(self):
        for text in ("since my period start 14 year age",
                     "Since my periods started, about 10 years.",
                     "من وقت ما بدأت الدورة وعمري 14 سنة",
                     "منذ أول دورة، من عشر سنوات"):
            with self.subTest(text=text):
                st, brief = run(text, I.SYMPTOM_DURATION)
                self.assertEqual(items(brief), {(I.SYMPTOM_DURATION, True)})
                self.assertNotIn(I.DYSMENORRHOEA, {f.item for f in brief.findings})
                self.assertNotIn("symptom_duration", st["plan"]["decision"]["questions"])

    def test_the_period_finding_is_dropped_as_the_question_winning(self):
        st, _ = run("since my period start 14 year age", I.SYMPTOM_DURATION)
        self.assertIn("answer.question_wins", [d["reason"] for d in st["enforce"]["dropped"]])

    def test_even_when_a_model_proposes_period_pain(self):
        quote = "since my period start 14 year age"
        m = lambda msgs: json.dumps({"category": "none", "quote": "", "findings": [
            {"item": "dysmenorrhoea", "presence": "reported", "quote": quote}]})
        _, brief = run(quote, I.SYMPTOM_DURATION, model=m)
        self.assertEqual(items(brief), {(I.SYMPTOM_DURATION, True)})

    def test_the_same_for_age_at_onset(self):
        for text in ("When my periods started, I was 13.", "لما بدأت دورتي كان عمري 13"):
            with self.subTest(text=text):
                _, brief = run(text, I.AGE_AT_ONSET)
                self.assertIn((I.AGE_AT_ONSET, True), items(brief))
                self.assertNotIn(I.DYSMENORRHOEA, {f.item for f in brief.findings})


class StillAsBefore(unittest.TestCase):
    def test_since_i_was_14_still_works(self):
        for text in ("since I was 14", "منذ كان عمري 14"):
            with self.subTest(text=text):
                _, brief = run(text, I.SYMPTOM_DURATION)
                self.assertIn((I.SYMPTOM_DURATION, True), items(brief))

    def test_period_pain_with_no_question_open_is_period_pain(self):
        for text in ("my periods hurt every month", "دورتي تؤلمني كل شهر"):
            with self.subTest(text=text):
                _, brief = run(text)
                self.assertIn((I.DYSMENORRHOEA, False), items(brief))
                self.assertNotIn(I.SYMPTOM_DURATION, {f.item for f in brief.findings})

    def test_every_month_is_a_frequency_not_a_duration(self):
        # 31a still holds: with the duration question open, this is period pain.
        _, brief = run("My periods hurt every month", I.SYMPTOM_DURATION)
        self.assertIn(I.DYSMENORRHOEA, {f.item for f in brief.findings})
        self.assertNotIn(I.SYMPTOM_DURATION, {f.item for f in brief.findings})

    def test_pain_described_alongside_a_duration_keeps_both(self):
        _, brief = run("Since I was 14, and my periods are agony.", I.SYMPTOM_DURATION)
        self.assertLessEqual({(I.SYMPTOM_DURATION, True), (I.DYSMENORRHOEA, False)}, items(brief))

    def test_thanks_is_still_not_an_answer(self):
        for text, item in (("Thanks", I.SYMPTOM_DURATION), ("شكرًا", I.SYMPTOM_DURATION),
                           ("Thanks", I.ANALGESIA_RESPONSE)):
            with self.subTest(text=text, item=item):
                _, brief = run(text, item)
                self.assertEqual(brief.findings, ())

    def test_a_painkiller_no_about_her_periods_is_about_her_periods(self):
        _, brief = run("No, but my periods are agony.", I.ANALGESIA_RESPONSE)
        self.assertIn(I.DYSMENORRHOEA, {f.item for f in brief.findings})
        self.assertNotIn(I.ANALGESIA_RESPONSE, {f.item for f in brief.findings})


if __name__ == "__main__":
    unittest.main()
