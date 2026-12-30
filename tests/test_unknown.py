"""She does not know. "No idea" is her answer, not silence and not a denial.

UNKNOWN comes only from her whole reply to the planner's own question. The
brief says "she does not know", never "not mentioned", and the planner does
not ask again. Matters most for family history."""

import json
import os
import pathlib
import tempfile
import unittest
from contextlib import closing
from datetime import date

import agent
import generator
import run_pipeline
import sample_record
import store
import verifier
import views
from brief import overall
from schema import ClinicalBrief, Finding, Presence, TrackedItem

I, P = TrackedItem, Presence
TODAY = date(2027, 1, 5)
ROOT = pathlib.Path(__file__).resolve().parent.parent


def answer(text, item, model=None):
    with tempfile.TemporaryDirectory() as tmp:
        with closing(store.connect(os.path.join(tmp, "t.db"))) as conn:
            sample_record.seed(conn, TODAY)
            r = run_pipeline.pipeline(text, conn, TODAY, model=model,
                                      use_default_model=False, answering=item)
            stages = {s["name"]: s for s in r["stages"]}
            text_brief = generator.render(store.brief(conn), conn, as_of=TODAY)
            return stages, store.brief(conn), text_brief, views.record(conn, TODAY)


class TheRule(unittest.TestCase):
    def test_english_and_arabic(self):
        for text in ("No idea", "no idea.", "I don't know", "I don’t know", "not sure",
                     "dunno", "I'm not sure", "I have no idea",
                     "لا أعرف", "ما أعرف", "ما أدري", "مدري", "مش عارفة", "لا أدري"):
            with self.subTest(text=text):
                self.assertIs(verifier.answer_presence(I.FAMILY_HISTORY, text, I.FAMILY_HISTORY),
                              P.UNKNOWN)

    def test_no_idea_is_never_no(self):
        self.assertIs(verifier.answer_presence(I.INFERTILITY, "no idea", I.INFERTILITY), P.UNKNOWN)
        self.assertIs(verifier.answer_presence(I.INFERTILITY, "no", I.INFERTILITY), P.DENIED)

    def test_on_open_questions_too(self):
        for item in verifier.OPEN_QUESTIONS:
            with self.subTest(item=item):
                self.assertIs(verifier.answer_presence(item, "I don't know", item), P.UNKNOWN)

    def test_only_as_an_answer_and_only_whole(self):
        self.assertIsNone(verifier.answer_presence(I.FAMILY_HISTORY, "I don't know", None))
        self.assertIsNot(verifier.answer_presence(
            I.FAMILY_HISTORY, "I don't know, my mum might have", I.FAMILY_HISTORY), P.UNKNOWN)


class ThroughThePipeline(unittest.TestCase):
    def test_family_history_she_does_not_know_in_english(self):
        st, brief, text, rec = answer("No idea", I.FAMILY_HISTORY)
        self.assertEqual([(f.item, f.presence, f.source_quote, f.asked) for f in brief.findings],
                         [(I.FAMILY_HISTORY, P.UNKNOWN, "No idea", True)])
        self.assertIn("- Family history:\n    she does not know, when asked, “No idea”", text)
        self.assertIn("NICE NG73 1.3.2 [2024], family history: she does not know.", text)
        self.assertNotIn("Family history: not mentioned", text)
        self.assertNotRegex(text, r"Not mentioned yet: [^\n]*Family history")
        self.assertEqual(rec["tally"]["1.3.2"], "unknown")

    def test_family_history_she_does_not_know_in_arabic(self):
        st, brief, text, rec = answer("لا أعرف", I.FAMILY_HISTORY)
        [f] = brief.findings
        self.assertEqual((f.presence, f.source_quote), (P.UNKNOWN, "لا أعرف"))
        self.assertIn("she does not know, when asked, “لا أعرف”", text)
        entry = rec["brief"][1]["items"][0]["entries"][0]
        self.assertEqual(entry["presence"], "unknown")
        self.assertIn("عائلت", entry["question"])   # asked in her language

    def test_counted_apart_in_the_1_3_1_line(self):
        _, _, text, rec = answer("I don't know", I.INFERTILITY)
        self.assertIn("NICE NG73 1.3.1 items: 0 of 6 reported, 0 denied, 5 not mentioned, "
                      "1 she does not know. A count of what she said, not an assessment.", text)
        self.assertEqual(rec["tally"]["1.3.1"]["unknown"], 1)
        self.assertEqual(rec["tally"]["1.3.1"]["of"], 6)

    def test_the_planner_does_not_ask_again(self):
        st, *_ = answer("No idea", I.FAMILY_HISTORY)
        self.assertNotIn("family_history", st["plan"]["decision"]["questions"])

    def test_a_model_cannot_claim_unknown_unasked(self):
        lie = lambda m: json.dumps({"category": "none", "quote": "", "findings": [
            {"item": "family_history", "presence": "unknown", "quote": "My periods hurt"}]})
        st, brief, *_ = answer("My periods hurt every month.", None, model=lie)
        self.assertIn("presence.unknown_unasked", [d["reason"] for d in st["enforce"]["dropped"]])
        self.assertNotIn(P.UNKNOWN, {f.presence for f in brief.findings})

    def test_a_model_cannot_turn_no_idea_into_no(self):
        lie = lambda m: json.dumps({"category": "none", "quote": "", "findings": [
            {"item": "family_history", "presence": "denied", "quote": "No idea"}]})
        st, brief, *_ = answer("No idea", I.FAMILY_HISTORY, model=lie)
        # Since 46 a denial that is not her clear no is dropped before the
        # presence check, by name: denial.not_her_answer.
        self.assertIn("denial.not_her_answer", [d["reason"] for d in st["enforce"]["dropped"]])
        self.assertEqual([f.presence for f in brief.findings], [P.UNKNOWN])


class HerWordsStillWin(unittest.TestCase):
    def test_a_later_report_outranks_not_knowing(self):
        brief = ClinicalBrief((Finding(I.FAMILY_HISTORY, P.UNKNOWN, "no idea", asked=True),
                               Finding(I.FAMILY_HISTORY, P.REPORTED, "my aunt had endometriosis")))
        self.assertIs(overall(brief, I.FAMILY_HISTORY), P.REPORTED)

    def test_unknown_is_an_answer_never_a_gap(self):
        brief = ClinicalBrief((Finding(I.FAMILY_HISTORY, P.UNKNOWN, "no idea", asked=True),))
        obs = agent.Observation(TODAY, date(2027, 1, 26), (), brief)
        self.assertNotIn(I.FAMILY_HISTORY, agent.gap(obs))


class ThePage(unittest.TestCase):
    def test_wording_in_both_languages(self):
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('unknown: "she does not know"', js)
        self.assertIn('unknown: "لا تعرف"', js)


if __name__ == "__main__":
    unittest.main()
