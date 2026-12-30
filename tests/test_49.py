"""49: the cost figure is measured and recorded, and CI runs the suite.

The README's cost per narrative must be the one in cost_measured.txt, which
measure_cost.py writes from the API's own token counts. If either changes
without the other, this fails."""

import pathlib
import re
import unittest

import run_pipeline

ROOT = pathlib.Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
RECORD = (ROOT / "cost_measured.txt").read_text(encoding="utf-8")
WORKFLOW = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")


def value(key):
    return re.search(rf"^{key}=(\S+)$", RECORD, re.M).group(1)


class TheCostIsRecorded(unittest.TestCase):
    def test_the_record_adds_up(self):
        prompt, completion = int(value("PROMPT_TOKENS")), int(value("COMPLETION_TOKENS"))
        usd = prompt * run_pipeline.PRICE_INPUT + completion * run_pipeline.PRICE_OUTPUT
        self.assertEqual(f"{usd:.6f}", value("USD"))
        self.assertEqual(value("UNREPORTED"), "0")   # every call reported its usage

    def test_it_is_three_sentences_through_both_model_steps(self):
        narrative = re.search(r"^narrative: (.+)$", RECORD, re.M).group(1)
        self.assertEqual(len(run_pipeline.sentences(narrative)), 3)
        self.assertEqual(int(value("CALLS")), 4)     # a guard call per sentence, one extract
        self.assertIn("calls: 4 (extract 1, guard 3)", RECORD)

    def test_the_readme_cites_the_measured_figure_and_the_file(self):
        row = next(line for line in README.splitlines() if line.startswith("| Cost per narrative"))
        self.assertIn(f"**${value('USD')}**", row)
        self.assertIn("cost_measured.txt", row)
        self.assertIn("measure_cost.py", row)
        commit = re.search(r"at commit (\w+)", RECORD).group(1)
        self.assertIn(commit, row)

    def test_no_unsourced_cost_figure_is_left(self):
        figures = set(re.findall(r"\$0\.\d{6}", README))
        self.assertEqual(figures, {f"${value('USD')}"})

    def test_the_script_is_the_same_narrative(self):
        import measure_cost
        self.assertIn(f"narrative: {measure_cost.NARRATIVE}", RECORD)


class TheTestCountIsTheRealOne(unittest.TestCase):
    """49a: the README's test count is the number of tests the suite
    collects, in both places it is stated. Adding or removing a test without
    updating the README fails here."""

    def test_the_readme_states_the_collected_count(self):
        # As `python -m unittest discover -s tests` collects them (tests/ is
        # the top level: it has no __init__.py).
        collected = unittest.TestLoader().discover(str(ROOT / "tests")).countTestCases()
        stated = re.findall(r"\| Tests \| \*\*(\d+)\*\*|\| `tests/` \| (\d+) tests", README)
        numbers = [int(a or b) for a, b in stated]
        self.assertEqual(len(numbers), 2, "the README states the count in two places")
        self.assertEqual(numbers, [collected, collected])


class CI(unittest.TestCase):
    def test_every_push_runs_the_suite_with_no_key(self):
        self.assertRegex(WORKFLOW, r"(?m)^on:\n  push:")
        self.assertIn("uses: actions/checkout@v4", WORKFLOW)
        self.assertIn("uses: actions/setup-python@v5", WORKFLOW)
        self.assertIn('OPENAI_API_KEY: ""', WORKFLOW)
        self.assertIn("run: python -m unittest discover -s tests", WORKFLOW)

    def test_the_badge_is_at_the_top_of_the_readme(self):
        top = README.splitlines()[:4]
        self.assertTrue(any("actions/workflows/tests.yml/badge.svg" in line for line in top))


if __name__ == "__main__":
    unittest.main()
