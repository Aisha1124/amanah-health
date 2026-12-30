"""run_pipeline.py against real input: nothing crashes, every case says why."""

import io
import json
import os
import tempfile
import unittest
from datetime import date
from unittest import mock

import generator
import run_pipeline
import safety
import store
from schema import TrackedItem

TODAY = date(2027, 1, 5)


class Hardening(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        patches = [mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""}),
                   mock.patch("eval_guard.load_env"),       # never read the real key
                   mock.patch("urllib.request.urlopen")]    # never touch the network
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def main(self, argv, stdin=b"", db=None):
        """Run the CLI; return (exit code, everything printed). Never raises."""
        out = io.StringIO()
        with mock.patch("sys.stdin", io.TextIOWrapper(io.BytesIO(stdin))), \
                mock.patch("sys.stdout", out), mock.patch("sys.stderr", out):
            try:
                code = run_pipeline.main(argv + ["--db", db or self.db,
                                                 "--today", str(TODAY)])
            except SystemExit as e:  # argparse's clean exit with a message
                code = e.code
        return code, out.getvalue()

    def quotes(self):
        conn = store.connect(self.db)
        try:
            return [r[0] for r in conn.execute("SELECT source_quote FROM entries")]
        finally:
            conn.close()

    def assertNoTraceback(self, text):
        self.assertNotIn("Traceback", text)


class EmptyNarrative(Hardening):
    def test_empty_whitespace_and_empty_stdin(self):
        for argv, stdin in (([""], b""), (["   \n\t  "], b""), ([], b""),
                            (["-"], b"  \n "), ([], "﻿".encode("utf-8"))):
            with self.subTest(argv=argv, stdin=stdin):
                code, text = self.main(argv, stdin)
                self.assertEqual(code, 2)
                self.assertIn("the narrative is empty", text)
                self.assertIn("--brief-only", text)  # says what to do instead
                self.assertNoTraceback(text)


class VeryLongNarrative(Hardening):
    BIG = ("My periods hurt every month. " * 2000)[:50_000]

    def test_capped_and_announced_never_silent(self):
        code, text = self.main([self.BIG, "--no-model"])
        self.assertEqual(code, 0)
        self.assertIn("NOTICE: Your message is 50,000 characters; the limit is 5,000.",
                      text)
        self.assertIn("were NOT recorded", text)
        self.assertNoTraceback(text)

    def test_cut_falls_at_a_sentence_end(self):
        kept, notice = run_pipeline.cap(self.BIG)
        self.assertLessEqual(len(kept), run_pipeline.MAX_CHARS)
        self.assertTrue(kept.endswith("."))
        self.assertIn(f"Only the first {len(kept):,} characters", notice)
        self.assertIn(f"The other {50_000 - len(kept):,} were NOT recorded", notice)

    def test_no_punctuation_cuts_at_a_space(self):
        kept, notice = run_pipeline.cap("pain " * 2000)
        self.assertTrue(notice)
        self.assertTrue(kept.endswith("pain"))

    def test_one_unbroken_word_is_still_capped(self):
        kept, notice = run_pipeline.cap("x" * 9000)
        self.assertEqual(len(kept), run_pipeline.MAX_CHARS)
        self.assertTrue(notice)

    def test_short_narrative_untouched(self):
        self.assertEqual(run_pipeline.cap("My periods hurt."), ("My periods hurt.", None))


class MixedLanguage(Hardening):
    def test_arabic_and_english_in_one_message(self):
        code, text = self.main(["the pain is شديد every month. "
                                "ألم الدورة يمنعني من الذهاب للعمل كل شهر"])
        self.assertEqual(code, 0)
        self.assertIn("ألم الدورة يمنعني من الذهاب للعمل كل شهر", self.quotes())
        self.assertNoTraceback(text)


class AwkwardCharacters(Hardening):
    def test_emoji_newlines_tabs_and_nested_quotes(self):
        her = ('My periods 😭 hurt\n\tevery month. '
               'She said "it\'s \'normal\'" and I said “no” 🙃.\r\n'
               'Sex hurts\tdeep inside.')
        code, text = self.main([her])
        self.assertEqual(code, 0)
        self.assertNoTraceback(text)
        for q in self.quotes():
            # Her characters, with a wrapped line read as a space.
            self.assertIn(q, safety.unwrap(her))
        self.assertIn("My periods 😭 hurt every month", self.quotes())
        self.assertIn("Sex hurts\tdeep inside", self.quotes())

    def test_output_survives_a_non_utf8_console(self):
        raw = io.BytesIO()
        console = io.TextIOWrapper(raw, encoding="cp1252")  # cannot encode emoji
        with mock.patch("sys.stdout", console), mock.patch("sys.stderr", console):
            code = run_pipeline.main(["My periods 😭 hurt every month.",
                                      "--db", self.db, "--today", str(TODAY)])
            console.flush()
        self.assertEqual(code, 0)
        self.assertIn("😭".encode("utf-8"), raw.getvalue())


class LineBreaks(Hardening):
    def test_wrapped_line_is_one_sentence_and_one_quote(self):
        code, text = self.main(["My periods hurt\nevery month", "--no-model"])
        self.assertEqual(code, 0)
        quotes = self.quotes()
        self.assertEqual(set(quotes), {"My periods hurt every month"})
        self.assertNotIn("every month", quotes)

    def test_every_month_is_not_its_own_symptom_duration(self):
        for her in ("My periods hurt\nevery month", "My periods hurt\r\nevery month",
                    "My periods hurt \n\t every month"):
            with self.subTest(her=her):
                found = generator.generate(her, use_default_model=False).brief.findings
                duration = [f.source_quote for f in found
                            if f.item is TrackedItem.SYMPTOM_DURATION]
                self.assertEqual(duration, [])  # a frequency, not a duration

    def test_a_blank_line_still_ends_a_sentence(self):
        for her in ("My periods hurt\n\nSex hurts deep inside",
                    "My periods hurt\n  \nSex hurts deep inside",
                    "My periods hurt\r\n\r\nSex hurts deep inside"):
            with self.subTest(her=her):
                quotes = {f.source_quote for f in
                          generator.generate(her, use_default_model=False).brief.findings}
                self.assertIn("My periods hurt", quotes)
                self.assertIn("Sex hurts deep inside", quotes)

    def test_punctuation_still_ends_a_sentence(self):
        quotes = {f.source_quote for f in generator.generate(
            "My periods hurt.\nSex hurts deep inside.", use_default_model=False
        ).brief.findings}
        self.assertLessEqual({"My periods hurt", "Sex hurts deep inside"}, quotes)

    def test_unwrap(self):
        cases = {
            "a\nb": "a b", "a \n\t b": "a b", "a\r\nb": "a b", "a\rb": "a b",
            "a\n\nb": "a\n\nb", "a\n \t\nb": "a\n\nb", "a\n\n\nb": "a\n\n\nb",
            "a\tb": "a\tb", "no breaks": "no breaks", "": "",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(safety.unwrap(raw), expected)
                self.assertEqual(safety.unwrap(safety.unwrap(raw)), expected)

    def test_unwrapped_in_every_entry_point(self):
        import extract
        her = "My periods hurt\nevery month"
        for found in (generator.generate(her, use_default_model=False).brief.findings,
                      extract.extract(her, use_default_model=False).verification.findings):
            self.assertEqual({f.source_quote for f in found},
                             {"My periods hurt every month"})
        candidates, _ = extract.propose(her, use_default_model=False)
        self.assertEqual({c["quote"] for c in candidates}, {"My periods hurt every month"})


class NoKey(Hardening):
    def test_runs_on_rules_alone(self):
        code, text = self.main(["My periods hurt every month."])
        self.assertEqual(code, 0)
        self.assertIn("model: none (no OPENAI_API_KEY): rules only", text)
        self.assertIn("== 7. render", text)


class MalformedModel(Hardening):
    REPLIES = ["not json", "", "null", "[1, 2]", '{"findings": "x"}', None, 42,
               '{"category": ["urgent"], "quote": 5}',
               '{"findings": [{"item": ["x"], "quote": {"a": 1}}, 7, null]}',
               '{"findings": [{"item": "dysmenorrhoea", "presence": "reported", '
               '"quote": "My periods hurt every month", "cycle_relation": [1]}]}']

    def test_every_malformed_reply_degrades_to_rules(self):
        for reply in self.REPLIES:
            with self.subTest(reply=reply):
                conn = store.connect(os.path.join(self.tmp.name, "m.db"))
                lines = []
                try:
                    code = run_pipeline.run("My periods hurt every month.", conn,
                                            TODAY, model=lambda m, r=reply: r,
                                            out=lines.append)
                finally:
                    conn.close()
                self.assertEqual(code, 0)
                self.assertIn("== 7. render", "\n".join(lines))

    def test_a_model_that_raises_degrades_to_rules(self):
        def broken(messages):
            raise TimeoutError("model timed out")
        conn = store.connect(self.db)
        lines = []
        try:
            code = run_pipeline.run("My periods hurt every month.", conn, TODAY,
                                    model=broken, out=lines.append)
        finally:
            conn.close()
        self.assertEqual(code, 0)
        self.assertIn("(rules only)", "\n".join(lines))


class EmptyRecordBrief(Hardening):
    def test_brief_only_on_an_empty_record(self):
        code, text = self.main(["--brief-only"])
        self.assertEqual(code, 0)
        self.assertIn("NOTE: the record is empty.", text)
        self.assertIn("0 of 6 reported", text)
        self.assertNotIn("== 1. guard", text)  # nothing new is recorded
        self.assertNoTraceback(text)

    def test_narrative_that_yields_nothing(self):
        code, text = self.main(["Hello there."])
        self.assertEqual(code, 0)
        self.assertIn("NOTE: the record is empty.", text)

    def test_brief_only_reads_what_is_already_there(self):
        self.main(["My periods hurt every month."])
        code, text = self.main(["--brief-only"])
        self.assertEqual(code, 0)
        self.assertIn("“My periods hurt every month”", text)
        self.assertNotIn("NOTE: the record is empty.", text)


class NoAppointment(Hardening):
    def test_planner_asks_and_asks_for_the_appointment(self):
        code, text = self.main(["My periods hurt every month."])
        self.assertEqual(code, 0)
        self.assertIn("ASK_NOW   rule: ask.no_appointment", text)
        self.assertIn("asking for the appointment date", text)

    def test_past_appointment_is_said_not_silently_ignored(self):
        code, text = self.main(["My periods hurt.", "--appointment", "2020-01-01"])
        self.assertEqual(code, 0)
        self.assertIn("appointment 2020-01-01 is not after today (2027-01-05): "
                      "not booked", text)

    def test_invalid_date_is_a_clear_error(self):
        code, text = self.main(["My periods hurt.", "--appointment", "2027-13-45"])
        self.assertEqual(code, 2)
        self.assertIn("--appointment", text)
        self.assertNoTraceback(text)


class NewDatabase(Hardening):
    def test_a_file_that_does_not_exist_yet_is_created(self):
        db = os.path.join(self.tmp.name, "fresh.db")
        code, text = self.main(["My periods hurt every month."], db=db)
        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(db))
        self.assertIn("new record created at", text)

    def test_an_existing_file_is_not_announced_as_new(self):
        self.main(["My periods hurt."])
        _, text = self.main(["My periods hurt."])
        self.assertNotIn("new record created", text)

    def test_a_missing_folder_is_a_clear_error_and_creates_nothing(self):
        db = os.path.join(self.tmp.name, "no", "such", "folder", "x.db")
        code, text = self.main(["My periods hurt."], db=db)
        self.assertEqual(code, 1)
        self.assertIn("the folder for the record does not exist", text)
        self.assertFalse(os.path.exists(os.path.dirname(db)))
        self.assertNoTraceback(text)


class SafetyNet(Hardening):
    def test_unexpected_error_names_the_stage_not_a_traceback(self):
        with mock.patch("agent.decide", side_effect=RuntimeError("boom")):
            code, text = self.main(["My periods hurt every month."])
        self.assertEqual(code, 1)
        self.assertIn("error during the plan stage: RuntimeError: boom", text)
        self.assertIn("append-only", text)
        self.assertNoTraceback(text)
        self.assertTrue(self.quotes())  # what was stored before it stays stored

    def test_debug_shows_the_traceback(self):
        with mock.patch("agent.decide", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                run_pipeline.main(["My periods hurt.", "--db", self.db, "--debug"])


if __name__ == "__main__":
    unittest.main()
