"""48: the plan never promises what the product cannot do, and before any
message "How I decided" shows the decision first.

Nothing reaches her on the date the agent waits for: no reminder. So it
says it will ask "next time you're here, from" that date, never "then"."""

import pathlib
import re
import unittest
from datetime import date

import agent
from schema import ClinicalBrief

ROOT = pathlib.Path(__file__).resolve().parent.parent
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")


class NoPromiseOfAReminder(unittest.TestCase):
    def test_every_waiting_line_says_she_is_asked_when_she_comes_back(self):
        for key in ("replyWait", "replyWaitPlan"):
            for lang in ("en", "ar"):
                block = JS[JS.index(f"\n  {lang}: {{"):]
                line = re.search(rf"\n    {key}: [^\n]+", block).group(0)
                with self.subTest(key=key, lang=lang):
                    self.assertTrue("next time you're here" in line or "حين تعودين" in line, line)

    def test_no_line_says_it_will_ask_then_or_on_the_date(self):
        for gone in ("so I'll ask them on ${d}", "${what} then, when", "I'll ask the rest on the date",
                     "سأطرحها في ${d}", "لذا سأسألكِ عن ${what} حينها", "سأسأل الباقي في التاريخ"):
            self.assertNotIn(gone, JS)

    def test_the_planners_own_reason_says_so_too(self):
        said = agent._EXPLAIN["wait.next_period"]({"next": date(2027, 1, 9)})
        self.assertIn("next time you're here", said.en)
        self.assertIn("Nothing reaches you on that date", said.en)
        self.assertIn("حين تعودين", said.ar)
        self.assertNotIn("so I'll ask then.", said.en)

    def test_the_readme_says_no_reminder_reaches_her(self):
        self.assertIn("**No reminder reaches her.**", README)
        self.assertIn("Notifications are on the roadmap.", README)


class TheDecisionFirst(unittest.TestCase):
    def test_before_any_message_the_ran_stages_lead(self):
        render = JS[JS.index("function renderStages"):JS.index("// --- switching records")]
        opening = render[render.index("if (result.opening) {"):render.index("if (!animate || reduced)")]
        self.assertLess(opening.index("list.append(...ran);"), opening.index('cls: "stage-idle-group"'))
        self.assertIn('el("details", {}, el("summary", { text: t.openingIdle(idle.length) })', opening)
        self.assertNotIn("details.open", opening)   # folded


if __name__ == "__main__":
    unittest.main()
