import unittest

from scripts.gawatbaba_feedback import stage
from scripts.prepare_gawatbaba_sft import HOLDOUT, SOURCE, read_jsonl, split_data


class FeedbackTest(unittest.TestCase):
    def setUp(self):
        self.seed = read_jsonl(SOURCE)
        self.holdout = read_jsonl(HOLDOUT)
        self.rows = [
            {"id": f"gb-train-{501 + i}", "category": "stage" if i % 2 else "voice",
             "source": "human_rewritten_synthetic", "reviewed": True,
             "turns": [{"role": "user", "content": f"Kurmaca sahne kartı {i} hazır mı?"},
                       {"role": "assistant", "content": f"Önce {i} numaralı kartı birlikte okuruz."}]}
            for i in range(10)
        ]

    def stage(self, rows):
        return stage(rows, self.seed, self.holdout, steps=20)

    def test_replay_and_frozen_validation_and_stable_order(self):
        train, validation, stats = self.stage(self.rows)
        self.assertEqual((stats["sampled_feedback_count"], stats["replay_count"]), (10, 10))
        self.assertEqual(validation, split_data(self.seed)[1])
        self.assertEqual(len(train), 20)
        self.assertEqual(self.stage(list(reversed(self.rows))), (train, validation, stats))

    def test_reject_unreviewed_live_and_metadata(self):
        for mutation in ({"reviewed": False}, {"source": "telegram"},
                         {"sender_id": "123"}, {"reviewed": 1}):
            with self.assertRaises(ValueError):
                self.stage([{**self.rows[0], **mutation}, *self.rows[1:]])

    def test_reject_early_run(self):
        with self.assertRaises(ValueError):
            self.stage(self.rows[:9])

    def test_reject_holdout_and_existing_seed_duplicates(self):
        for prompt in (self.holdout[0]["user_turns"][0], self.seed[0]["turns"][0]["content"]):
            row = {**self.rows[0], "turns": [
                {"role": "user", "content": prompt}, self.rows[0]["turns"][1],
            ]}
            with self.assertRaises(ValueError):
                self.stage([row, *self.rows[1:]])
