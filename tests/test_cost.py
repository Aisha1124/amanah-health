"""Token usage is read from each API response; --cost prices a run."""

import io
import json
import os
import tempfile
import unittest
from unittest import mock

import extract
import guard_model
import run_pipeline
from extract import Usage


def response(content: dict, usage: dict | None = None):
    """A fake HTTP response shaped like OpenAI's chat completions reply."""
    body = {"choices": [{"message": {"content": json.dumps(content)}}]}
    if usage is not None:
        body["usage"] = usage
    resp = mock.MagicMock()
    resp.__enter__.return_value = io.BytesIO(json.dumps(body).encode("utf-8"))
    return resp


EMPTY = {"category": "none", "quote": "", "findings": []}


class TokenLogging(unittest.TestCase):
    def setUp(self):
        extract.reset_usage()
        self.model = extract.openai_model("sk-test")

    def test_each_response_is_logged_with_its_tokens(self):
        with mock.patch("urllib.request.urlopen", return_value=response(
                EMPTY, {"prompt_tokens": 120, "completion_tokens": 15})), \
                self.assertLogs("amanah.tokens", "INFO") as logs:
            self.model(extract.build_messages("My periods hurt."))
        self.assertEqual(extract.USAGE, [Usage("extract", 120, 15, True)])
        self.assertIn("extract: prompt_tokens=120 completion_tokens=15", logs.output[0])

    def test_guard_calls_are_labelled_guard(self):
        with mock.patch("urllib.request.urlopen", return_value=response(
                EMPTY, {"prompt_tokens": 80, "completion_tokens": 9})):
            guard_model.check("My periods hurt.", self.model)
        self.assertEqual(extract.USAGE, [Usage("guard", 80, 9, True)])

    def test_unknown_prompt_is_other(self):
        with mock.patch("urllib.request.urlopen", return_value=response(
                EMPTY, {"prompt_tokens": 5, "completion_tokens": 1})):
            self.model([{"role": "system", "content": "something else"},
                        {"role": "user", "content": "hi"}])
        self.assertEqual(extract.USAGE[0].source, "other")

    def test_missing_or_malformed_usage_never_crashes(self):
        for usage in (None, {}, {"prompt_tokens": "lots"}, {"prompt_tokens": -3},
                      {"prompt_tokens": None, "completion_tokens": 4}):
            with self.subTest(usage=usage):
                extract.reset_usage()
                with mock.patch("urllib.request.urlopen",
                                return_value=response(EMPTY, usage)):
                    self.model(extract.build_messages("My periods hurt."))
                [u] = extract.USAGE
                self.assertGreaterEqual(u.prompt_tokens, 0)
                self.assertEqual(u.reported, isinstance(usage, dict))

    def test_a_failed_call_records_nothing(self):
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError):
            result = extract.extract("My periods hurt every month.", model=self.model)
        self.assertFalse(result.used_model)
        self.assertEqual(extract.USAGE, [])


class CostReport(unittest.TestCase):
    def test_prices(self):
        text = run_pipeline.cost_report([Usage("extract", 1_000_000, 0, True)])
        self.assertIn("cost: $0.150000", text)
        text = run_pipeline.cost_report([Usage("guard", 0, 1_000_000, True)])
        self.assertIn("cost: $0.600000", text)

    def test_totals_and_calls_by_source(self):
        text = run_pipeline.cost_report([Usage("guard", 100, 10, True),
                                         Usage("guard", 200, 20, True),
                                         Usage("extract", 1000, 300, True)])
        self.assertIn("calls: 3 (extract 1, guard 2)", text)
        self.assertIn("prompt tokens: 1,300   completion tokens: 330   total: 1,630", text)
        # 1300 * 0.15e-6 + 330 * 0.60e-6 = 0.000195 + 0.000198
        self.assertIn("cost: $0.000393", text)

    def test_no_calls_costs_nothing(self):
        self.assertIn("no model calls this run: $0.00", run_pipeline.cost_report([]))

    def test_unreported_usage_is_flagged(self):
        text = run_pipeline.cost_report([Usage("extract", 0, 0, False)])
        self.assertIn("reported no usage", text)


class CostFlag(unittest.TestCase):
    def run_main(self, argv, urlopen):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}), \
                mock.patch("eval_guard.load_env"), \
                mock.patch("urllib.request.urlopen", side_effect=urlopen), \
                mock.patch("sys.stdout", out):
            code = run_pipeline.main(argv + ["--db", os.path.join(tmp, "t.db"),
                                             "--today", "2027-01-05"])
        return code, out.getvalue()

    def test_cost_sums_every_call_of_the_run(self):
        calls = []

        def urlopen(req, timeout):
            calls.append(req)
            return response(EMPTY, {"prompt_tokens": 100, "completion_tokens": 10})

        code, text = self.run_main(["--cost", "My periods hurt. Sex hurts deep inside."],
                                   urlopen)
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 3)  # guard x2 sentences, extract x1
        self.assertIn("== cost", text)
        self.assertIn("calls: 3 (extract 1, guard 2)", text)
        self.assertIn("prompt tokens: 300   completion tokens: 30   total: 330", text)
        self.assertIn("cost: $0.000063", text)  # 300*0.15e-6 + 30*0.60e-6

    def test_without_the_flag_nothing_is_printed(self):
        _, text = self.run_main(["My periods hurt."], lambda req, timeout: response(
            EMPTY, {"prompt_tokens": 1, "completion_tokens": 1}))
        self.assertNotIn("== cost", text)

    def test_cost_is_printed_even_after_an_urgent_stop(self):
        code, text = self.run_main(["--cost", "I fainted at work today."],
                                   lambda req, timeout: response(
                                       EMPTY, {"prompt_tokens": 50, "completion_tokens": 5}))
        self.assertEqual(code, 2)
        self.assertIn("== cost", text)
        self.assertIn("calls: 1 (guard 1)", text)

    def test_no_model_costs_nothing(self):
        _, text = self.run_main(["--cost", "--no-model", "My periods hurt."],
                                lambda req, timeout: self.fail("network used"))
        self.assertIn("no model calls this run: $0.00", text)


if __name__ == "__main__":
    unittest.main()
