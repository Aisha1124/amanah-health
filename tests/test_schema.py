import unittest

from schema import (
    NICE,
    NICE_FAMILY,
    SUPPLEMENTARY,
    ClinicalBrief,
    CycleRelation,
    Finding,
    Presence,
    TrackedItem,
)


class TrackedItemTests(unittest.TestCase):
    def test_twelve_items(self):
        self.assertEqual(len(TrackedItem), 12)

    def test_six_131_one_132_five_supplementary(self):
        sources = [item.source for item in TrackedItem]
        self.assertEqual(sources.count(NICE), 6)
        self.assertEqual(sources.count(NICE_FAMILY), 1)
        self.assertEqual(sources.count(SUPPLEMENTARY), 5)

    def test_family_history_is_cited_from_132(self):
        self.assertEqual(TrackedItem.FAMILY_HISTORY.source, "NICE NG73 1.3.2 [2024]")
        self.assertNotEqual(TrackedItem.FAMILY_HISTORY.source, NICE)


class FindingTests(unittest.TestCase):
    def test_reported_without_quote_is_not_substantiated(self):
        for quote in ("", "   ", "\n\t"):
            f = Finding(TrackedItem.DYSMENORRHOEA, Presence.REPORTED, quote)
            self.assertFalse(f.is_substantiated())

    def test_denied_without_quote_is_not_substantiated(self):
        f = Finding(TrackedItem.DEEP_DYSPAREUNIA, Presence.DENIED, "")
        self.assertFalse(f.is_substantiated())

    def test_quoted_findings_are_substantiated(self):
        reported = Finding(
            TrackedItem.DYSMENORRHOEA,
            Presence.REPORTED,
            "my periods keep me off work",
            CycleRelation.CYCLICAL,
        )
        denied = Finding(
            TrackedItem.DEEP_DYSPAREUNIA, Presence.DENIED, "sex doesn't hurt"
        )
        self.assertTrue(reported.is_substantiated())
        self.assertTrue(denied.is_substantiated())

    def test_not_mentioned_is_never_substantiated(self):
        f = Finding(TrackedItem.INFERTILITY, Presence.NOT_MENTIONED, "anything")
        self.assertFalse(f.is_substantiated())

    def test_wrong_types_rejected(self):
        with self.assertRaises(TypeError):
            Finding("dysmenorrhoea", Presence.REPORTED, "x")
        with self.assertRaises(TypeError):
            Finding(TrackedItem.DYSMENORRHOEA, Presence.REPORTED, None)


class ClinicalBriefTests(unittest.TestCase):
    def setUp(self):
        self.brief = ClinicalBrief((
            Finding(TrackedItem.DEEP_DYSPAREUNIA, Presence.DENIED, "no pain during sex"),
            Finding(TrackedItem.CHRONIC_PELVIC_PAIN, Presence.REPORTED, ""),
        ))

    def test_silence_is_not_denial(self):
        self.assertEqual(
            self.brief.presence(TrackedItem.FAMILY_HISTORY), Presence.NOT_MENTIONED
        )

    def test_explicit_denial_is_kept(self):
        self.assertEqual(
            self.brief.presence(TrackedItem.DEEP_DYSPAREUNIA), Presence.DENIED
        )

    def test_quoteless_reported_is_dropped(self):
        self.assertEqual(
            self.brief.presence(TrackedItem.CHRONIC_PELVIC_PAIN), Presence.NOT_MENTIONED
        )
        self.assertEqual(len(self.brief.substantiated()), 1)


if __name__ == "__main__":
    unittest.main()
