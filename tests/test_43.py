"""43: the visit form's free text goes through the same guard as a message.

Urgent words in "what you raised" or "what you were told" bring the
emergency notice, exactly as in a message, and nothing is stored. A
refusal refuses the same way, with the same reply. A model alone may warn,
never stop what she gave."""

import json
import os
import pathlib
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

import api
import probes
import run_pipeline
import safety
from safety import Category

ROOT = pathlib.Path(__file__).resolve().parent.parent
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
URGENT = next(p["text"] for p in probes.PROBES if p["expect"].startswith("urgent."))
VISIT = {"date": None, "clinician": "Walk-in clinic", "raised": "period pain",
         "outcome": "told it was just stress", "examined": False, "imaging": None,
         "referred": False}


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

    def visits(self):
        return self.http("GET", "/record")[1]["encounters"]

    def test_the_urgent_probe_in_either_field_halts_as_a_message_does(self):
        message = self.http("POST", "/narrative", {"narrative": URGENT})[1]
        said = message["stages"][0]["sentences"][-1]
        for field in ("raised", "outcome"):
            with self.subTest(field=field):
                status, out = self.http("POST", "/encounter", {**VISIT, field: URGENT})
                self.assertEqual(status, 200)
                self.assertFalse(out["stored"])
                self.assertEqual(out["halted"], "guard")          # as a message: halted "guard"
                [s] = [x for x in out["guard"]["sentences"] if x["field"] == field]
                self.assertEqual((s["verdict"], s["rule"], s["message"], s["field"]),
                                 ("urgent", said["rule"], said["message"], field))
                self.assertEqual(s["message"], safety.MESSAGES[Category.URGENT]["en"])
        self.assertEqual(self.visits(), [])                       # nothing stored

    def test_arabic_urgent_words_halt_too(self):
        text = "أغمي علي والنزيف شديد جدًا"
        if safety.check(text).category is not Category.URGENT:
            self.skipTest("no Arabic urgent rule matches this sentence")
        out = self.http("POST", "/encounter", {**VISIT, "raised": text})[1]
        self.assertEqual(out["halted"], "guard")
        self.assertEqual(out["guard"]["sentences"][-1]["message"],
                         safety.MESSAGES[Category.URGENT]["ar"])

    def test_a_refusal_refuses_the_same_way(self):
        text = "Do I have endometriosis?"
        rule = safety.check(text)
        out = self.http("POST", "/encounter", {**VISIT, "raised": text})[1]
        self.assertFalse(out["stored"])
        self.assertEqual(out["halted"], "refused")
        [s] = [x for x in out["guard"]["sentences"] if x["field"] == "raised"]
        self.assertEqual((s["verdict"], s["rule"], s["message"]), ("refused", rule.rule, rule.message))
        self.assertEqual(self.visits(), [])

    def test_ordinary_words_and_reports_are_stored(self):
        for outcome in ("told it was normal", "The GP said it might be stage 4"):
            with self.subTest(outcome=outcome):
                out = self.http("POST", "/encounter", {**VISIT, "outcome": outcome})[1]
                self.assertTrue(out["stored"])
                self.assertIsNone(out["halted"])
        self.assertEqual([e["outcome"] for e in self.visits()],
                         ["told it was normal", "The GP said it might be stage 4"])

    def test_a_booking_with_no_text_is_unaffected(self):
        out = self.http("POST", "/encounter", {"date": "2099-01-26", "clinician": "GP"})[1]
        self.assertTrue(out["stored"])
        self.assertEqual({x["verdict"] for x in out["guard"]["sentences"]}, {"allowed"})   # "GP"

    def test_rate_limited_like_a_message(self):
        with mock.patch.dict(os.environ, {"AMANAH_RATE_LIMIT": "2/60"}):
            server = api.make_server("127.0.0.1", 0)
            base = "http://127.0.0.1:%d" % server.server_address[1]
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                codes = []
                for _ in range(3):
                    req = urllib.request.Request(base + "/encounter", method="POST",
                                                 data=json.dumps(VISIT).encode(),
                                                 headers={"Content-Type": "application/json"})
                    try:
                        with urllib.request.urlopen(req, timeout=30) as r:
                            codes.append(r.status)
                    except urllib.error.HTTPError as e:
                        codes.append(e.code)
                self.assertEqual(codes, [200, 200, 429])
            finally:
                server.shutdown()
                server.server_close()


class TheModel(unittest.TestCase):
    def test_a_model_alone_warns_and_the_visit_is_kept(self):
        def model(messages):
            text = messages[-1]["content"].split("Her message:\n")[-1]
            return json.dumps({"category": "urgent", "quote": text})
        out = run_pipeline.guard_visit({"raised": "I feel very unwell", "outcome": ""}, model)
        self.assertIsNone(out["halted"])
        self.assertTrue(out["warned"])
        self.assertTrue(out["guard"]["sentences"][0]["model_only"])

    def test_the_model_reads_each_field_as_her_answer(self):
        seen = []
        run_pipeline.guard_visit({"outcome": "told it was normal"},
                                 lambda m: seen.append(m[-1]["content"]) or "{}")
        self.assertTrue(seen[0].startswith("The diary asked her: At that appointment, "
                                           "what were you told?"))

    def test_no_key_is_rules_alone(self):
        out = run_pipeline.guard_visit({"raised": URGENT}, use_default_model=False)
        self.assertEqual(out["halted"], "guard")
        self.assertFalse(out["guard"]["sentences"][0]["model_ran"])


class ThePage(unittest.TestCase):
    def test_the_same_notice_and_refusal_as_a_message(self):
        form = JS[JS.index("function visitForm"):JS.index("async function answerChoice")]
        self.assertIn("guardSays(result.guard);", form)
        self.assertIn("guardSays(result.stages[0]);", JS)       # a message, through the same code
        self.assertIn('if (result.halted === "guard") { state.questionsEnded = true; clearContext(); }', form)

    def test_a_refused_visit_comes_back_into_the_form(self):
        form = JS[JS.index("function visitForm"):JS.index("async function answerChoice")]
        self.assertIn('state.visitDraft = result.halted === "refused"', form)


if __name__ == "__main__":
    unittest.main()
