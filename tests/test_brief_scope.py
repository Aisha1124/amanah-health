"""Forbidden terms apply to the brief's OWN language, never to quotes."""

import os
import tempfile
import unittest
from contextlib import closing

import generator
import safety
import store
import verifier
import views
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


class GuidelineReference(unittest.TestCase):
    HEADING = "NICE NG73 criteria for suspected endometriosis"
    SOURCE = ("NICE guideline NG73, Endometriosis: diagnosis and management, "
              "recommendations 1.3.1 and 1.3.2. Published September 2017, "
              "last updated "
              "November 2024.")

    SOURCE_AR = ("إرشادات NICE رقم NG73، الانتباذ البطاني الرحمي: التشخيص والتدبير، "
                 "التوصيتان 1.3.1 و1.3.2. نُشرت في سبتمبر 2017، وآخر تحديث في نوفمبر 2024.")

    def test_allowlist_is_exactly_the_heading_and_source(self):
        self.assertEqual(verifier.GUIDELINE_REFERENCES,
                         {self.HEADING, self.SOURCE, self.SOURCE_AR})

    def test_arabic_source_is_the_one_the_page_is_given(self):
        import brief
        self.assertEqual(brief.NG73_SOURCE_AR, self.SOURCE_AR)
        with tempfile.TemporaryDirectory() as tmp:
            with closing(store.connect(os.path.join(tmp, "t.db"))) as conn:
                self.assertEqual(views.record(conn)["guideline"]["source_ar"], self.SOURCE_AR)

    def test_arabic_source_would_fail_without_the_allowlist(self):
        norm = safety.normalise(self.SOURCE_AR)
        for word in ("تشخيص", "انتباذ"):
            self.assertIn(word, norm)
        self.assertTrue(verifier.FORBIDDEN.search(norm))
        self.assertEqual(reasons([system(self.SOURCE_AR, "count")]), [])

    def test_any_other_arabic_sentence_with_those_words_is_refused(self):
        for text in ("التشخيص", "تشخيص محتمل",
                     "لديها " + self.SOURCE_AR,
                     self.SOURCE_AR + " محتمل",
                     self.SOURCE_AR + " ",
                     self.SOURCE_AR.replace("نُشرت", "نشرت"),
                     "الانتباذ البطاني الرحمي: التشخيص والتدبير",
                     "إرشادات NICE رقم NG73، الانتباذ البطاني الرحمي: التشخيص والتدبير"):
            with self.subTest(text=text):
                self.assertEqual(reasons([system(text, "count")]),
                                 ["brief.system_claim"])

    def test_arabic_source_beside_a_claim_does_not_cover_it(self):
        line = (Segment(self.SOURCE_AR), Segment("تشخيص"))
        self.assertEqual(reasons([Section("count", (line,))]), ["brief.system_claim"])

    def test_cites_131_for_the_six_and_132_for_family_history(self):
        brief = generator.generate("My mum had endometriosis. My periods hurt "
                                   "every month.", use_default_model=False).brief
        lines = generator.render(brief).splitlines()
        self.assertIn(self.SOURCE, lines)
        self.assertIn("NICE NG73 1.3.1 items: 1 of 6 reported, 0 denied, "
                      "5 not mentioned. A count of what she said, not an "
                      "assessment.", lines)
        self.assertIn("NICE NG73 1.3.2 [2024], family history: reported. "
                      "Listed separately; not part of the 1.3.1 count.", lines)
        # In the findings, family history sits under its own citation.
        at = lines.index("NICE NG73 1.3.2 [2024], listed separately from the "
                         "1.3.1 count:")
        self.assertEqual(lines[at + 1], "- Family history:")
        self.assertEqual(lines[at + 2], "    reported, “My mum had endometriosis”")
        # The six 1.3.1 items are all under 1.3.1: one reported, the other
        # five named together on the "not mentioned yet" line.
        six = "\n".join(lines[lines.index("NICE NG73 1.3.1:") + 1:at])
        from schema import NICE, TrackedItem
        for item in (i for i in TrackedItem if i.source == NICE):
            self.assertEqual(six.count(item.label), 1, item)
        self.assertIn("- Period-related pain affecting daily activities and quality of life:", six)
        self.assertEqual(six.count("- Not mentioned yet: "), 1)

    def test_family_history_never_enters_the_131_count(self):
        brief = generator.generate("My mum had endometriosis.",
                                   use_default_model=False).brief
        self.assertIn("0 of 6 reported, 0 denied, 6 not mentioned",
                      generator.render(brief))

    def test_brief_renders_with_explicit_ng73_reference(self):
        text = generator.render(EMPTY)
        lines = text.splitlines()
        self.assertIn(self.HEADING, lines)
        self.assertIn(self.SOURCE, lines)
        self.assertLess(lines.index(self.HEADING),
                        lines.index(next(l for l in lines if "items:" in l)))

    def test_references_would_fail_without_the_allowlist(self):
        for ref in (self.HEADING, self.SOURCE):
            with self.subTest(ref=ref):
                self.assertIn(ref, verifier.GUIDELINE_REFERENCES)
                self.assertTrue(verifier.FORBIDDEN.search(safety.normalise(ref)))
                self.assertEqual(reasons([system(ref, "count")]), [])

    def test_only_an_exact_whole_segment_is_exempt(self):
        for text in (self.HEADING + ": likely",
                     "She has " + self.HEADING,
                     self.HEADING.lower(),
                     self.HEADING + " ",
                     "NICE NG73 criteria for suspected endometriosis met"):
            with self.subTest(text=text):
                self.assertEqual(reasons([system(text, "count")]),
                                 ["brief.system_claim"])

    def test_a_reference_beside_a_claim_does_not_cover_it(self):
        line = (Segment(self.HEADING), Segment(": likely"))
        self.assertEqual(reasons([Section("count", (line,))]),
                         ["brief.system_claim"])

    def test_allowlist_is_fixed(self):
        self.assertIsInstance(verifier.GUIDELINE_REFERENCES, frozenset)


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
