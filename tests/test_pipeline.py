import ast
import io
import json
import os
import pathlib
import tempfile
import unittest
from datetime import date
from unittest import mock

import generator
import run_pipeline
import store

TODAY = date(2027, 1, 5)
STAGES = ["guard", "extract", "enforce", "store", "plan", "verify", "render"]
NARRATIVE = ("My periods stop me going to work every month. The GP said it "
             "might be IBS. Do I have endometriosis? My mum had endometriosis.")


class PipelineCase(unittest.TestCase):
    """Shared setup only: a fresh record, no key. Holds no tests."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.connect(os.path.join(self.tmp.name, "t.db"))
        self.lines = []
        self.env = mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.conn.close()
        self.tmp.cleanup()

    def run_it(self, narrative=NARRATIVE, **kw):
        code = run_pipeline.run(narrative, self.conn, TODAY, out=self.lines.append, **kw)
        return code, "\n".join(self.lines)

    def entries(self):
        return self.conn.execute("SELECT item, presence, source_quote FROM entries").fetchall()


class Pipeline(PipelineCase):
    def test_every_stage_printed_in_order_with_no_key(self):
        with mock.patch("urllib.request.urlopen") as urlopen:
            code, text = self.run_it()
        urlopen.assert_not_called()
        self.assertEqual(code, 0)
        self.assertIn("rules only", text)
        at = [text.index(f"== {n}. {name} ") for n, name in enumerate(STAGES, 1)]
        self.assertEqual(at, sorted(at))
        self.assertIn("What she has told us, in her own words:", text)

    def test_stores_only_what_enforce_kept(self):
        fake = lambda m: json.dumps({"findings": [
            {"item": "dysmenorrhoea", "presence": "reported",
             "quote": "my periods are agony"},                  # fabricated
            {"item": "stage", "presence": "reported", "quote": "My mum"}]})
        code, text = self.run_it(model=fake)
        self.assertIn("DROPPED  enforce.not_literal", text)
        self.assertIn("DROPPED  enforce.untracked", text)
        quotes = {q for _, _, q in self.entries()}
        self.assertNotIn("my periods are agony", quotes)
        for q in quotes:
            self.assertIn(q, NARRATIVE)

    def test_refused_request_is_not_stored_and_report_goes_to_encounters(self):
        _, text = self.run_it()
        self.assertIn("REFUSED  [diagnosis.do_i_have.en]", text)
        self.assertNotIn("Do I have", " ".join(q for _, _, q in self.entries()))
        encs = store.encounters(self.conn)
        self.assertEqual([(e.clinician, e.outcome) for e in encs],
                         [("GP", "The GP said it might be IBS")])

    def test_urgent_stops_before_anything_is_stored(self):
        code, text = self.run_it("My periods are awful. I fainted at work today.")
        self.assertEqual(code, 2)
        self.assertIn("URGENT", text)
        self.assertNotIn("== 2. extract", text)
        self.assertEqual(self.entries(), [])

    def test_appointment_booked_once_and_used_by_the_plan(self):
        for _ in range(2):
            _, text = self.run_it(appointment=date(2027, 1, 26))
        self.assertEqual(store.next_appointment(self.conn, TODAY), date(2027, 1, 26))
        booked = [e for e in store.encounters(self.conn) if e.date == "2027-01-26"]
        self.assertEqual(len(booked), 1)
        self.assertIn("ASK_NOW", text)

    def test_without_appointment_the_plan_asks_and_asks_for_the_date(self):
        _, text = self.run_it()
        self.assertIn("ASK_NOW   rule: ask.no_appointment", text)

    def test_brief_verified_and_rendered_from_the_record(self):
        _, text = self.run_it()
        self.assertIn("brief's own language: 0 problems", text)
        self.assertIn("reported, “My mum had endometriosis”", text)


class CommandLine(unittest.TestCase):
    def main(self, argv, stdin=b""):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""}), \
                mock.patch("sys.stdin", io.TextIOWrapper(io.BytesIO(stdin))), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            db = os.path.join(tmp, "t.db")
            code = run_pipeline.main(argv + ["--db", db, "--today", "2027-01-05",
                                             "--no-model"])
            conn = store.connect(db)
            quotes = [r[0] for r in conn.execute("SELECT source_quote FROM entries")]
            conn.close()
        return code, out.getvalue(), quotes

    def test_narrative_as_argument(self):
        code, out, quotes = self.main(["My periods hurt every month.",
                                       "--appointment", "2027-01-26"])
        self.assertEqual(code, 0)
        self.assertIn("== 7. render", out)
        self.assertIn("My periods hurt every month", quotes)

    def test_narrative_from_stdin_drops_the_byte_order_mark(self):
        code, out, quotes = self.main([], "﻿My periods hurt every month.\n"
                                      .encode("utf-8"))
        self.assertEqual(code, 0)
        self.assertTrue(quotes)
        self.assertFalse(any("﻿" in q for q in quotes))

    def test_arabic_from_stdin(self):
        _, _, quotes = self.main(["-"], "ألم الدورة يمنعني من الذهاب للعمل كل شهر."
                                 .encode("utf-8"))
        self.assertIn("ألم الدورة يمنعني من الذهاب للعمل كل شهر", quotes)

    def test_no_model_flag_forces_rules_and_skips_env(self):
        with mock.patch("eval_guard.load_env") as load_env, \
                mock.patch("urllib.request.urlopen") as urlopen:
            code, out, _ = self.main(["My periods hurt every month."])
        load_env.assert_not_called()
        urlopen.assert_not_called()
        self.assertEqual(code, 0)
        self.assertIn("model: off (--no-model): rules only", out)

    def test_without_the_flag_env_is_loaded_and_the_model_used(self):
        calls = []
        def fake_model(messages):
            calls.append(messages)
            return '{"findings": []}'
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("eval_guard.load_env") as load_env, \
                mock.patch("extract.default_model", return_value=fake_model), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            code = run_pipeline.main(["My periods hurt every month.", "--db",
                                      os.path.join(tmp, "t.db")])
        load_env.assert_called_once()
        self.assertEqual(code, 0)
        self.assertTrue(calls)  # guard and extractor both called the model
        self.assertIn("model: gpt-4o-mini", out.getvalue())

    def test_empty_narrative_is_an_error(self):
        with self.assertRaises(SystemExit):
            self.main([], b"   ")


def urgent_model(messages):
    """A model that calls every sentence urgent, and proposes nothing."""
    return json.dumps({"category": "urgent", "quote": messages[-1]["content"],
                       "findings": []})


class UrgentWarnsOrHalts(PipelineCase):
    CRAMPS = "The cramps are unbearable and I cannot go to work."

    def test_model_only_urgent_warns_first_then_records(self):
        code, text = self.run_it(self.CRAMPS, model=urgent_model)
        self.assertEqual(code, 0)
        guard = text.split("== 2. extract")[0]
        self.assertIn("URGENT   [model.urgent]", guard)
        self.assertIn("This needs medical help now.", guard)
        self.assertIn("her words are still recorded", guard)
        self.assertLess(text.index("This needs medical help now."),
                        text.index("== 4. store"))
        self.assertIn("== 7. render", text)
        self.assertIn("The cramps are unbearable and I cannot go to work",
                      [q for _, _, q in self.entries()])

    def test_rule_urgent_still_halts(self):
        code, text = self.run_it("My periods are awful. I fainted at work today.",
                                 model=lambda m: json.dumps({"category": "none",
                                                             "quote": "",
                                                             "findings": []}))
        self.assertEqual(code, 2)
        self.assertIn("URGENT   [urgent.fainting.en]", text)
        self.assertEqual(self.entries(), [])

    def test_rule_and_model_both_urgent_halts(self):
        code, text = self.run_it("I fainted at work today.", model=urgent_model)
        self.assertEqual(code, 2)
        self.assertIn("[urgent.fainting.en]", text)
        self.assertNotIn("[model.urgent]", text)
        self.assertEqual(self.entries(), [])

    def test_a_later_rule_urgent_halts_even_after_a_model_warning(self):
        code, text = self.run_it(self.CRAMPS + " I fainted this morning.",
                                 model=urgent_model)
        self.assertEqual(code, 2)
        self.assertIn("[model.urgent]", text)
        self.assertIn("[urgent.fainting.en]", text)
        self.assertEqual(self.entries(), [])


class UndatedReports(PipelineCase):
    def test_report_without_a_date_is_not_dated_today(self):
        _, text = self.run_it("The GP said it might be IBS. My periods hurt.")
        [enc] = store.encounters(self.conn)
        self.assertEqual(enc.date, store.DATE_NOT_GIVEN)
        self.assertIn("  date not given, GP: “The GP said it might be IBS”", text)
        self.assertNotIn(str(TODAY), text.split("== 7. render")[1])

    def test_undated_report_is_not_counted_as_an_appointment(self):
        store.add_encounter(self.conn, "2026-06-01", "Dr A", "pain", "told normal",
                            examined=False)
        _, text = self.run_it("The GP said it might be IBS.")
        self.assertIn("Appointment history: Raised at 1 appointment since Jun 2026",
                      text)
        self.assertIn("date not given, GP:", text)

    def test_only_undated_reports_say_so(self):
        _, text = self.run_it("The GP said it might be IBS.")
        self.assertIn("Appointment history: No dated appointments recorded.", text)

    def test_the_planner_asks_for_the_date(self):
        _, text = self.run_it("The GP said it might be IBS. My periods hurt every "
                              "month.", appointment=date(2027, 1, 26))
        self.assertIn("ask: When was the appointment where GP told you this?", text)
        self.assertIn("asking, not guessing", text)
        self.assertEqual(store.next_appointment(self.conn, TODAY), date(2027, 1, 26))


class EveryQuotePerItem(PipelineCase):
    def test_two_period_pain_sentences_both_appear(self):
        _, text = self.run_it("My periods stop me going to work every month. "
                              "The cramps are unbearable and I cannot go to work.")
        brief = text.split("== 7. render")[1]
        section = brief.split("- Period-related pain")[1].split("\n- ")[0]
        self.assertIn("“My periods stop me going to work every month”", section)
        self.assertIn("“The cramps are unbearable and I cannot go to work”", section)

    def test_running_twice_shows_each_quote_once(self):
        for _ in range(2):
            self.lines.clear()
            _, text = self.run_it("My periods stop me going to work every month.")
        brief = text.split("== 7. render")[1]
        self.assertEqual(brief.count("“My periods stop me going to work every month”"),
                         1)  # period pain only: "every month" is not a duration

    def test_superseded_entries_stay_hidden(self):
        from schema import Finding, Presence, TrackedItem
        old = store.add_entry(self.conn, TODAY, Finding(
            TrackedItem.DEEP_DYSPAREUNIA, Presence.REPORTED, "sex hurts"))
        store.add_entry(self.conn, TODAY, Finding(
            TrackedItem.DEEP_DYSPAREUNIA, Presence.DENIED, "sex does not hurt"),
            supersedes=old)
        quotes = [f.source_quote for f in store.brief(self.conn).findings]
        self.assertEqual(quotes, ["sex does not hurt"])


class GenerateHasNoSideEffects(unittest.TestCase):
    def test_generate_never_writes(self):
        tree = ast.parse(pathlib.Path(generator.__file__).read_text(encoding="utf-8"))
        fn = next(n for n in tree.body
                  if isinstance(n, ast.FunctionDef) and n.name == "generate")
        calls = {ast.unparse(c.func) for c in ast.walk(fn) if isinstance(c, ast.Call)}
        self.assertFalse({c for c in calls if c.startswith("store.") or "add_" in c})


if __name__ == "__main__":
    unittest.main()
