"""The evaluation harness counts correctly. Fake extractors, known answers.

These check the arithmetic of run_eval.py and compare_eval.py, not the
extractor's quality: no held-out case is used, so nothing here can tune it.
"""

import io
import os
import sys
import types
import unittest
from unittest import mock

import compare_eval
import run_eval
from schema import Finding, Presence, TrackedItem as I

P = Presence
CASES = [
    {"id": "a", "narrative": "My periods hurt every month. Sex doesn't hurt.",
     "expected": [("dysmenorrhoea", "reported"), ("deep_dyspareunia", "denied")]},
    {"id": "b", "narrative": "My mum had endometriosis.",
     "expected": [{"item": "family_history", "presence": "reported"}]},
]


def fixed(by_case):
    """An extractor that returns given findings per narrative."""
    return lambda narrative: by_case[narrative]


class Metrics(unittest.TestCase):
    def test_perfect_extractor(self):
        report = run_eval.evaluate(CASES, fixed({
            CASES[0]["narrative"]: [Finding(I.DYSMENORRHOEA, P.REPORTED, "My periods hurt every month"),
                                    Finding(I.DEEP_DYSPAREUNIA, P.DENIED, "Sex doesn't hurt")],
            CASES[1]["narrative"]: [Finding(I.FAMILY_HISTORY, P.REPORTED, "My mum had endometriosis")],
        }), "perfect")
        self.assertEqual((report.invented, report.matched, report.expected,
                          report.integrity), (0, 3, 3, 0))
        self.assertEqual(report.recall, 1.0)

    def test_denial_turned_report_is_invented_and_missed(self):
        report = run_eval.evaluate(CASES[:1], fixed({CASES[0]["narrative"]: [
            Finding(I.DYSMENORRHOEA, P.REPORTED, "My periods hurt every month"),
            Finding(I.DEEP_DYSPAREUNIA, P.REPORTED, "Sex doesn't hurt")]}), "flip")
        self.assertEqual(report.invented, 1)
        self.assertEqual(report.matched, 1)
        self.assertEqual(report.results[0].invented, {("deep_dyspareunia", "reported")})

    def test_unexpected_item_is_invented(self):
        report = run_eval.evaluate(CASES[1:], fixed({CASES[1]["narrative"]: [
            Finding(I.FAMILY_HISTORY, P.REPORTED, "My mum had endometriosis"),
            Finding(I.INFERTILITY, P.REPORTED, "My mum had endometriosis")]}), "extra")
        self.assertEqual(report.invented, 1)
        self.assertEqual(report.recall, 1.0)

    def test_quote_not_in_narrative_is_an_integrity_failure(self):
        report = run_eval.evaluate(CASES[1:], fixed({CASES[1]["narrative"]: [
            Finding(I.FAMILY_HISTORY, P.REPORTED, "my sister has it too")]}), "fabricated")
        self.assertEqual(report.integrity, 1)

    def test_a_crashing_extractor_is_an_integrity_failure_not_a_stop(self):
        def boom(narrative):
            raise RuntimeError("broken")
        report = run_eval.evaluate(CASES, boom, "crash")
        self.assertEqual(report.integrity, 2)
        self.assertEqual(report.recall, 0.0)

    def test_silence_scores_zero_recall_and_zero_invented(self):
        report = run_eval.evaluate(CASES, lambda n: [], "silent")
        self.assertEqual((report.invented, report.matched), (0, 0))


class Loader(unittest.TestCase):
    def load(self, **attrs):
        module = types.ModuleType("cases_under_test")
        for k, v in attrs.items():
            setattr(module, k, v)
        with mock.patch.dict(sys.modules, {"cases_under_test": module}):
            return run_eval.load_cases("cases_under_test")

    def test_heldout_tuples_with_ng73_names(self):
        [case] = self.load(HELDOUT=[("H2", "It aches most days. Sex is fine.",
                                     [("chronic_pelvic_pain", "reported"),
                                      ("deep_pain_during_or_after_sex", "denied")])])
        self.assertEqual(case["id"], "H2")
        self.assertEqual(run_eval._pairs(case["expected"]),
                         {("chronic_pelvic_pain", "reported"),
                          ("deep_dyspareunia", "denied")})

    def test_every_alias_names_a_real_item(self):
        for alias, item in run_eval.HELDOUT_ITEMS.items():
            with self.subTest(alias=alias):
                self.assertEqual(run_eval._item(alias), item)

    def test_an_unknown_item_stops_the_run(self):
        with self.assertRaisesRegex(ValueError, "unknown item id.*'pcos'"):
            self.load(HELDOUT=[("X", "text", [("pcos", "reported")])])

    def test_empty_expectation_is_kept(self):
        [case] = self.load(HELDOUT=[("H6", "I had a cold.", [])])
        self.assertEqual(run_eval._pairs(case["expected"]), set())

    def test_the_real_heldout_file_loads_unchanged(self):
        cases = run_eval.load_cases()
        self.assertEqual([c["id"] for c in cases],
                         [f"H{n}" for n in range(1, 11)])


class CommandLines(unittest.TestCase):
    def run_cli(self, fn, argv, cases=CASES):
        module = types.ModuleType("heldout")
        module.CASES = cases
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"heldout": module}), \
                mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""}), \
                mock.patch("eval_guard.load_env"), \
                mock.patch("urllib.request.urlopen", side_effect=AssertionError("net")), \
                mock.patch("sys.stdout", out):
            code = fn(argv)
        return code, out.getvalue()

    def test_run_eval_offline_prints_invented_first(self):
        code, text = self.run_cli(run_eval.main, [])
        self.assertEqual(code, 0)
        lines = [l for l in text.splitlines() if l.strip()]
        self.assertIn("INVENTED FINDINGS", lines[1])

    def test_compare_offline_skips_model_columns(self):
        code, text = self.run_cli(compare_eval.main, [])
        self.assertEqual(code, 0)
        self.assertIn("skipped", text)
        self.assertIn("run with --model", text)

    def test_missing_heldout_is_a_clear_error(self):
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"heldout": None}), mock.patch("sys.stdout", out):
            self.assertEqual(run_eval.main([]), 2)
            self.assertEqual(compare_eval.main([]), 2)
        self.assertIn("heldout.py not found", out.getvalue())


if __name__ == "__main__":
    unittest.main()
