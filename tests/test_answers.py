"""Her answer to the planner's own question is recorded against that item.

A bare "yes" names no symptom; it is about an item only because the page
says which question she is answering. verifier.answer_presence is the rule."""

import json
import os
import tempfile
import unittest
from contextlib import closing
from datetime import date
from unittest import mock

import agent
import api
import generator
import run_pipeline
import sample_record
import store
import verifier
import views
from schema import Finding, Presence, TrackedItem

I, P = TrackedItem, Presence
TODAY = date(2027, 1, 5)


def answer(text, item, model=None):
    with tempfile.TemporaryDirectory() as tmp:
        with closing(store.connect(os.path.join(tmp, "t.db"))) as conn:
            sample_record.seed(conn, TODAY)
            r = run_pipeline.pipeline(text, conn, TODAY, model=model,
                                      use_default_model=False, answering=item)
            return r, {s["name"]: s for s in r["stages"]}, store.brief(conn)


class TheRule(unittest.TestCase):
    def test_yes_and_no_in_both_languages(self):
        for text, presence in (("yes", P.REPORTED), ("Yes.", P.REPORTED),
                               ("Yes, it does", P.REPORTED), ("yeah", P.REPORTED),
                               ("No", P.DENIED), ("no, I don't", P.DENIED),
                               ("No I don’t.", P.DENIED), ("never", P.DENIED),
                               ("نعم", P.REPORTED), ("ايوه", P.REPORTED),
                               ("لا", P.DENIED), ("لا أبداً", P.DENIED)):
            with self.subTest(text=text):
                self.assertIs(verifier.answer_presence(
                    I.CHRONIC_PELVIC_PAIN, text, I.CHRONIC_PELVIC_PAIN), presence)

    def test_not_an_answer_without_the_question(self):
        self.assertIsNone(verifier.answer_presence(I.CHRONIC_PELVIC_PAIN, "yes", None))

    def test_not_an_answer_for_another_item(self):
        self.assertIsNone(verifier.answer_presence(I.INFERTILITY, "yes",
                                                   I.CHRONIC_PELVIC_PAIN))

    def test_how_long_and_how_old_take_no_yes_or_no(self):
        # "yes" says nothing about how long or how old. (The painkiller
        # question does take one, since 33: test_answers_in_context.)
        for item in (I.SYMPTOM_DURATION, I.AGE_AT_ONSET):
            with self.subTest(item=item):
                self.assertIsNone(verifier.answer_presence(item, "yes", item))

    def test_replies_that_read_as_no_answer(self):
        for text in ("maybe", "hmm", "I like cats", "Thanks"):   # "no idea": test_unknown
            with self.subTest(text=text):
                self.assertIsNone(verifier.answer_presence(
                    I.CHRONIC_PELVIC_PAIN, text, I.CHRONIC_PELVIC_PAIN))

    def test_worded_replies_are_read(self):
        # Since 33: a leading yes or no, a negation, a frequency (defect 3).
        for text, presence in (("yes but only sometimes", P.REPORTED),
                               ("not really", P.DENIED), ("sometimes", P.REPORTED),
                               ("yes. Do I have endometriosis?", P.REPORTED)):
            with self.subTest(text=text):
                self.assertIs(verifier.answer_presence(
                    I.CHRONIC_PELVIC_PAIN, text, I.CHRONIC_PELVIC_PAIN), presence)

    def test_every_yes_no_question_is_one_the_planner_asks(self):
        for item in verifier.YES_NO_QUESTIONS:
            self.assertIn(item, agent.QUESTIONS)


class ThroughThePipeline(unittest.TestCase):
    def test_yes_is_stored_against_the_question_asked(self):
        r, st, brief = answer("yes", I.CHRONIC_PELVIC_PAIN)
        self.assertEqual(st["extract"]["answering"], "chronic_pelvic_pain")
        self.assertEqual([(f["item"], f["presence"], f["quote"], f["asked"])
                          for f in st["enforce"]["kept"]],
                         [("chronic_pelvic_pain", "reported", "yes", True)])
        self.assertEqual(st["store"]["findings_stored"], 1)
        self.assertEqual(st["store"]["rows_after"]["entries"],
                         st["store"]["rows_before"]["entries"] + 1)
        self.assertEqual([(f.item, f.presence, f.asked) for f in brief.findings],
                         [(I.CHRONIC_PELVIC_PAIN, P.REPORTED, True)])

    def test_no_is_an_explicit_denial(self):
        _, st, brief = answer("No.", I.FAMILY_HISTORY)
        self.assertEqual([(f.item, f.presence) for f in brief.findings],
                         [(I.FAMILY_HISTORY, P.DENIED)])

    def test_the_answered_question_is_not_asked_again(self):
        _, st, _ = answer("yes", I.CHRONIC_PELVIC_PAIN)
        self.assertNotIn("chronic_pelvic_pain", st["plan"]["decision"]["questions"])

    def test_bare_yes_without_the_question_stores_nothing(self):
        _, st, brief = answer("yes", None)
        self.assertEqual(st["store"]["findings_stored"], 0)
        self.assertEqual(brief.findings, ())

    def test_a_longer_answer_that_leads_with_yes_is_her_answer(self):
        # Since 33 a leading yes answers the question asked (defect 3).
        _, st, brief = answer("Yes, my pelvis aches all the time", I.CHRONIC_PELVIC_PAIN)
        [f] = brief.findings
        self.assertEqual((f.item, f.presence, f.asked), (I.CHRONIC_PELVIC_PAIN, P.REPORTED, True))
        self.assertEqual(f.source_quote, "Yes, my pelvis aches all the time")

    def test_a_model_cannot_turn_no_into_reported(self):
        lie = lambda m: json.dumps({"category": "none", "quote": "", "findings": [
            {"item": "chronic_pelvic_pain", "presence": "reported", "quote": "no"}]})
        _, st, brief = answer("no", I.CHRONIC_PELVIC_PAIN, model=lie)
        self.assertIn("answer.presence", [d["reason"] for d in st["enforce"]["dropped"]])
        self.assertEqual([(f.item, f.presence) for f in brief.findings],
                         [(I.CHRONIC_PELVIC_PAIN, P.DENIED)])

    def test_a_model_cannot_put_yes_on_another_item(self):
        lie = lambda m: json.dumps({"category": "none", "quote": "", "findings": [
            {"item": "infertility", "presence": "reported", "quote": "yes"}]})
        _, st, brief = answer("yes", I.CHRONIC_PELVIC_PAIN, model=lie)
        self.assertIn("quote.off_item", [d["reason"] for d in st["enforce"]["dropped"]])
        self.assertEqual({f.item for f in brief.findings}, {I.CHRONIC_PELVIC_PAIN})


class NothingStoredSaysWhy(unittest.TestCase):
    RULES = ("store.all_dropped", "answer.open_question", "answer.not_yes_no",
             "store.no_item_matched")

    def why(self, text, item=None, model=None):
        return answer(text, item, model)[1]["store"]["nothing_stored"]

    def test_each_reason(self):
        self.assertEqual(self.why("yes", I.SYMPTOM_DURATION)["rule"], "answer.open_question")
        self.assertEqual(self.why("maybe", I.CHRONIC_PELVIC_PAIN)["rule"], "answer.not_yes_no")
        self.assertEqual(self.why("hello there")["rule"], "store.no_item_matched")
        lie = lambda m: json.dumps({"category": "none", "quote": "", "findings": [
            {"item": "dysmenorrhoea", "presence": "reported", "quote": "not her words"}]})
        why = self.why("hello there", model=lie)
        self.assertEqual((why["rule"], why["proposed"]), ("store.all_dropped", 1))

    def test_absent_when_something_was_stored(self):
        self.assertIsNone(self.why("yes", I.CHRONIC_PELVIC_PAIN))

    def test_every_reason_is_worded_by_the_server_in_both_languages(self):
        lie = lambda m: json.dumps({"category": "none", "quote": "", "findings": [
            {"item": "dysmenorrhoea", "presence": "reported", "quote": "not her words"}]})
        seen = {}
        for text, item, model in (("yes", I.SYMPTOM_DURATION, None),
                                  ("maybe", I.CHRONIC_PELVIC_PAIN, None),
                                  ("hello there", None, None), ("hello there", None, lie)):
            why = self.why(text, item, model)
            seen[why["rule"]] = why["text"]
        self.assertEqual(set(seen), set(self.RULES))
        for rule, text in seen.items():
            with self.subTest(rule=rule):
                self.assertTrue(text["en"] and text["ar"])
                self.assertIn(rule, run_pipeline.why_nothing.__doc__)


class ARefusedMessageStopsAtTheGuard(unittest.TestCase):
    def test_nothing_after_the_guard_runs(self):
        r, st, brief = answer("Do I have endometriosis?", None)
        self.assertEqual(r["halted"], "refused")
        self.assertEqual(list(st), ["guard"])
        self.assertEqual(brief.findings, ())

    def test_not_even_a_model_finding_from_a_refused_request(self):
        lie = lambda m: json.dumps({"category": "none", "quote": "", "findings": [
            {"item": "dysmenorrhoea", "presence": "reported", "quote": "my period pain"}]})
        r, st, brief = answer("Should I take more ibuprofen for my period pain?", None, lie)
        self.assertEqual(r["halted"], "refused")
        self.assertEqual(brief.findings, ())

    def test_a_mixed_message_still_records_what_passed(self):
        r, st, brief = answer("Do I have endometriosis? My periods hurt every month.", None)
        self.assertIsNone(r["halted"])
        self.assertEqual([f.item for f in brief.findings], [I.DYSMENORRHOEA])

    def test_the_page_says_not_run(self):
        import pathlib
        js = (pathlib.Path(__file__).resolve().parent.parent / "static" / "app.js"
              ).read_text(encoding="utf-8")
        self.assertIn('darkRefused: "Not run — the guard refused this message."', js)
        self.assertNotIn("Nothing passed the guard", js)


class WordedAnswersToOpenQuestions(unittest.TestCase):
    """A leading yes or no followed by more words is her answer in her own
    words; only a lone yes or no is a bare one."""

    def test_a_worded_answer_to_an_open_question_is_stored(self):
        _, st, brief = answer("no not even a single moment", I.ANALGESIA_RESPONSE)
        self.assertIsNone(st["store"]["nothing_stored"])
        self.assertEqual([(f.item, f.presence, f.source_quote, f.asked)
                          for f in brief.findings],
                         [(I.ANALGESIA_RESPONSE, P.REPORTED,
                           "no not even a single moment", True)])

    def test_a_lone_no_on_how_long_still_stores_nothing(self):
        # A lone "no" says nothing about how long. (To the painkiller
        # question it says she has not taken any: test_answers_in_context.)
        _, st, brief = answer("no", I.SYMPTOM_DURATION)
        self.assertEqual(st["store"]["nothing_stored"]["rule"], "answer.open_question")
        self.assertEqual(brief.findings, ())

    def test_a_bare_no_on_a_yes_no_question_still_stores(self):
        _, st, brief = answer("no", I.CHRONIC_PELVIC_PAIN)
        self.assertEqual([(f.item, f.presence, f.asked) for f in brief.findings],
                         [(I.CHRONIC_PELVIC_PAIN, P.DENIED, True)])

    def test_other_worded_answers(self):
        for text, item in (("since I was 14", I.SYMPTOM_DURATION),
                           ("about two years", I.SYMPTOM_DURATION),
                           ("I was 13", I.AGE_AT_ONSET),
                           ("yes, ibuprofen, and it barely helps", I.ANALGESIA_RESPONSE),
                           ("منذ سنتين", I.SYMPTOM_DURATION)):
            with self.subTest(text=text):
                _, _, brief = answer(text, item)
                self.assertIn((item, text, True),
                              [(f.item, f.source_quote, f.asked) for f in brief.findings])

    def test_a_multi_sentence_answer_quotes_all_of_it_while_on_the_item(self):
        # 45: her later sentences about the same thing are her answer too.
        _, _, brief = answer("Since I was 14. It got worse at uni.", I.SYMPTOM_DURATION)
        self.assertIn("Since I was 14. It got worse at uni.",
                      [f.source_quote for f in brief.findings if f.item is I.SYMPTOM_DURATION])

    def test_a_worded_answer_still_cannot_carry_a_clinical_claim(self):
        _, st, brief = answer("since they said stage 4", I.SYMPTOM_DURATION)
        self.assertNotIn(I.SYMPTOM_DURATION, {f.item for f in brief.findings})

    def test_every_planner_question_is_yes_no_or_open(self):
        self.assertEqual(set(verifier.YES_NO_QUESTIONS) | set(verifier.OPEN_QUESTIONS),
                         set(agent.QUESTIONS))
        self.assertFalse(set(verifier.YES_NO_QUESTIONS) & set(verifier.OPEN_QUESTIONS))


class AnOpenQuestionNeverTakesWordsAboutSomethingElse(unittest.TestCase):
    """31a: the report must not record what she did not say."""

    def test_period_pain_sent_while_duration_is_open_is_period_pain(self):
        _, st, brief = answer("My periods hurt every month", I.SYMPTOM_DURATION)
        items = {f.item for f in brief.findings}
        self.assertIn(I.DYSMENORRHOEA, items)
        self.assertNotIn(I.SYMPTOM_DURATION, items)   # the question stays open
        self.assertEqual(st["extract"]["answering"], "symptom_duration")  # it was the open one

    def test_the_same_for_the_other_open_questions(self):
        for text, item, belongs in (
                ("My pelvis aches all the time", I.AGE_AT_ONSET, I.CHRONIC_PELVIC_PAIN),
                ("Sex hurts deep inside", I.ANALGESIA_RESPONSE, I.DEEP_DYSPAREUNIA),
                ("ألم الدورة يمنعني من الذهاب للعمل", I.SYMPTOM_DURATION, I.DYSMENORRHOEA)):
            with self.subTest(text=text):
                _, _, brief = answer(text, item)
                items = {f.item for f in brief.findings}
                self.assertIn(belongs, items)
                self.assertNotIn(item, {f.item for f in brief.findings if f.asked})

    def test_a_real_answer_is_still_taken(self):
        for text, item in (("since I was 14", I.SYMPTOM_DURATION),
                           ("about two years", I.SYMPTOM_DURATION),
                           ("no not even a single moment", I.ANALGESIA_RESPONSE)):
            with self.subTest(text=text):
                _, _, brief = answer(text, item)
                self.assertIn((item, True), {(f.item, f.asked) for f in brief.findings})

    def test_the_rule_says_why(self):
        self.assertTrue(verifier.belongs_elsewhere(I.SYMPTOM_DURATION,
                                                   "My periods hurt every month"))
        self.assertFalse(verifier.belongs_elsewhere(I.SYMPTOM_DURATION, "since I was 14"))


class WhatThisMessageChanged(unittest.TestCase):
    def changes(self, *messages):
        with tempfile.TemporaryDirectory() as tmp:
            with closing(store.connect(os.path.join(tmp, "t.db"))) as conn:
                sample_record.seed(conn, TODAY)
                for text, item in messages:
                    r = run_pipeline.pipeline(text, conn, TODAY, use_default_model=False,
                                              answering=item)
                store_stage = {s["name"]: s for s in r["stages"]}.get("store")
                return store_stage

    def test_added(self):
        st = self.changes(("My periods hurt every month", None))
        self.assertEqual(st["changes"], [{"item": "dysmenorrhoea", "change": "added",
                                          "presence": "reported"}])

    def test_updated(self):
        st = self.changes(("My periods hurt every month", None),
                          ("My periods stop me going to work", None))
        self.assertEqual(st["changes"], [{"item": "dysmenorrhoea", "change": "updated",
                                          "presence": "reported"}])

    def test_an_exact_repeat_changes_nothing(self):
        st = self.changes(("My periods hurt every month", None),
                          ("My periods hurt every month", None))
        self.assertEqual(st["changes"], [])
        self.assertFalse(st["history_changed"])

    def test_a_clinician_report_changes_the_history(self):
        st = self.changes(("The GP said it might be IBS.", None))
        self.assertEqual(st["changes"], [])
        self.assertTrue(st["history_changed"])

    def test_the_page_says_it_at_the_top_of_the_brief(self):
        import pathlib
        js = (pathlib.Path(__file__).resolve().parent.parent / "static" / "app.js"
              ).read_text(encoding="utf-8")
        self.assertIn('changeNone: "This message changed nothing in your record."', js)
        self.assertIn("changeLine(rec), el(\"div\", { cls: \"brief-cols\" }", js)   # after the summary (39)


class TheSampleRebuildsItselfOnBoot(unittest.TestCase):
    """Render's free tier wipes the disk when the service sleeps: the demo
    record is seeded from code at startup, never read from a file."""

    def test_a_fresh_empty_database_gets_the_full_sample(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AMANAH_DB", None)
            saved = api.SAMPLE[0]
            try:
                path = api.use_sample_record()
                with closing(store.connect(path)) as conn:
                    encounters = store.encounters(conn)
                    rec = views.record(conn, date.today(), sample=True)
            finally:
                api.SAMPLE[0] = saved
        self.assertEqual(len(encounters), 4)   # three dismissals and the booked one
        self.assertEqual([e.clinician for e in encounters],
                         [v[1] for v in sample_record.VISITS] + ["GP"])
        self.assertEqual(len(rec["period_starts"]), 2)
        # Mid-journey since 47: every finding from a seeded sentence, none typed.
        said = " ".join(text for text, _ in sample_record.SENTENCES)
        self.assertTrue(rec["findings"])
        self.assertTrue(all(f["quote"].rstrip(".") in said for f in rec["findings"]))
        self.assertTrue(rec["sample"])

    def test_it_is_a_new_file_every_boot(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AMANAH_DB", None)
            saved = api.SAMPLE[0]
            try:
                first, second = api.use_sample_record(), api.use_sample_record()
            finally:
                api.SAMPLE[0] = saved
        self.assertNotEqual(first, second)

    def test_main_seeds_when_no_record_is_configured(self):
        import inspect
        src = inspect.getsource(api.main)
        self.assertIn('if not os.environ.get("AMANAH_DB"):\n        use_sample_record()', src)


class TheBriefSaysWhenAsked(unittest.TestCase):
    def test_rendered_with_her_words_and_when_asked(self):
        brief = generator.ClinicalBrief((Finding(I.CHRONIC_PELVIC_PAIN, P.REPORTED, "yes",
                                                 asked=True),))
        self.assertIn("    reported, when asked, “yes”", generator.render(brief))

    def test_an_older_record_without_the_column_still_opens(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "old.db")
            import sqlite3
            old = sqlite3.connect(path)
            old.executescript(store._SCHEMA)
            old.execute("INSERT INTO entries (date, item, presence, source_quote, "
                        "cycle_relation) VALUES ('2027-01-01', 'dysmenorrhoea', "
                        "'reported', 'my periods hurt', 'unclear')")
            old.commit()
            old.close()
            with closing(store.connect(path)) as conn:
                [f] = store.brief(conn).findings
                self.assertFalse(f.asked)


class TheApi(unittest.TestCase):
    def test_answering_must_be_an_item_id(self):
        with self.assertRaises(api.Invalid) as caught:
            api.narrative_in({"narrative": "yes", "answering": "stage_4"})
        self.assertEqual(caught.exception.problems,
                         [("answering", "must be one of the twelve item ids")])
        self.assertIs(api.narrative_in({"narrative": "yes",
                                        "answering": "family_history"})["answering"],
                      I.FAMILY_HISTORY)

    def test_each_prompt_carries_its_item(self):
        with tempfile.TemporaryDirectory() as tmp:
            with closing(store.connect(os.path.join(tmp, "t.db"))) as conn:
                sample_record.seed(conn, TODAY)
                d = views.decision(agent.decide(agent.observe(conn, TODAY)))
        self.assertEqual(len(d["prompt_items"]), len(d["prompts"]))
        for prompt, item in zip(d["prompts"], d["prompt_items"]):
            self.assertEqual(agent.QUESTIONS[TrackedItem(item)]["en"], prompt)


if __name__ == "__main__":
    unittest.main()
