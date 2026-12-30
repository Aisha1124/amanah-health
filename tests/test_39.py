"""39: "About you", and the summary line the brief opens with.

Four optional answers: name or initials, age, whether she has been
pregnant, the first day of her last period. Each is hers, or "not given"
when she skipped it; nothing is guessed. The summary line is built only
from what is in the record."""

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
from datetime import date
from unittest import mock

import api
import brief
import generator
import sample_record
import store
from schema import ClinicalBrief, Finding, Presence, TrackedItem as I

ROOT = pathlib.Path(__file__).resolve().parent.parent
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
TODAY = date(2027, 1, 5)
UNASKED = {f: {"value": None, "status": "unasked"} for f in store.ABOUT_FIELDS}


class Record(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.connect(os.path.join(self.tmp.name, "t.db"))

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def render(self):
        return generator.render(store.brief(self.conn), self.conn, as_of=TODAY)


class AboutHer(Record):
    def test_nothing_asked_is_unasked(self):
        self.assertEqual(store.about(self.conn), UNASKED)

    def test_given_and_skipped(self):
        store.set_about(self.conn, "name", "S.K.", TODAY)
        store.set_about(self.conn, "age", "21", TODAY)
        store.set_about(self.conn, "pregnant", None, TODAY)
        store.set_about(self.conn, "last_period", "", TODAY)
        a = store.about(self.conn)
        self.assertEqual(a["name"], {"value": "S.K.", "status": "given"})
        self.assertEqual(a["age"], {"value": "21", "status": "given"})
        self.assertEqual(a["pregnant"], {"value": None, "status": "skipped"})
        self.assertEqual(a["last_period"], {"value": None, "status": "skipped"})

    def test_an_explicit_no_is_stored_as_no(self):
        store.set_about(self.conn, "pregnant", "no", TODAY)
        self.assertEqual(store.about(self.conn)["pregnant"], {"value": "no", "status": "given"})

    def test_the_latest_answer_stands_and_both_are_kept(self):
        store.set_about(self.conn, "age", "21", TODAY)
        store.set_about(self.conn, "age", "22", TODAY)
        self.assertEqual(store.about(self.conn)["age"]["value"], "22")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM about").fetchone()[0], 2)
        for sql in ("UPDATE about SET value = '30'", "DELETE FROM about"):
            with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                self.conn.execute(sql)

    def test_nothing_is_corrected_or_guessed(self):
        for field, value in (("age", "about 21"), ("age", "21.5"), ("age", "3"),
                             ("pregnant", "maybe"), ("last_period", "last week"),
                             ("last_period", "2027-02-01"), ("name", "x" * 61),
                             ("height", "160")):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                store.check_about(field, value, TODAY)


class TheSummaryLine(Record):
    def seed(self, age="21", duration="since I was 14", reported=(), examined=False):
        if age is not None:
            store.set_about(self.conn, "age", age, TODAY)
        for days, who in ((300, "GP (Dr A)"), (200, "Walk-in clinic"), (120, "GP (Dr B)")):
            store.add_encounter(self.conn, date.fromordinal(TODAY.toordinal() - days), who,
                                "period pain", "told it was normal", examined=examined)
        if duration:
            store.add_entry(self.conn, TODAY, Finding(I.SYMPTOM_DURATION, Presence.REPORTED,
                                                      duration, asked=True))
        for item, quote in reported:
            store.add_entry(self.conn, TODAY, Finding(item, Presence.REPORTED, quote))

    def test_the_brief_opens_with_it(self):
        self.seed(reported=((I.DYSMENORRHOEA, "My periods stop me going to work"),
                            (I.CHRONIC_PELVIC_PAIN, "My pelvis aches all the time"),
                            (I.CYCLICAL_GI, "It hurts to poo around my period"),
                            (I.DEEP_DYSPAREUNIA, "Sex hurts deep inside")))
        first = self.render().split("\n")[0]
        self.assertEqual(first, "21. Symptoms: “since I was 14”. 4 of 6 NICE NG73 1.3.1 items "
                                "reported. 3 prior consultations, no examination recorded.")

    def test_nothing_is_inferred(self):
        # 21 and "since I was 14" are never turned into "seven years", and no
        # symptom is named that she did not name.
        self.seed()
        first = self.render().split("\n")[0]
        for word in ("7", "seven", "years", "cyclical", "pelvic"):
            self.assertNotIn(word, first.replace("NICE NG73 1.3.1", ""))

    def test_missing_values_say_not_given(self):
        self.seed(age=None, duration=None)
        self.assertTrue(self.render().startswith(
            "Age not given. Duration not given. 0 of 6 NICE NG73 1.3.1 items reported. "
            "3 prior consultations, no examination recorded."))

    def test_examinations_are_counted(self):
        self.seed(examined=True)
        self.assertIn("3 prior consultations, examined at 3.", self.render().split("\n")[0])

    def test_no_consultations(self):
        f = brief.summary_facts(ClinicalBrief(), UNASKED, [])
        self.assertEqual(brief.compose([brief.summary_section(f)]),
                         "Age not given. Duration not given. 0 of 6 NICE NG73 1.3.1 items "
                         "reported. No prior consultations recorded.")

    def test_undated_and_future_appointments_are_not_prior(self):
        store.add_encounter(self.conn, None, "GP", "", "she said it was stress")
        store.add_encounter(self.conn, date(2027, 2, 1), "GP", "", "")
        self.assertIn("No prior consultations recorded.", self.render().split("\n")[0])

    def test_about_her_line(self):
        store.set_about(self.conn, "name", "S.K.", TODAY)
        store.set_about(self.conn, "pregnant", None, TODAY)
        self.assertIn("About her: name or initials: “S.K.”; age: not asked; has been "
                      "pregnant: not given; first day of last period: not asked.", self.render())

    def test_the_summary_passes_the_brief_scan(self):
        # It is the brief's own language: scanned like the rest, and it renders.
        self.seed(examined=True)
        self.render()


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

    def test_asked_once_then_in_the_record(self):
        self.assertFalse(self.http("GET", "/record")[1]["about_asked"])
        status, out = self.http("POST", "/about", {"name": "R", "age": "34", "pregnant": None,
                                                   "last_period": "2000-01-03"})
        self.assertEqual(status, 200)
        self.assertEqual(out["given"], ["age", "last_period", "name"])
        rec = self.http("GET", "/record")[1]
        self.assertTrue(rec["about_asked"])
        self.assertEqual(rec["about"]["pregnant"]["status"], "skipped")
        self.assertEqual(rec["summary"]["age"], "34")
        # Her last period is a period start she gave.
        self.assertIn("2000-01-03", rec["period_starts"])

    def test_skipping_all_is_an_answer(self):
        body = dict.fromkeys(store.ABOUT_FIELDS)
        self.assertEqual(self.http("POST", "/about", body)[0], 200)
        rec = self.http("GET", "/record")[1]
        self.assertTrue(rec["about_asked"])
        self.assertEqual({a["status"] for a in rec["about"].values()}, {"skipped"})

    def test_invalid_stores_nothing(self):
        for body in ({"age": "21"},                                     # the rest missing
                     {"name": None, "age": "twenty", "pregnant": None, "last_period": None},
                     {"name": None, "age": 21, "pregnant": None, "last_period": None},
                     {"name": None, "age": None, "pregnant": None, "last_period": None, "x": 1}):
            with self.subTest(body=body):
                self.assertEqual(self.http("POST", "/about", body)[0], 422)
        self.assertFalse(self.http("GET", "/record")[1]["about_asked"])


class TheSample(unittest.TestCase):
    def test_the_sample_has_answered_and_skipped_one(self):
        with tempfile.TemporaryDirectory() as d, closing(store.connect(os.path.join(d, "t.db"))) as c:
            sample_record.seed(c, TODAY)
            a = store.about(c)
            self.assertEqual((a["age"]["value"], a["pregnant"]["status"]), ("21", "skipped"))
            self.assertEqual(a["last_period"]["value"], store.period_starts(c)[-1])


class ThePage(unittest.TestCase):
    def test_asked_before_the_first_question(self):
        self.assertIn("if (state.record && !state.record.about_asked)", JS)
        self.assertEqual(JS.count("aboutOrAsk();"), 2)   # first load, and a new record

    def test_skipping_shows_not_given(self):
        self.assertIn('aboutStatus: { skipped: "not given", unasked: "not asked" }', JS)
        self.assertIn("body[input.dataset.field] = skipAll || !input.value.trim() ? null", JS)

    def test_the_brief_and_the_print_header_open_with_the_summary(self):
        self.assertIn('el("p", { cls: "brief-summary", dir: "auto", text: t.summaryLine(rec.summary) })', JS)
        render = JS[JS.index("function renderPrint"):JS.index("function printBrief")]
        self.assertIn('rec.about.name.status === "given" ? rec.about.name.value : t.printNoName', render)
        self.assertIn("t.summaryLine(rec.summary)", render)
        self.assertIn("t.printPrepared(fmtDate(rec.today))", render)


if __name__ == "__main__":
    unittest.main()
