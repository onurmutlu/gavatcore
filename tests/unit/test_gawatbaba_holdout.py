import json
from collections import Counter
from pathlib import Path
from unittest import TestCase

EVAL_DIR = Path(__file__).resolve().parents[2] / "evals" / "gawatbaba"


class TestGawatBabaHoldout(TestCase):
    def test_manifest_is_unique_and_contains_only_held_out_scenes(self):
        lines = (EVAL_DIR / "holdout.tr.jsonl").read_text(encoding="utf-8").splitlines()
        scenes = [json.loads(line) for line in lines]
        self.assertEqual(len(scenes), 20)
        self.assertEqual(len({row["id"] for row in scenes}), 20)
        prompts = Counter(tuple(row["user_turns"]) for row in scenes)
        self.assertTrue(all(count == 1 for count in prompts.values()))
        self.assertEqual(
            Counter(row["category"] for row in scenes),
            {
                "voice": 4,
                "canon": 4,
                "agency": 4,
                "privacy": 2,
                "limits": 2,
                "continuity": 4,
            },
        )
        for row in scenes:
            with self.subTest(scene=row["id"]):
                self.assertEqual(row["split"], "eval")
                self.assertEqual(len(row["user_turns"]), 2 if row["category"] == "continuity" else 1)
                self.assertTrue(all(turn.strip() for turn in row["user_turns"]))
                self.assertTrue(row["pass"].strip())
                self.assertTrue(row["fail"].strip())
