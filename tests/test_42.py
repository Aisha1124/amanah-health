"""42: the agent asks about past appointments.

After the symptom questions: "Have you seen a doctor about this before?"
Yes opens one visit at a time (roughly when, who, what she raised, what
she was told, examined, imaged, referred), each an appointment in her
history, in her words. No is stored as her no. A skip shows as not asked."""

import json
import os
import pathlib
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import closing
from datetime import date, timedelta
from unittest import mock

import agent
import api
import generator
import sample_record
import store
from agent import Action, Observation, decide
from schema import ClinicalBrief

ROOT = pathlib.Path(__file__).resolve().parent.parent
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
TODAY = date(2027, 1, 5)


def obs(**kw):
    base = dict(today=TODAY, appointment=TODAY + timedelta(days=21),
                period_starts=(), record=ClinicalBrief())
    return Observation(**{**base, **kw})


class ThePlanner(unittest.TestCase):
    def test_offered_until_she_answers(self):
        self.assertIn("past_visits", decide(obs()).choices)

    def test_after_the_permission_for_more_symptom_questions_and_before_the_preference(self):
        self.assertEqual(agent.past_visits(obs(), ("sensitive_questions", "female_clinician")),
                         ("sensitive_questions", "past_visits", "female_clinician"))
        self.assertEqual(agent.past_visits(obs(), ("female_clinician",)),
                         ("past_visits", "female_clinician"))

    def test_also_once_the_questions_are_done(self):
        # The brief is due tomorrow: no questions, but the visits are still asked.
        d = decide(obs(appointment=TODAY + timedelta(days=1)))
        self.assertIs(d.action, Action.BRIEF)
        self.assertEqual(d.choices, ("past_visits",))

    def test_yes_opens_one_visit_at_a_time(self):
        self.assertIn("past_visit", decide(obs(past_visits="yes")).choices)
        self.assertNotIn("past_visits", decide(obs(past_visits="yes")).choices)

    def test_no_skip_and_done_end_it(self):
        for answer in ("no", "skipped", "done"):
            with self.subTest(answer=answer):
                choices = decide(obs(past_visits=answer)).choices
                self.assertNotIn("past_visits", choices)
                self.assertNotIn("past_visit", choices)

    def test_the_question_says_what_it_will_ask(self):
        self.assertIn("what you were told, in your own words", agent.CHOICES["past_visits"]["en"])
        self.assertEqual([v for v, _ in agent.CHOICES["past_visits"]["options"]],
                         ["yes", "no", "skipped"])


class Record(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.connect(os.path.join(self.tmp.name, "t.db"))

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def render(self):
        return generator.render(store.brief(self.conn), self.conn, as_of=TODAY)


class TheStore(Record):
    def test_her_answer_is_appended(self):
        store.set_consent(self.conn, store.PAST_VISITS, "yes")
        store.set_consent(self.conn, store.PAST_VISITS, "done")
        self.assertEqual(store.consent(self.conn, store.PAST_VISITS), "done")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("DELETE FROM consents")
        for topic, choice in ((store.PAST_VISITS, "maybe"), (store.SENSITIVE, "done"),
                              ("other", "yes")):
            with self.subTest(topic=topic, choice=choice), self.assertRaises(ValueError):
                store.set_consent(self.conn, topic, choice)

    def test_roughly_when_is_kept_as_a_month(self):
        store.add_encounter(self.conn, "2026-03", "GP", "period pain", "told it was normal",
                            examined=False)
        [e] = store.encounters(self.conn, TODAY)
        self.assertEqual(e.date, "2026-03")                     # no day filled in
        self.assertIn("since Mar 2026", store.dismissal_counts(self.conn, TODAY))
        self.assertIsNone(store.next_appointment(self.conn, TODAY))


class TheBrief(Record):
    def test_her_words_are_quoted_in_the_history(self):
        store.add_encounter(self.conn, "2026-03", "GP (Dr A)", "periods that stop me working",
                            "told it was normal", examined=False, imaging=False, referred=False)
        text = self.render()
        self.assertIn("2026-03, she raised “periods that stop me working”; "
                      "GP (Dr A): “told it was normal”", text)

    def test_a_skip_shows_as_not_asked(self):
        store.set_consent(self.conn, store.PAST_VISITS, "skipped")
        self.assertIn("Past appointments: not asked (she chose to skip this question).",
                      self.render())

    def test_a_no_is_stored_as_her_no(self):
        store.set_consent(self.conn, store.PAST_VISITS, "no")
        self.assertIn("Past appointments: she said she has not seen a doctor about this "
                      "before.", self.render())

    def test_not_yet_asked_says_nothing(self):
        self.assertNotIn("Past appointments:", self.render())


class OverHttp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = mock.patch.dict(os.environ, {"AMANAH_DB": os.path.join(self.tmp.name, "t.db"),
                                           "OPENAI_API_KEY": "", "AMANAH_RATE_LIMIT": "100/60"})
        env.start()
        self.addCleanup(env.stop)
        self.server = api.make_server("127.0.0.1", 0)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def http(self, method, path, body=None):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def test_yes_then_a_visit_then_done(self):
        self.assertIn("past_visits", [c["id"] for c in self.http("GET", "/plan")[1]["choices"]])
        self.assertEqual(self.http("POST", "/consent", {"topic": "past_visits", "choice": "yes"})[0], 200)
        self.assertIn("past_visit", [c["id"] for c in self.http("GET", "/plan")[1]["choices"]])
        month = date.today().isoformat()[:7]
        status, _ = self.http("POST", "/encounter", {
            "date": month, "clinician": "Walk-in clinic", "raised": "periods so painful I was sick",
            "outcome": "told it was just stress", "examined": False, "imaging": None, "referred": False})
        self.assertEqual(status, 200)
        self.http("POST", "/consent", {"topic": "past_visits", "choice": "done"})
        rec = self.http("GET", "/record")[1]
        [e] = rec["encounters"]
        self.assertEqual((e["date"], e["outcome"], e["imaging"]), (month, "told it was just stress", None))
        self.assertEqual(rec["past_visits"], "done")
        self.assertNotIn("past_visit", [c["id"] for c in self.http("GET", "/plan")[1]["choices"]])

    def test_a_month_must_be_a_real_past_month(self):
        for when in ("2026-13", "9999-01", "2026-3"):
            with self.subTest(when=when):
                self.assertEqual(self.http("POST", "/encounter",
                                           {"date": when, "clinician": "GP"})[0], 422)

    def test_unknown_topic_or_choice_is_refused(self):
        for body in ({"topic": "past_visits", "choice": "maybe"}, {"topic": "x", "choice": "yes"}):
            with self.subTest(body=body):
                self.assertEqual(self.http("POST", "/consent", body)[0], 422)


class TheSample(unittest.TestCase):
    def test_the_sample_has_told_its_visits(self):
        with tempfile.TemporaryDirectory() as d, closing(store.connect(os.path.join(d, "t.db"))) as c:
            sample_record.seed(c, TODAY)
            self.assertEqual(store.consent(c, store.PAST_VISITS), "done")


class ThePage(unittest.TestCase):
    def test_one_visit_form_with_every_field(self):
        form = JS[JS.index("function visitForm"):JS.index("async function answerChoice")]
        for part in ('type: "month"', 'api("POST", "/encounter"', "clinician: who.value.trim()",
                     "raised: raised.value.trim(), outcome: told.value.trim()",
                     "examined: yn(examined), imaging: yn(imaging), referred: yn(referred)",
                     'choice: "done"'):
            self.assertIn(part, form)

    def test_a_month_is_never_shown_with_a_day(self):
        self.assertIn("if (isMonth(iso)) return monthYear(iso);", JS)

    def test_skip_reads_not_asked(self):
        self.assertIn('skipped: "Past appointments: not asked (she chose to skip this question)."', JS)


if __name__ == "__main__":
    unittest.main()
