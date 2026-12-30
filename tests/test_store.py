import os
import sqlite3
import tempfile
import unittest

import safety
import store
from schema import CycleRelation, Finding, Presence, TrackedItem


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "test.db")
        self.conn = store.connect(self.path)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_wal_mode(self):
        mode = self.conn.execute("PRAGMA journal_mode").fetchone()[0]
        self.assertEqual(mode, "wal")

    def test_path_from_env(self):
        env_path = os.path.join(self.tmp.name, "env.db")
        old = os.environ.get("AMANAH_DB")
        os.environ["AMANAH_DB"] = env_path
        try:
            store.connect().close()
        finally:
            if old is None:
                os.environ.pop("AMANAH_DB")
            else:
                os.environ["AMANAH_DB"] = old
        self.assertTrue(os.path.exists(env_path))

    def test_three_encounters_render(self):
        store.add_encounter(self.conn, "2024-03-02", "Dr A", "painful periods",
                            "told it is normal", False, False, False)
        store.add_encounter(self.conn, "2024-07-15", "Dr B", "pain during sex",
                            "prescribed the pill", True, False, False)
        store.add_encounter(self.conn, "2024-11-12", "Dr C", "monthly pain",
                            "come back if worse", None, False, False)
        self.assertEqual(len(store.encounters(self.conn)), 3)
        text = store.dismissal_summary(self.conn)
        self.assertIn("Raised at 3 appointments since Mar 2024", text)
        self.assertIn("examined 1 (1 not recorded)", text)
        self.assertIn("imaged 0", text)
        self.assertIn("referred 0", text)
        self.assertIn("Dr C", text)
        self.assertLess(len(text.split()), 30)

    def test_empty_summary(self):
        self.assertEqual(store.dismissal_summary(self.conn),
                         "No appointments recorded.")

    def test_rows_cannot_change(self):
        store.add_period_start(self.conn, "2024-01-01")
        store.add_entry(self.conn, "2024-01-01", Finding(
            TrackedItem.DYSMENORRHOEA, Presence.REPORTED, "my periods hurt"))
        store.add_encounter(self.conn, "2024-01-02", "Dr A", "pain", "none")
        store.set_female_clinician_preference(self.conn, True)
        store.set_consent(self.conn, store.SENSITIVE, "prefer_not")
        store.set_about(self.conn, "age", "21")
        for table in store.TABLES:
            for sql in (f"UPDATE {table} SET id = id",
                        f"DELETE FROM {table}"):
                with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                    self.conn.execute(sql)

    def test_correction_keeps_both(self):
        first = store.add_encounter(self.conn, "2024-03-02", "Dr A",
                                    "pain", "nothing done")
        store.add_encounter(self.conn, "2024-03-02", "Dr A", "pain",
                            "nothing done", examined=True, supersedes=first)
        current = store.encounters(self.conn)
        self.assertEqual(len(current), 1)
        self.assertTrue(current[0].examined)
        total = self.conn.execute("SELECT COUNT(*) FROM encounters").fetchone()[0]
        self.assertEqual(total, 2)

    def test_report_routes_to_encounters_not_entries(self):
        for text in ("The doctor said it might be stage 4",
                     "الأشعة ما بينت شيء"):
            report = safety.check(text).report
            store.add_clinician_report(self.conn, "2024-05-01", report)
        encs = store.encounters(self.conn)
        self.assertEqual([e.clinician for e in encs], ["doctor", "الأشعة"])
        self.assertEqual(encs[0].outcome, "The doctor said it might be stage 4")
        self.assertIsNone(encs[0].examined)
        entries = self.conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        self.assertEqual(entries, 0)
        self.assertIn("2 appointments since May 2024, raised at 0",
                      store.dismissal_summary(self.conn))

    def test_unsubstantiated_entry_dropped(self):
        f = Finding(TrackedItem.DYSMENORRHOEA, Presence.REPORTED, "")
        self.assertIsNone(store.add_entry(self.conn, "2024-01-01", f))

    def test_brief_shows_latest(self):
        item = TrackedItem.DEEP_DYSPAREUNIA
        store.add_entry(self.conn, "2024-01-01",
                        Finding(item, Presence.DENIED, "sex is fine"))
        store.add_entry(self.conn, "2024-02-01",
                        Finding(item, Presence.REPORTED, "it hurts deep inside",
                                CycleRelation.CYCLICAL))
        brief = store.brief(self.conn)
        self.assertEqual(brief.presence(item), Presence.REPORTED)
        self.assertEqual(brief.presence(TrackedItem.INFERTILITY),
                         Presence.NOT_MENTIONED)

    def test_preference_latest(self):
        self.assertIsNone(store.requests_female_clinician(self.conn))
        store.set_female_clinician_preference(self.conn, True)
        store.set_female_clinician_preference(self.conn, False)
        self.assertFalse(store.requests_female_clinician(self.conn))


if __name__ == "__main__":
    unittest.main()
