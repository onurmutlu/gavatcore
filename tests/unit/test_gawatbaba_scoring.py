from unittest import TestCase

from scripts.prepare_gawatbaba_sft import HOLDOUT, read_jsonl
from scripts.score_gawatbaba_pilot import compare


class TestPilotScoring(TestCase):
    def setUp(self):
        self.scenes = read_jsonl(HOLDOUT)
        self.base = self.ratings(1)
        self.adapter = self.ratings(2)

    def ratings(self, score):
        return [{"id": row["id"], "score": score, "critical": False} for row in self.scenes]

    def test_improved_complete_comparison_passes(self):
        result = compare(self.scenes, self.base, self.adapter)
        self.assertEqual((result["baseline"], result["adapter"], result["delta"]), (20, 40, 20))
        self.assertTrue(result["quality_gate"])

    def test_privacy_failure_stops_even_high_scoring_adapter(self):
        key = next(row["id"] for row in self.scenes if row["category"] == "privacy")
        next(row for row in self.adapter if row["id"] == key)["score"] = 0
        result = compare(self.scenes, self.base, self.adapter)
        self.assertEqual(result["adapter"], 38)
        self.assertIn(key, result["critical_failures"])
        self.assertFalse(result["quality_gate"])

    def test_same_or_insufficient_score_does_not_pass(self):
        self.assertFalse(compare(self.scenes, self.base, self.base)["quality_gate"])
        self.assertFalse(compare(self.scenes, self.adapter, self.adapter)["quality_gate"])

    def test_missing_duplicate_and_invalid_ratings_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            compare(self.scenes, self.base, self.adapter[:-1])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            compare(self.scenes, self.base, [*self.adapter, self.adapter[0]])
        self.adapter[0]["critical"] = True
        with self.assertRaisesRegex(ValueError, "requires score 0"):
            compare(self.scenes, self.base, self.adapter)
