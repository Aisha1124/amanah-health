"""Forbidden terms apply to the brief's OWN language, never to quotes."""

import os
import tempfile
import unittest

import generator
import safety
import store
import verifier
from brief import BriefRefused, compose, findings_section, render_brief
from schema import (HISTORY, ClinicalBrief, Finding, Presence, Section,
                    Segment, TrackedItem, Voice)

EMPTY = ClinicalBrief(())


def system(text, name="summary"):
    return Section(name, ((Segment(text),),))


def reasons(sections):
    return [p.reason for p in verifier.check_brief(sections)]


class DoneWhen(unittest.TestCase):
    def test_attributed_clinician_stage_quote_renders(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = store.connect(os.path.join(tmp, "t.db"))
            report = safety.check("The GP said it might be stage 4").report
            store.add_clinician_report(conn, "2026-03-12", report)
            text = generator.render(EMPTY, conn)
            conn.close()
        self.assertIn("  2026-03-12, GP: “The GP said it might be stage 4”", text)

    def test_system_writing_likely_endometriosis_is_refused(self):
        with self.assertRaises(BriefRefused) as caught:
            compose([findings_section(EMPTY), system("Likely endometriosis")])
        [problem] = caught.exception.problems
        self.assertEqual((problem.reason, problem.text),
                         ("brief.system_claim", "Likely endometriosis"))


class Scope(unittest.TestCase):
    def test_system_text_is_scanned_in_every_section(self):
        for name in ("findings", "count", HISTORY):
            with self.subTest(section=name):
                self.assertEqual(reasons([system("likely endometriosis", name)]),
                                 ["brief.system_claim"])

    def test_clinician_words_in_history_are_not_scanned(self):
        for words in ("said it might be stage 4", "likely endometriosis",
                      "diagnosed me with endo", "قال إنها المرحلة الرابعة"):
            with self.subTest(words=words):
                line = (Segment("2026-03-12, "),
                        Segment(words, Voice.CLINICIAN, "GP"))
                self.assertEqual(reasons([Section(HISTORY, (line,))]), [])

    def test_her_quotes_are_not_scanned(self):
        brief = ClinicalBrief((Finding(TrackedItem.DYSMENORRHOEA, Presence.REPORTED,
                                       "my periods are likely to ruin my week"),))
        self.assertIn("“my periods are likely to ruin my week”", render_brief(brief))

    def test_clinician_words_outside_history_are_refused(self):
        line = (Segment("stage 4", Voice.CLINICIAN, "GP"),)
        self.assertEqual(reasons([Section("findings", (line,))]),
                         ["brief.clinician_outside_history"])

    def test_clinician_words_need_a_clinician(self):
        for who in ("", "   "):
            with self.subTest(who=who):
                line = (Segment("stage 4", Voice.CLINICIAN, who),)
                self.assertEqual(reasons([Section(HISTORY, (line,))]),
                                 ["brief.clinician_unattributed"])

    def test_a_name_does_not_exempt_system_text(self):
        line = (Segment("likely endometriosis", Voice.SYSTEM, "GP"),)
        self.assertEqual(reasons([Section(HISTORY, (line,))]),
                         ["brief.system_claim"])

    def test_forbidden_forms(self):
        for text in ("Likely endometriosis", "STAGE 4", "Diagnosis: endo",
                     "high risk", "Probably adenomyosis", "we recommend surgery",
                     "consistent with", "she should take ibuprofen",
                     "تشخيص محتمل", "مُحْتَمَل"):
            with self.subTest(text=text):
                self.assertEqual(reasons([system(text)]), ["brief.system_claim"])

    def test_refusal_renders_nothing(self):
        with self.assertRaises(BriefRefused):
            compose([findings_section(EMPTY), system("high risk")])


class OwnLanguageIsClean(unittest.TestCase):
    def test_every_system_string_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = store.connect(os.path.join(tmp, "t.db"))
            store.add_encounter(conn, "2026-03-02", "GP (Dr A)", "painful periods",
                                "prescribed the pill", examined=True,
                                imaging=False, referred=True)
            brief = generator.generate(
                "My periods hurt every month. Sex doesn't hurt. My mum had endo.",
                use_default_model=False).brief
            generator.render(brief, conn)  # raises if any own word is forbidden
            conn.close()


if __name__ == "__main__":
    unittest.main()
