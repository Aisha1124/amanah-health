"""The brief as a clinician reads it. Display only: the record keeps every entry.

1. An answer to the planner's question shows that question beside it.
2. Near-duplicate quotes under one item are one entry: the fullest quote,
   and how many times she said it.
3. Items with no answer yet are named together, one line per group; items
   she declined keep their own "not asked" line."""

import os
import pathlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date

import generator
import questions
import store
import verifier
import views
from brief import entries, findings_section
from schema import ClinicalBrief, Finding, Presence, Section, Segment, TrackedItem, Voice

I, P = TrackedItem, Presence
JS = (pathlib.Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(
    encoding="utf-8")


def record(*findings, consent=None):
    tmp = tempfile.TemporaryDirectory()
    conn = store.connect(os.path.join(tmp.name, "t.db"))
    for f in findings:
        store.add_entry(conn, "2027-01-05", f)
    if consent:
        store.set_consent(conn, store.SENSITIVE, consent)
    return tmp, conn


class TheQuestionBesideTheAnswer(unittest.TestCase):
    def test_yes_shows_the_question_it_answered(self):
        tmp, conn = record(Finding(I.CHRONIC_PELVIC_PAIN, P.REPORTED, "yes", asked=True))
        with tmp, closing(conn):
            text = generator.render(store.brief(conn), conn, as_of=date(2027, 1, 5))
            rec = views.record(conn, date(2027, 1, 5))
        self.assertIn("    reported, when asked, “yes”\n"
                      "      in answer to: " + questions.QUESTIONS[I.CHRONIC_PELVIC_PAIN]["en"],
                      text)
        [entry] = rec["brief"][0]["items"][0]["entries"]
        self.assertEqual(entry["question"], questions.QUESTIONS[I.CHRONIC_PELVIC_PAIN]["en"])

    def test_in_the_language_she_answered_in(self):
        [e] = entries([Finding(I.INFERTILITY, P.DENIED, "لا", asked=True)])
        self.assertEqual(e.question, questions.QUESTIONS[I.INFERTILITY]["ar"])

    def test_a_volunteered_quote_has_no_question(self):
        [e] = entries([Finding(I.DYSMENORRHOEA, P.REPORTED, "My periods hurt every month")])
        self.assertIsNone(e.question)

    def test_the_family_question_passes_although_it_names_the_condition(self):
        # "Has anyone in your family had endometriosis?" holds a forbidden word;
        # as the planner's own exact question it renders, and only so.
        brief = ClinicalBrief((Finding(I.FAMILY_HISTORY, P.REPORTED, "yes", asked=True),))
        self.assertIn(questions.QUESTIONS[I.FAMILY_HISTORY]["en"], generator.render(brief))

    def test_only_the_planners_exact_questions_in_that_voice(self):
        def reasons(text, voice):
            return [p.reason for p in verifier.check_brief(
                [Section("findings", ((Segment(text, voice),),))])]
        self.assertEqual(reasons(questions.QUESTIONS[I.FAMILY_HISTORY]["en"], Voice.QUESTION), [])
        for text in ("Do you have endometriosis?", "Has anyone in your family had endometriosis",
                     questions.QUESTIONS[I.FAMILY_HISTORY]["en"] + " Likely."):
            with self.subTest(text=text):
                self.assertEqual(reasons(text, Voice.QUESTION), ["brief.question_unknown"])
        self.assertEqual(reasons(questions.QUESTIONS[I.FAMILY_HISTORY]["en"], Voice.SYSTEM),
                         ["brief.system_claim"])


class NearDuplicatesCollapse(unittest.TestCase):
    QUOTES = ("My periods hurt", "my periods hurt every month.",
              "My periods hurt every month", "My periods hurt every month")

    def test_one_entry_with_the_fullest_quote_and_how_often(self):
        tmp, conn = record(*(Finding(I.DYSMENORRHOEA, P.REPORTED, q) for q in self.QUOTES))
        with tmp, closing(conn):
            text = generator.render(store.brief(conn), conn, as_of=date(2027, 1, 5))
            rows = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
            rec = views.record(conn, date(2027, 1, 5))
        self.assertEqual(rows, 4)   # the record keeps every entry
        self.assertEqual(text.count("“"), 1)   # one quote shown, not four
        self.assertIn("“my periods hurt every month.” (said 4 times)", text)
        [entry] = rec["brief"][0]["items"][0]["entries"]
        self.assertEqual((entry["quote"], entry["times"]), ("my periods hurt every month.", 4))
        self.assertEqual(len(rec["findings"]), 3)   # the raw findings are all still there

    def test_the_reported_pair(self):
        # From a walkthrough: both appeared as separate evidence.
        [e] = entries([Finding(I.DYSMENORRHOEA, P.REPORTED, "having seveior period pain"),
                       Finding(I.DYSMENORRHOEA, P.REPORTED, "i am having seveior period pain")])
        self.assertEqual((e.finding.source_quote, e.times), ("i am having seveior period pain", 2))

    def test_different_words_stay_apart(self):
        said = entries([Finding(I.DYSMENORRHOEA, P.REPORTED, "My periods hurt"),
                        Finding(I.DYSMENORRHOEA, P.REPORTED, "I miss work every month")])
        self.assertEqual(len(said), 2)

    def test_a_denial_never_merges_with_a_report(self):
        said = entries([Finding(I.DEEP_DYSPAREUNIA, P.REPORTED, "sex hurts"),
                        Finding(I.DEEP_DYSPAREUNIA, P.DENIED, "sex hurts sometimes")])
        self.assertEqual([e.finding.presence for e in said], [P.REPORTED, P.DENIED])

    def test_an_answer_never_merges_with_what_she_raised_herself(self):
        said = entries([Finding(I.CHRONIC_PELVIC_PAIN, P.REPORTED, "yes", asked=True),
                        Finding(I.CHRONIC_PELVIC_PAIN, P.REPORTED, "yes it aches all the time")])
        self.assertEqual(len(said), 2)

    def test_words_not_letters(self):
        # "no" is not inside "not really": whole words are compared.
        said = entries([Finding(I.INFERTILITY, P.DENIED, "no", asked=True),
                        Finding(I.INFERTILITY, P.DENIED, "not really", asked=True)])
        self.assertEqual(len(said), 2)


class UnansweredItemsTogether(unittest.TestCase):
    def test_one_line_per_group_naming_them(self):
        text = generator.render(ClinicalBrief((
            Finding(I.DYSMENORRHOEA, P.REPORTED, "My periods hurt every month"),)))
        self.assertEqual(text.count("- Not mentioned yet: "), 3)   # 1.3.1, 1.3.2, supplementary
        self.assertNotIn(": not mentioned\n", text)
        line = next(l for l in text.splitlines() if l.startswith("- Not mentioned yet: Chronic"))
        for item in (I.CHRONIC_PELVIC_PAIN, I.DEEP_DYSPAREUNIA, I.CYCLICAL_GI,
                     I.CYCLICAL_URINARY, I.INFERTILITY):
            self.assertIn(item.label, line)
        self.assertNotIn(I.DYSMENORRHOEA.label, line)

    def test_declined_items_keep_their_own_line(self):
        tmp, conn = record(consent="prefer_not")
        with tmp, closing(conn):
            text = generator.render(store.brief(conn), conn, as_of=date(2027, 1, 5))
            rec = views.record(conn, date(2027, 1, 5))
        self.assertIn("- Deep pain during or after sexual intercourse: not asked.", text)
        line = next(l for l in text.splitlines() if l.startswith("- Not mentioned yet: Chronic"))
        self.assertNotIn(I.DEEP_DYSPAREUNIA.label, line)
        g131 = rec["brief"][0]
        self.assertEqual(g131["not_asked"], ["deep_dyspareunia"])
        self.assertNotIn("deep_dyspareunia", g131["not_mentioned"])

    def test_nothing_answered_nothing_lost(self):
        text = generator.render(ClinicalBrief(()))
        for item in TrackedItem:
            self.assertEqual(text.count(item.label), 1, item)


class ThePageShowsTheServersGrouping(unittest.TestCase):
    def test_rendered_from_rec_brief(self):
        self.assertIn("for (const view of rec.brief)", JS)
        self.assertIn("t.notMentionedGroup(view.not_mentioned.map(named))", JS)
        self.assertIn("t.saidTimes(f.times)", JS)
        self.assertIn("if (f.question)", JS)
        self.assertNotIn("notMentionedItem", JS)


if __name__ == "__main__":
    unittest.main()
