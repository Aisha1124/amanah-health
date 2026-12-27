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
