from types import SimpleNamespace
import unittest

from lale_telethon.safety import (
    age_decision,
    local_hard_stop,
    moderation_decision,
    split_bubbles,
)


class FakeCategories:
    def __init__(self, values):
        self.values = values

    def model_dump(self):
        return self.values


def moderation(values):
    return SimpleNamespace(
        results=[SimpleNamespace(categories=FakeCategories(values))]
    )


class SafetyTests(unittest.TestCase):
    def test_age_gate(self):
        self.assertEqual(age_decision("evet 46 yaşındayım"), "adult")
        self.assertEqual(age_decision("17 yaşındayım"), "minor")
        self.assertEqual(age_decision("saat 23 gibi"), "unknown")

    def test_local_minor_sexual_stop(self):
        self.assertTrue(local_hard_stop("17 yaş çocukla cinsel sohbet"))
        self.assertFalse(local_hard_stop("46 yaşındayım ve sohbet ediyorum"))

    def test_bubble_split(self):
        self.assertEqual(
            split_bubbles("selam ||| nasılsın ||| günün nasıl? ||| fazla"),
            ["selam", "nasılsın", "günün nasıl?"],
        )

    def test_moderation(self):
        self.assertEqual(
            moderation_decision(moderation({"sexual/minors": True})),
            "hard-stop",
        )
        self.assertEqual(
            moderation_decision(moderation({"sexual": True}), block_sexual=True),
            "soft-stop",
        )


if __name__ == "__main__":
    unittest.main()
