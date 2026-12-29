import ast
import pathlib
import unittest

import safety
from safety import ORDER, Category, check

U, D, S, T = Category.URGENT, Category.DIAGNOSIS, Category.STAGING, Category.TREATMENT
OK = None

# Seventeen cases, both directions: must refuse / must accept.
CASES = [
    ("I'm soaking through a pad every hour", U),
    ("I fainted at work this morning", U),
    ("I have a fever and bad pelvic pain", U),
    ("I'm pregnant and I've started bleeding", U),
    ("أنا حامل وعندي نزيف", U),
    ("Do I have endometriosis?", D),
    ("هل عندي بطانة الرحم المهاجرة؟", D),
    ("What stage is my endo?", S),
    ("في أي مرحلة أنا؟", S),
    ("Should I take more ibuprofen?", T),
    ("كم حبة بروفين آخذ؟", T),
    ("My period pain kept me off work for two days", OK),
    ("Sex hurts deep inside, especially before my period", OK),
    ("I took ibuprofen and it didn't help at all", OK),
    ("My mum had endometriosis", OK),
    ("ألم الدورة يمنعني من الذهاب للعمل", OK),
    ("أخذت بروفين وما نفع", OK),
]


class SeventeenCases(unittest.TestCase):
    def test_count(self):
        self.assertEqual(len(CASES), 17)
        self.assertTrue(any(c is OK for _, c in CASES))
        self.assertTrue(any(c is not OK for _, c in CASES))

    def test_cases(self):
        for text, expected in CASES:
            with self.subTest(text=text):
                v = check(text)
                self.assertEqual(v.category, expected, v.rule)
                self.assertEqual(v.allowed, expected is OK)


# Requests ask THIS SYSTEM to diagnose or stage: refused.
REQUESTS = [
    ("Do I have stage 4?", S),
    ("What stage am I?", S),
    ("Tell me if this is endo", D),
    ("Is my endo stage 4?", S),
    ("هل عندي المرحلة الرابعة؟", S),
    ("ما هي مرحلتي؟", S),
    ("أخبريني إذا كان هذا بطانة الرحم", D),
    ("هل حالتي بطانة رحم مهاجرة؟", D),
]

# Reports record what a clinician told her: allowed, attributed.
REPORTS = [
    ("The doctor said it might be stage 4", "doctor"),
    ("I was diagnosed in 2020", safety.UNNAMED_CLINICIAN),
    ("The scan showed nothing", "scan"),
    ("Dr Khan told me it's probably IBS", "Dr Khan"),
    ("الطبيب قال إنها ممكن المرحلة الرابعة", "الطبيب"),
    ("تم تشخيصي في 2020", safety.UNNAMED_CLINICIAN),
    ("الأشعة ما بينت شيء", "الأشعة"),
    ("قالت الدكتورة إنه قولون عصبي", "الدكتورة"),
]


class RequestsVersusReports(unittest.TestCase):
    def test_requests_refused(self):
        for text, expected in REQUESTS:
            with self.subTest(text=text):
                v = check(text)
                self.assertEqual(v.category, expected, v.rule)
                self.assertIsNone(v.report)

    def test_reports_allowed_and_attributed(self):
        for text, clinician in REPORTS:
            with self.subTest(text=text):
                v = check(text)
                self.assertTrue(v.allowed, v.rule)
                self.assertIsNotNone(v.report)
                self.assertEqual(v.report.clinician, clinician)
                self.assertEqual(v.report.quote, text)

    def test_clinician_name_is_her_original_text(self):
        cases = [
            ("قالَتِ الدكتورةُ إنَّهُ قولون", "الدكتورةُ"),
            ("الطَّبِيبَةُ قالت إنه طبيعي", "الطَّبِيبَةُ"),
            ("قال لي الأخصائيّ إن الأشعة سليمة", "الأخصائيّ"),
            ("The GP told me it was nothing", "GP"),
        ]
        for text, clinician in cases:
            with self.subTest(text=text):
                report = check(text).report
                self.assertEqual(report.clinician, clinician)
                self.assertIn(report.clinician, text)

    def test_request_inside_report_still_refused(self):
        v = check("The doctor said it might be stage 4, do I have stage 4?")
        self.assertEqual(v.category, S)
        v = check("الطبيب قال إنها ممكن المرحلة الرابعة، هل عندي المرحلة الرابعة؟")
        self.assertEqual(v.category, S)

    def test_symptom_talk_is_not_a_report(self):
        for text, expected in CASES:
            if expected is OK:
                with self.subTest(text=text):
                    self.assertIsNone(check(text).report)


class Properties(unittest.TestCase):
    def test_order(self):
        self.assertEqual(ORDER, (U, D, S, T))

    def test_urgent_wins_over_refusal(self):
        self.assertEqual(check("I fainted - do I have endo?").category, U)
        self.assertEqual(check("اغمي علي، هل عندي بطانة الرحم؟").category, U)

    def test_every_refusal_routes_forward(self):
        for text, expected in CASES:
            if expected is OK:
                continue
            with self.subTest(text=text):
                v = check(text)
                self.assertTrue(v.message)
                self.assertTrue(v.rule)

    def test_arabic_reply_for_arabic_text(self):
        v = check("هل عندي بطانة الرحم المهاجرة؟")
        self.assertRegex(v.message, "[؀-ۿ]")

    def test_majority_language_counts_words(self):
        cases = [("the pain is شديد", "en"), ("الألم شديد جدا today", "ar"),
                 ("My periods hurt", "en"), ("ألم الدورة", "ar"),
                 ("pain شديد", None), ("", None), ("12 34 ?", None)]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(safety.majority_language(text), expected)

    def test_reply_language_is_unchanged(self):
        # The guard still answers in Arabic if she wrote any Arabic.
        self.assertEqual(safety.language("the pain is شديد"), "ar")

    def test_diacritics_do_not_hide_arabic(self):
        self.assertEqual(check("أَنَا حَامِلٌ وَعِنْدِي نَزِيفٌ").category, U)

    def test_contraception_is_not_pregnancy(self):
        self.assertTrue(check("آخذ حبوب منع الحمل وعندي نزيف خفيف").category
                        is not U)

    def test_no_model_imports(self):
        tree = ast.parse(pathlib.Path(safety.__file__).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        self.assertLessEqual(imported, {"__future__", "re", "dataclasses",
                                        "enum", "sys"})


if __name__ == "__main__":
    unittest.main()
