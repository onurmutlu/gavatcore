"""Run without Telegram/network: python -m unittest discover -s tools -p test_social_discovery.py"""
import unittest
from social_discovery import rank

REVIEW = dict(public_group=True, adult_only_rules=True, noncommercial_rules=True,
              moderation_reviewed=True)


def row(name="examplechat", **kwargs):
    base = dict(username=name, status="ok", truncated=False, messages=100,
                messages_per_day=20, reply_share_pct=50, link_share_pct=5,
                price_share_pct=2, text="secret", sender=123)
    return base | kwargs


class DiscoveryTests(unittest.TestCase):
    def test_rank(self):
        result = rank({"groups": [row("saleschat", price_share_pct=40), row()]},
                      {"examplechat": REVIEW, "saleschat": REVIEW})
        self.assertEqual(result[0]["group"], "examplechat")
        self.assertEqual(result[1]["status"], "commercial_signals_present")
        self.assertNotIn("text", result[0])
        self.assertNotIn("sender", result[0])

    def test_non_allowlisted_ignored(self):
        self.assertEqual(rank({"groups": [row(), row("")]}, {}), [])

    def test_review_required(self):
        self.assertIsNone(rank({"groups": [row()]}, {"examplechat": {}})[0]["score"])

    def test_incomplete(self):
        self.assertEqual(rank({"groups": [row(truncated=True)]}, {"examplechat": REVIEW})[0]["status"],
                         "incomplete_sample")

    def test_small_sample(self):
        self.assertEqual(rank({"groups": [row(messages=29)]}, {"examplechat": REVIEW})[0]["status"],
                         "insufficient_sample")

    def test_bad_metrics(self):
        for value in (-1, 101, float("nan"), True, None):
            self.assertEqual(rank({"groups": [row(price_share_pct=value)]}, {"examplechat": REVIEW})[0]["status"],
                             "invalid_metrics")

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            rank({"groups": [row(), row()]}, {"examplechat": REVIEW})


if __name__ == "__main__":
    unittest.main()
