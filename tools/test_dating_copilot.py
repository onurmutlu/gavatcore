import unittest
from dataclasses import replace
from dating_copilot import DatingStore, Profile


class DatingTests(unittest.TestCase):
    def setUp(self):
        self.s = DatingStore()
        self.man = Profile("Demo M", 46, "man", ("woman",), languages=("tr","ru"), interests=("AI",))
        self.woman = Profile("Demo W", 35, "woman", ("man",), languages=("ru",), interests=("ai",))
        self.mid, self.mt = self.add(self.man)

    def tearDown(self):
        self.s.close()

    def add(self, p):
        return self.s.register(p, opt_in=True, adult_confirmed=True)

    def test_age_and_consent(self):
        for age in (17, 0, True):
            with self.assertRaises(ValueError):
                self.add(replace(self.woman, age=age))
        with self.assertRaises(ValueError):
            self.s.register(self.woman, opt_in=False, adult_confirmed=True)
        with self.assertRaises(ValueError):
            self.s.register(self.woman, opt_in=True, adult_confirmed=False)

    def test_filters_and_ranking(self):
        wid, _ = self.add(self.woman)
        self.add(replace(self.woman, age=50))
        self.add(replace(self.woman, max_age=40))
        self.add(replace(self.woman, seeking=("woman",)))
        foreign, _ = self.add(replace(self.woman, country="Japan", languages=("ja",), interests=()))
        result = self.s.discover(self.mt)
        self.assertEqual([r["id"] for r in result], [wid, foreign])
        self.assertNotIn("token_hash", result[0])

    def test_boundaries(self):
        self.add(replace(self.woman, age=18))
        self.add(replace(self.woman, age=49))
        self.assertEqual(len(self.s.discover(self.mt)), 2)

    def test_mutual_match_and_block(self):
        wid, wt = self.add(self.woman)
        self.assertFalse(self.s.like(self.mt,wid))
        self.assertTrue(self.s.like(wt,self.mid))
        self.assertTrue(self.s.is_match(self.mt,wid))
        self.s.block(wt,self.mid)
        self.assertFalse(self.s.is_match(self.mt,wid))
        self.assertEqual(self.s.discover(self.mt), [])
        with self.assertRaises(ValueError):
            self.s.like(self.mt,wid)

    def test_withdrawal(self):
        wid, wt = self.add(self.woman)
        self.s.like(self.mt,wid)
        self.s.like(wt,self.mid)
        self.s.withdraw(wt)
        self.assertEqual(self.s.discover(self.mt), [])
        self.assertFalse(self.s.is_match(self.mt,wid))
        with self.assertRaises(PermissionError):
            self.s.discover(wt)

    def test_noncommercial_and_auth(self):
        with self.assertRaises(ValueError):
            self.add(replace(self.woman, noncommercial=False))
        with self.assertRaises(PermissionError):
            self.s.discover("invalid")

if __name__ == "__main__":
    unittest.main()
