import unittest
from unittest.mock import patch

from scripts import train_gawatbaba_lora as pilot


class TestLoRAPreflight(unittest.TestCase):
    def test_mask_excludes_prompt_and_keeps_answer(self):
        self.assertEqual(
            pilot.make_labels([1, 3, 4, 2], [0, 0, 1, 1]),
            [pilot.IGNORE, pilot.IGNORE, 4, 2],
        )

    def test_bad_masks_and_oversized_examples_fail_closed(self):
        cases = [
            ([1, 2], [0, 0]),
            ([1, 2], [1, 1]),
            ([1, 2], [0, 2]),
            ([1, 2], [0, 1, 1]),
            ([1] * 257, [0] * 256 + [1]),
        ]
        for ids, mask in cases:
            with self.subTest(length=len(ids), mask=mask[:3]), self.assertRaises(ValueError):
                pilot.make_labels(ids, mask)

    def test_target_rules_never_match_the_vision_encoder(self):
        self.assertIsNotNone(pilot.TARGET.fullmatch("model.language_model.layers.0.mlp.up_proj"))
        self.assertIsNotNone(pilot.TARGET.fullmatch("model.layers.0.self_attn.q_proj"))
        self.assertIsNone(pilot.TARGET.fullmatch("model.visual.layers.0.mlp.up_proj"))

    def test_missing_local_model_stops_before_training(self):
        with patch("sys.argv", ["pilot", "--run"]), patch.object(pilot, "gpu_train") as start:
            with self.assertRaises(SystemExit) as exc:
                pilot.main()
            self.assertEqual(exc.exception.code, 2)
            start.assert_not_called()
