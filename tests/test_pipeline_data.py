"""run_pipeline.pipeline(): every stage as JSON. No FastAPI needed."""

import json
import os
import tempfile
import unittest
from datetime import date
from unittest import mock

import run_pipeline
import store

TODAY = date(2027, 1, 5)
STAGES = ["guard", "extract", "enforce", "store", "plan", "verify", "render"]
NARRATIVE = ("My periods stop me going to work every month. The GP said it might "
             "be IBS. Do I have endometriosis?")
FABRICATED = {"item": "dysmenorrhoea", "presence": "reported",
              "quote": "I faint from the pain every single day"}


def lying_model(messages):
    """Answers the guard (category none) and the extractor (one fabrication)."""
    return json.dumps({"category": "none", "quote": "", "findings": [FABRICATED]})


class PipelineData(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.connect(os.path.join(self.tmp.name, "t.db"))
        p = mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""})
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def run_it(self, narrative=NARRATIVE, **kw):
        return run_pipeline.pipeline(narrative, self.conn, TODAY, **kw)

    def test_all_seven_stages_in_order_and_json(self):
        result = self.run_it(appointment=date(2027, 1, 26))
        self.assertEqual([s["name"] for s in result["stages"]], STAGES)
        self.assertEqual([s["n"] for s in result["stages"]], list(range(1, 8)))
        json.dumps(result)  # plain JSON all the way down

    def test_rule_names_appear_at_every_decision(self):
        stages = {s["name"]: s for s in self.run_it()["stages"]}
        rules = {s["rule"] for s in stages["guard"]["sentences"]}
        self.assertLessEqual({"report.clinician_said.en", "diagnosis.do_i_have.en"}, rules)
        self.assertEqual(stages["plan"]["decision"]["rule"], "escalate.no_appointment")

    def test_dropped_candidates_carry_their_reasons(self):
        result = self.run_it(model=lying_model)
        enforce = next(s for s in result["stages"] if s["name"] == "enforce")
        [dropped] = [d for d in enforce["dropped"] if d["quote"] == FABRICATED["quote"]]
        self.assertEqual(dropped["reason"], "enforce.not_literal")
        self.assertEqual(dropped["item"], "dysmenorrhoea")
        self.assertTrue(enforce["kept"])
        self.assertNotIn(FABRICATED["quote"],
                         next(s for s in result["stages"] if s["name"] == "render")["brief"])

    def test_rule_urgent_halts_after_the_guard(self):
        result = self.run_it("I fainted at work today. My periods hurt.")
        self.assertEqual(result["halted"], "guard")
        self.assertEqual([s["name"] for s in result["stages"]], ["guard"])
        self.assertEqual(result["stages"][0]["sentences"][0]["verdict"], "urgent")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0], 0)

    def test_events_stream_begin_and_end_for_every_stage(self):
        events = []
        self.run_it(on_event=lambda kind, p: events.append((kind, p.get("name"))))
        self.assertEqual(events[0], ("start", None))
        for name in STAGES:
            self.assertIn(("begin", name), events)
            self.assertIn(("end", name), events)
        self.assertLess(events.index(("begin", "guard")), events.index(("end", "guard")))

    def test_cli_text_is_built_from_the_same_stages(self):
        lines = []
        code = run_pipeline.run(NARRATIVE, self.conn, TODAY, out=lines.append)
        self.assertEqual(code, 0)
        text = "\n".join(lines)
        for n, name in enumerate(STAGES, 1):
            self.assertIn(f"== {n}. {name} ", text)


if __name__ == "__main__":
    unittest.main()
