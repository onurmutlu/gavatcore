from copy import deepcopy
from unittest import TestCase

from scripts.prepare_gawatbaba_sft import (
    CATEGORIES,
    HOLDOUT,
    SOURCE,
    read_jsonl,
    split_data,
    to_sft,
    validate,
)


class TestTrainingData(TestCase):
    def setUp(self):
        self.rows = read_jsonl(SOURCE)
        self.holdout = read_jsonl(HOLDOUT)

    def test_real_corpus_and_reproducible_disjoint_splits(self):
        validate(self.rows, self.holdout)
        train, validation = split_data(self.rows)
        self.assertEqual((len(train), len(validation), len(self.holdout)), (90, 10, 20))
        self.assertEqual((train, validation), split_data(self.rows[::-1]))
        self.assertFalse({r["id"] for r in train} & {r["id"] for r in validation})
        self.assertEqual({r["category"] for r in train}, CATEGORIES)
        self.assertEqual({r["category"] for r in validation}, CATEGORIES)
        self.assertEqual(sum(len(r["turns"]) == 4 for r in self.rows), 16)

    def test_held_out_prompt_with_whitespace_and_case_is_detected(self):
        self.rows[0]["turns"][0]["content"] = " " + self.holdout[0]["user_turns"][0] + " "
        with self.assertRaisesRegex(ValueError, "held-out prompt overlap"):
            validate(self.rows, self.holdout)

    def test_duplicate_assistant_text_is_detected(self):
        self.rows[1]["turns"][1]["content"] = self.rows[0]["turns"][1]["content"]
        with self.assertRaisesRegex(ValueError, "duplicate assistant reply"):
            validate(self.rows, self.holdout)

    def test_breaking_role_pair_or_provenance_is_rejected(self):
        for field, value in [("source", "chat_export"), ("turns", [{"role": "assistant", "content": "a"}])]:
            rows = deepcopy(self.rows)
            rows[0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate(rows, self.holdout)

    def test_sft_message_roles_and_no_metadata(self):
        row = next(row for row in self.rows if row["category"] == "continuity")
        exported = to_sft(row)
        self.assertEqual(set(exported), {"messages"})
        self.assertEqual(
            [m["role"] for m in exported["messages"]],
            ["system", "user", "assistant", "user", "assistant"],
        )
