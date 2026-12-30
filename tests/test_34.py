"""34: a new record asks straight away and takes the appointment date from
her words; the date box is cleared when the record changes; the brief is
scrolled to once, not on every message; an answer is stored once."""

import os
import pathlib
import tempfile
import unittest
from contextlib import closing
from datetime import date

import run_pipeline
import store
from schema import Presence, TrackedItem

I, P = TrackedItem, Presence
TODAY = date(2027, 1, 5)
JS = (pathlib.Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(
    encoding="utf-8")


def run(text, answering=None, conn=None):
    own = conn is None
    tmp = tempfile.TemporaryDirectory() if own else None
    conn = conn or store.connect(os.path.join(tmp.name, "t.db"))
    try:
        r = run_pipeline.pipeline(text, conn, TODAY, use_default_model=False,
                                  answering=answering)
        st = {s["name"]: s for s in r["stages"]}
        return st, store.brief(conn), store.next_appointment(conn, TODAY)
    finally:
        if own:
            conn.close()
            tmp.cleanup()


class D6_ANewRecordAsksStraightAway(unittest.TestCase):
    def test_it_asks_a_question_and_for_the_date(self):
        st, _, _ = run("My periods hurt every month.")
        d = st["plan"]["decision"]
        self.assertEqual((d["action"], d["rule"]), ("ASK_NOW", "ask.no_appointment"))
        self.assertTrue(d["prompts"])
        self.assertTrue(d["needs_appointment"])
        self.assertIn("When you know the date", d["explanation"]["en"])

    def test_the_page_asks_for_the_date_under_the_question(self):
        self.assertIn('if (d.needs_appointment && live) li.append(el("p", { cls: "hint appt-hint", text: t.apptHint }));', JS)


class D6_TheDateFromHerWords(unittest.TestCase):
    def test_booked_from_a_sentence_about_an_appointment(self):
        for text, when in (
                ("My next appointment is with my GP on 20 January.", date(2027, 1, 20)),
                ("I'm seeing the gynaecologist on the 3rd of February 2027.", date(2027, 2, 3)),
                ("Appointment booked for 25/01.", date(2027, 1, 25)),
                ("My GP appointment is January 28th.", date(2027, 1, 28)),
                ("موعدي مع الطبيبة في ٢٠ يناير", date(2027, 1, 20)),
                ("عندي موعد في العيادة 15 فبراير", date(2027, 2, 15))):
            with self.subTest(text=text):
                st, _, booked = run(text)
                self.assertEqual(booked, when)
                self.assertEqual(st["store"]["appointment"],
                                 {"date": when.isoformat(), "booked": True, "from_words": True})
                self.assertFalse(st["plan"]["decision"]["needs_appointment"])

    def test_without_a_year_the_next_one(self):
        _, _, booked = run("My appointment is on 2 January.")   # today is 5 January 2027
        self.assertEqual(booked, date(2028, 1, 2))

    def test_never_from_a_sentence_that_is_not_about_an_appointment(self):
        for text in ("My period started on 3 January.", "It got worse around 20 January.",
                     "بدأت دورتي في ٣ يناير"):
            with self.subTest(text=text):
                _, _, booked = run(text)
                self.assertIsNone(booked)

    def test_a_booking_is_said_as_a_booking_and_is_not_nothing(self):
        st, _, _ = run("My next appointment is on 20 January.")
        self.assertIsNone(st["store"]["nothing_stored"])
        self.assertFalse(st["store"]["history_changed"])
        self.assertIn("changeBooked: (d) => `appointment booked for ${d}`", JS)


class D7_TheDateBoxIsClearedWhenTheRecordChanges(unittest.TestCase):
    def test_cleared_on_switching_record(self):
        switch = JS[JS.index("async function switchRecord(path)"):JS.index("// --- sending")]
        self.assertIn('$("appointment").value = "";', switch)


class D10_TheBriefIsScrolledToOnce(unittest.TestCase):
    def test_once_then_the_conversation_stays_in_view(self):
        reveal = JS[JS.index("function revealAfterReply(d)"):][:500]
        self.assertIn("if (nothingToAsk(d) && !state.briefShown) {", reveal)
        self.assertIn("state.briefShown = true;", reveal)
        self.assertIn("revealLatest();", reveal)
        switch = JS[JS.index("async function switchRecord(path)"):JS.index("// --- sending")]
        self.assertIn("briefShown: false", switch)   # a new record may show it again


class AnAnswerIsStoredOnce(unittest.TestCase):
    def test_a_painkiller_answer_the_rules_also_match(self):
        for text in ("I take ibuprofen but it does not help much.",
                     "Ibuprofen takes the edge off but doesn't really help.",
                     "آخذ إيبوبروفين لكنه لا يساعد كثيرًا"):
            with self.subTest(text=text):
                st, brief, _ = run(text, I.ANALGESIA_RESPONSE)
                mine = [f for f in brief.findings if f.item is I.ANALGESIA_RESPONSE]
                self.assertEqual([(f.presence, f.asked) for f in mine], [(P.REPORTED, True)])

    def test_the_rule_finding_is_dropped_as_a_duplicate(self):
        st, _, _ = run("I take ibuprofen but it does not help much.", I.ANALGESIA_RESPONSE)
        self.assertIn("answer.duplicate", [d["reason"] for d in st["enforce"]["dropped"]])

    def test_other_items_in_the_same_reply_are_kept(self):
        st, brief, _ = run("Yes. My periods are agony.", I.CHRONIC_PELVIC_PAIN)
        self.assertEqual({f.item for f in brief.findings},
                         {I.CHRONIC_PELVIC_PAIN, I.DYSMENORRHOEA})

    def test_without_a_question_nothing_is_merged(self):
        _, brief, _ = run("I take ibuprofen but it does not help much.")
        self.assertEqual([f.asked for f in brief.findings
                          if f.item is I.ANALGESIA_RESPONSE], [False])


if __name__ == "__main__":
    unittest.main()
