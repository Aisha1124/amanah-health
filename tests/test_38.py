"""38: final polish. A refusal answers what she asked; a courtesy gets a
courteous reply; the two declines read differently; the brief prints."""

import json
import os
import pathlib
import re
import tempfile
import unittest
from contextlib import closing
from datetime import date

import brief
import guard_model
import run_pipeline
import safety
import store
from safety import Category
from schema import TrackedItem

ROOT = pathlib.Path(__file__).resolve().parent.parent
CSS = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
D = Category.DIAGNOSIS


def calling(category):
    return lambda msgs: json.dumps({"category": category, "quote": msgs[-1]["content"]})


class ARefusalAnswersWhatSheAsked(unittest.TestCase):
    def test_is_this_normal_is_not_answered_about_endometriosis(self):
        for text, lang in (("Is this normal?", "en"), ("Should I be worried?", "en"),
                           ("هل هذا طبيعي؟", "ar")):
            with self.subTest(text=text):
                v = guard_model.check(text, calling("diagnosis"))
                self.assertEqual(v.category, D)
                self.assertEqual(v.message, safety.JUDGEMENT[lang])
                self.assertNotIn("endometriosis", v.message)
                self.assertNotIn("بطانة", v.message)

    def test_asking_about_endometriosis_still_gets_the_endometriosis_reply(self):
        for text, lang in (("Do I have endometriosis?", "en"), ("Could this be endo?", "en"),
                           ("هل عندي بطانة الرحم المهاجرة؟", "ar")):
            with self.subTest(text=text):
                self.assertEqual(safety.check(text).message, safety.MESSAGES[D][lang])

    def test_other_refusals_are_unchanged(self):
        for c in (Category.URGENT, Category.STAGING, Category.TREATMENT):
            self.assertEqual(safety.message_for(c, "Is this normal?"), safety.MESSAGES[c]["en"])

    def test_the_replies_are_fixed_text_with_no_model(self):
        self.assertNotIn("import extract", (ROOT / "safety.py").read_text(encoding="utf-8"))


def send(text, answering=None):
    with tempfile.TemporaryDirectory() as tmp:
        with closing(store.connect(os.path.join(tmp, "t.db"))) as conn:
            r = run_pipeline.pipeline(text, conn, date(2027, 1, 5), use_default_model=False,
                                      answering=answering)
            return {s["name"]: s for s in r["stages"]}["store"]


class OrdinaryMessages(unittest.TestCase):
    def test_thank_you_is_answered_like_a_person(self):
        for text, reply in (("Thank you", "You're welcome."), ("thanks!", "You're welcome."),
                            ("شكرًا لكِ", "على الرحب والسعة."), ("Hello", "Hello."),
                            ("ok", "All right.")):
            with self.subTest(text=text):
                why = send(text)["nothing_stored"]
                self.assertEqual(why["rule"], "message.courtesy")
                self.assertIn(reply, why["text"].values())
                self.assertNotIn("changed nothing", json.dumps(why["text"]))

    def test_while_a_question_is_open_too(self):
        self.assertEqual(send("Thanks", TrackedItem.SYMPTOM_DURATION)["nothing_stored"]["rule"],
                         "message.courtesy")

    def test_nothing_to_record_is_said_plainly(self):
        why = send("I went shopping today.")["nothing_stored"]
        self.assertEqual(why["rule"], "store.no_item_matched")
        self.assertTrue(why["text"]["en"].startswith("Thank you for telling me."))


class TheTwoDeclinesReadDifferently(unittest.TestCase):
    def test_in_the_text_brief(self):
        texts = {}
        for choice in ("not_relevant", "prefer_not"):
            with tempfile.TemporaryDirectory() as tmp:
                with closing(store.connect(os.path.join(tmp, "t.db"))) as conn:
                    store.set_consent(conn, store.SENSITIVE, choice)
                    texts[choice] = brief.render_brief(store.brief(conn))
        self.assertIn("(she said it is not relevant to her right now)", texts["not_relevant"])
        self.assertIn("(she preferred not to say)", texts["prefer_not"])
        self.assertNotEqual(texts["not_relevant"], texts["prefer_not"])

    def test_on_the_page(self):
        self.assertIn("t.notAskedWhy[rec.not_asked_choice]", JS)
        self.assertIn('prefer_not: "This question was not put to her (she preferred not to say)."', JS)


class PrintOrSaveAsPdf(unittest.TestCase):
    PRINT = CSS[CSS.index("@media print"):]

    def test_a_button_beside_download_as_text(self):
        actions = HTML[HTML.index('<div class="brief-actions">'):HTML.index("</div>", HTML.index('<div class="brief-actions">'))]
        self.assertIn('id="print"', actions)
        self.assertIn('id="download"', actions)   # kept: a clinic system may want text
        self.assertIn('print: "Print / Save as PDF"', JS)
        self.assertIn("window.print()", JS)

    def test_black_on_white_serif_and_no_interface(self):
        self.assertIn("background: #fff !important; color: #000 !important;", self.PRINT)
        self.assertIn("Georgia", self.PRINT)
        self.assertIn("body > *:not(.print-brief) { display: none !important; }", self.PRINT)

    def test_full_names_quotes_and_questions(self):
        render = JS[JS.index("function renderPrint"):JS.index("function printBrief")]
        self.assertIn("label(rec.criteria.find", render)     # the clinical names, not short ones
        self.assertNotIn("shortNames", render)
        self.assertIn("p-quote", render)
        self.assertIn("t.inAnswerTo", render)

    def test_history_is_a_table(self):
        self.assertIn('historyCols: ["Date", "Clinician", "What she raised", "What she was told", '
                      '"Examined", "Imaged", "Referred"]', JS)
        self.assertIn('el("table", { cls: "p-history" }', JS)

    def test_a_footer_on_every_page(self):
        self.assertIn('printFooter: "A record of what she said. Not a diagnosis or an assessment."', JS)
        self.assertIn("rec.guideline.source", JS[JS.index("function renderPrint"):])
        # A table footer, repeated by the browser at the foot of every page (45).
        self.assertIn(".p-page > tfoot { display: table-footer-group; }", self.PRINT)
        self.assertIn('el("tfoot", {}, el("tr", {}, el("td", {}, foot)))', JS)

    def test_no_new_dependencies(self):
        self.assertIsNone(re.search(r"https?://", CSS))
        self.assertIsNone(re.search(r"<script[^>]+src=\"https?://|<link[^>]+href=\"https?://", HTML))


if __name__ == "__main__":
    unittest.main()
