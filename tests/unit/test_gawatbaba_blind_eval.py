import unittest

from scripts.eval_gawatbaba_lora import blind, transcript, unblind
from scripts.prepare_gawatbaba_sft import HOLDOUT, read_jsonl


class BlindEvalTest(unittest.TestCase):
    def setUp(self):
        self.scenes = read_jsonl(HOLDOUT)
        base = {s["id"]: ["first arm"] for s in self.scenes}
        adapted = {s["id"]: ["second arm"] for s in self.scenes}
        self.public, self.key = blind(self.scenes, base, adapted, lambda xs: xs.reverse())
        self.ratings = [
            {"id": sid, "side": label, "score": 1 if label == base_label else 2, "critical": False}
            for sid, base_label in self.key.items() for label in ("A", "B")
        ]

    def test_balanced_and_scores_correctly(self):
        self.assertEqual(list(self.key.values()).count("A"), 10)
        self.assertEqual(list(self.public[0]["answers"]), ["A", "B"])
        self.assertEqual(self.public[0]["answers"][self.key[self.public[0]["id"]]], ["first arm"])
        result = unblind(self.scenes, self.key, self.ratings)
        self.assertEqual((result["baseline"], result["adapter"]), (20, 40))
        self.assertTrue(result["quality_gate"])

    def test_missing_and_duplicate_fail_closed(self):
        for rows in (self.ratings[:-1], self.ratings[:-1] + self.ratings[:1]):
            with self.assertRaises(ValueError):
                unblind(self.scenes, self.key, rows)

    def test_histories_are_separate(self):
        def generate(label):
            def reply(history):
                past = [m["content"] for m in history if m["role"] == "assistant"]
                self.assertTrue(all(answer == label for answer in past))
                return {"text": label, "ended": True}
            return reply

        self.assertEqual(len(transcript(["first", "second"], generate("base"))), 2)
        self.assertEqual(len(transcript(["first", "second"], generate("adapted"))), 2)
