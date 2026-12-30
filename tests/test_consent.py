"""Permission before questions about sex. A choice she made is not silence."""

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import closing
from datetime import date
from unittest import mock

import agent
import api
import generator
import store
import verifier
from agent import Action, decide
from schema import Finding, Presence, SENSITIVE_ITEMS, TrackedItem as I

TODAY = date(2027, 1, 5)
DYSMENORRHOEA = Finding(I.DYSMENORRHOEA, Presence.REPORTED, "My periods stop me going to work")


class Record(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.connect(os.path.join(self.tmp.name, "t.db"))
        store.add_encounter(self.conn, "2027-01-26", "GP", "", "")  # booked
        store.add_entry(self.conn, TODAY, DYSMENORRHOEA)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def decision(self):
        return decide(agent.observe(self.conn, TODAY))

    def brief(self):
        return generator.render(store.brief(self.conn), self.conn, as_of=TODAY)


class Declined(Record):
    def test_declining_puts_not_asked_and_its_reason_in_the_brief(self):
        for choice in ("not_relevant", "prefer_not"):
            with self.subTest(choice=choice):
                store.set_consent(self.conn, store.SENSITIVE, choice)
                text = self.brief()
                self.assertIn("- Deep pain during or after sexual intercourse: not asked.", text)
                self.assertIn("- Pain during or after orgasm: not asked.", text)
                # Each decline is said as she made it (38): the two differ.
                reason = {"not_relevant": "she said it is not relevant to her right now",
                          "prefer_not": "she preferred not to say"}[choice]
                self.assertIn(f"This question was not put to her ({reason}).", text)
                self.assertNotIn("Deep pain during or after sexual intercourse: not mentioned",
                                 text)
                self.assertNotIn("Pain during or after orgasm: not mentioned", text)

    def test_the_planner_never_asks_and_never_asks_permission_again(self):
        store.set_consent(self.conn, store.SENSITIVE, "prefer_not")
        d = self.decision()
        self.assertNotIn(I.DEEP_DYSPAREUNIA, d.questions)
        self.assertNotIn(I.ORGASM_PAIN, d.questions)
        self.assertNotIn("sensitive_questions", d.choices)
        self.assertNotIn(I.DEEP_DYSPAREUNIA, agent.gap(agent.observe(self.conn, TODAY)))

    def test_the_tally_counts_not_asked_apart_from_not_mentioned(self):
        store.set_consent(self.conn, store.SENSITIVE, "not_relevant")
        self.assertIn("NICE NG73 1.3.1 items: 1 of 6 reported, 0 denied, 4 not mentioned, "
                      "1 not asked.", self.brief())

    def test_never_a_gap_so_the_goal_can_be_met_without_it(self):
        store.set_consent(self.conn, store.SENSITIVE, "prefer_not")
        for item in (I.CHRONIC_PELVIC_PAIN, I.CYCLICAL_GI, I.CYCLICAL_URINARY,
                     I.INFERTILITY, I.FAMILY_HISTORY):
            store.add_entry(self.conn, TODAY, Finding(item, Presence.DENIED, f"no {item.value}"))
        d = self.decision()
        self.assertEqual((d.action, d.rule), (Action.BRIEF, "brief.goal_met"))

    def test_her_own_words_still_win(self):
        store.set_consent(self.conn, store.SENSITIVE, "prefer_not")
        store.add_entry(self.conn, TODAY, Finding(I.DEEP_DYSPAREUNIA, Presence.REPORTED,
                                                  "Sex hurts deep inside"))
        text = self.brief()
        self.assertIn("“Sex hurts deep inside”", text)
        self.assertNotIn("Deep pain during or after sexual intercourse: not asked", text)
        self.assertIn("Pain during or after orgasm: not asked", text)

    def test_the_brief_still_passes_the_verifier(self):
        store.set_consent(self.conn, store.SENSITIVE, "prefer_not")
        sections = generator.brief_sections(store.brief(self.conn), self.conn, TODAY)
        self.assertEqual(verifier.check_brief(sections), ())


class AskedOnce(Record):
    def test_without_an_answer_the_question_is_withheld_and_permission_asked(self):
        d = self.decision()
        self.assertEqual(d.action, Action.ASK_NOW)
        self.assertNotIn(I.DEEP_DYSPAREUNIA, d.questions)
        self.assertIn("sensitive_questions", d.choices)
        self.assertIn("asking her permission first", d.rationale)
        self.assertFalse(any("sex" in p.lower() for p in d.prompts))

    def test_yes_unlocks_the_question(self):
        store.set_consent(self.conn, store.SENSITIVE, "yes")
        d = self.decision()
        self.assertIn(I.DEEP_DYSPAREUNIA, d.questions)
        self.assertNotIn("sensitive_questions", d.choices)

    def test_any_answer_ends_the_asking(self):
        for choice in store.CONSENT_CHOICES:
            store.set_consent(self.conn, store.SENSITIVE, choice)
            self.assertNotIn("sensitive_questions", self.decision().choices)

    def test_the_latest_answer_stands_and_nothing_is_overwritten(self):
        store.set_consent(self.conn, store.SENSITIVE, "prefer_not")
        store.set_consent(self.conn, store.SENSITIVE, "yes")
        self.assertEqual(store.consent(self.conn, store.SENSITIVE), "yes")
        rows = self.conn.execute("SELECT choice FROM consents ORDER BY id").fetchall()
        self.assertEqual([r[0] for r in rows], ["prefer_not", "yes"])

    def test_the_permission_text_is_hers_to_read_in_her_language(self):
        c = agent.CHOICES["sensitive_questions"]
        self.assertEqual(c["en"], "Some of the NICE criteria involve questions about sex. "
                                  "I'll only ask if you want me to. Your gynaecologist may "
                                  "still ask.")
        self.assertEqual([v for v, _ in c["options"]], list(store.CONSENT_CHOICES))
        self.assertEqual([label["en"] for _, label in c["options"]],
                         ["Yes, ask me", "Not relevant right now", "Prefer not to say"])
        for _, label in c["options"]:
            self.assertTrue(label["ar"])

    def test_only_the_two_sensitive_items_are_gated(self):
        self.assertEqual(set(SENSITIVE_ITEMS), {I.DEEP_DYSPAREUNIA, I.ORGASM_PAIN})


class ModelCannotDecline(unittest.TestCase):
    def test_not_asked_is_never_a_finding_a_model_can_write(self):
        result = verifier.verify_one({"item": "deep_dyspareunia", "presence": "not_asked",
                                      "quote": "Sex"}, "Sex hurts.")
        self.assertEqual(result.reason, "presence.invalid")
        self.assertFalse(Finding(I.DEEP_DYSPAREUNIA, Presence.NOT_ASKED, "x").is_substantiated())


class FemaleClinician(Record):
    def test_offered_until_answered_then_carried_into_the_brief(self):
        self.assertIn("female_clinician", self.decision().choices)
        self.assertNotIn("female clinician", self.brief())
        store.set_female_clinician_preference(self.conn, True)
        self.assertNotIn("female_clinician", self.decision().choices)
        self.assertIn("She would prefer a female clinician.", self.brief())
        store.set_female_clinician_preference(self.conn, False)
        self.assertIn("She has no preference about the clinician's gender.", self.brief())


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

    def test_decline_through_the_api(self):
        self.http("POST", "/narrative", {"narrative": "My periods stop me going to work.",
                                         "appointment": "2099-01-26"})
        plan = self.http("GET", "/plan")[1]
        [choice] = [c for c in plan["choices"] if c["id"] == "sensitive_questions"]
        self.assertEqual([o["value"] for o in choice["options"]],
                         ["yes", "not_relevant", "prefer_not"])
        status, _ = self.http("POST", "/consent", {"topic": "sensitive_questions",
                                                   "choice": "prefer_not"})
        self.assertEqual(status, 200)
        rec = self.http("GET", "/record")[1]
        self.assertEqual(rec["tally"]["1.3.1"]["not_asked"], 1)
        presence = {c["item"]: c["presence"] for c in rec["criteria"]}
        self.assertEqual(presence["deep_dyspareunia"], "not_asked")
        self.assertEqual(presence["orgasm_pain"], "not_asked")
        self.assertEqual(rec["not_asked_reason"], "she preferred not to say")
        self.assertEqual(rec["not_asked_choice"], "prefer_not")
        self.assertNotIn("sensitive_questions",
                         [c["id"] for c in self.http("GET", "/plan")[1]["choices"]])
        self.assertIn("not asked.", self.http("GET", "/brief")[1]["brief"])

    def test_bad_answers_are_refused(self):
        for body in ({"topic": "sensitive_questions", "choice": "maybe"},
                     {"topic": "other", "choice": "yes"}, {"choice": "yes"},
                     {"topic": "sensitive_questions", "choice": "yes", "extra": 1}):
            with self.subTest(body=body):
                self.assertEqual(self.http("POST", "/consent", body)[0], 422)
        self.assertEqual(self.http("POST", "/preference", {"female_clinician": "yes"})[0], 422)
        self.assertEqual(self.http("POST", "/preference", {"female_clinician": True})[0], 200)

    def test_an_arabic_record_gets_arabic_choices(self):
        self.http("POST", "/narrative", {"narrative": "ألم الدورة يمنعني من الذهاب للعمل كل شهر.",
                                         "appointment": "2099-01-26"})
        plan = self.http("GET", "/plan")[1]
        self.assertEqual(plan["language"], "ar")
        [choice] = [c for c in plan["choices"] if c["id"] == "sensitive_questions"]
        self.assertIn("العلاقة الجنسية", choice["prompt"])


if __name__ == "__main__":
    unittest.main()
