from pathlib import Path
import tempfile
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, AsyncMock

from handlers.gawatbaba_pilot import Admission, GawatBabaPilot, Mode, Outcome, RequestBudget, Route, Verdict
from handlers.reviewed_memory import ReviewedMemory
from scripts.prepare_gawatbaba_sft import HOLDOUT, read_jsonl

NORMAL = Admission(Mode.NORMAL, Verdict.NORMAL_OK)
PRIVATE = Admission(Mode.PRIVATE, Verdict.PRIVATE_OK, True, True)


def example(n=1):
    return dict(source="human_rewritten_synthetic", category="stage",
                question=f"Prova kartı {n} hangi masada?",
                answer=f"Kurgu senaryoda {n} numaralı kart sahne masasında.")


class LearningTests(IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.mem = ReviewedMemory(self.root, "gawatbaba")
        self.addCleanup(self.mem.close)
        self.q = example()["question"]
        self.remote = AsyncMock(return_value="normal")
        self.local = AsyncMock(return_value="özel")

    def pilot(self, lookup, review=lambda t,a:a.verdict):
        return GawatBabaPilot(review=review, reviewed_lookup=lookup,
                              budget=RequestBudget(1), external=self.remote, local=self.local)

    async def test_memory_skips_provider_and_quarantine_is_immediate(self):
        uid = self.mem.propose(example())
        self.assertIsNone(self.mem.lookup(self.q))
        self.mem.decide(uid, "approved")
        p = self.pilot(self.mem.lookup)
        result = await p.reply(self.q, NORMAL)
        self.assertEqual(result.route, Route.REVIEWED)
        self.assertEqual(result.text, example()["answer"])
        self.remote.assert_not_awaited()
        self.mem.decide(uid, "quarantined")
        self.assertEqual((await p.reply(self.q, NORMAL)).route, Route.EXTERNAL)
        self.assertRaises(ValueError, self.mem.decide, uid, "approved")

    async def test_no_private_or_command_lookup(self):
        lookup = Mock(side_effect=AssertionError)
        p = self.pilot(lookup)
        self.assertEqual((await p.reply(self.q, PRIVATE)).route, Route.LOCAL)
        self.assertEqual((await p.reply("/fiyat", NORMAL)).route, Route.STATIC)
        self.assertEqual((await p.reply("/bad", NORMAL)).outcome, Outcome.BLOCKED)
        self.assertEqual((await p.reply(self.q, Admission(Mode.PRIVATE,Verdict.PRIVATE_OK))).outcome, Outcome.BLOCKED)
        lookup.assert_not_called()

    async def test_review_both_directions(self):
        lookup=Mock(return_value="sakıncalı")
        p=self.pilot(lookup,lambda t,a: Verdict.BLOCK if t=="sakıncalı" else a.verdict)
        self.assertEqual((await p.reply("sakıncalı",NORMAL)).outcome, Outcome.BLOCKED)
        lookup.assert_not_called()
        self.assertEqual((await p.reply(self.q,NORMAL)).outcome, Outcome.BLOCKED)
        self.remote.assert_not_awaited()

    async def test_error_fails_closed(self):
        result=await self.pilot(Mock(side_effect=RuntimeError)).reply(self.q,NORMAL)
        self.assertEqual(result.outcome,Outcome.UNAVAILABLE)
        self.remote.assert_not_awaited()

    def test_separate_bots_and_reopen(self):
        self.mem.decide(self.mem.propose(example()),"approved")
        for bot in ("gawatbaba","other"):
            alt=ReviewedMemory(self.root,bot)
            self.addCleanup(alt.close)
            self.assertEqual(alt.lookup(self.q),example()["answer"] if bot=="gawatbaba" else None)
        self.assertRaises(ValueError,alt.candidate)
        self.assertRaises(ValueError,ReviewedMemory,self.root,"../bad")
        self.assertIsNone(self.mem.lookup("Hayır "+self.q))

    def test_no_ingestion_or_reserved_questions(self):
        for change in [dict(source="chat"),dict(user_id=3),dict(question="Eposta a@example.com"),
                       dict(question=read_jsonl(HOLDOUT)[0]["user_turns"][0]),dict(answer="/token")]:
            self.assertRaises(ValueError,self.mem.propose,example()|change)
        self.mem.lookup("asla kaydetme")
        self.assertNotIn("asla kaydetme","".join(self.mem.db.iterdump()))

    def test_candidate_and_revoke(self):
        for i in range(10):
            uid=self.mem.propose(example(i))
            self.mem.decide(uid,"approved")
        self.assertEqual(self.mem.readiness()["state"],"ready_for_candidate")
        rows,report=self.mem.candidate()
        self.assertEqual((len(rows),report["sampled_feedback_count"],report["replay_count"]),(10,10,10))
        self.mem.decide(uid,"revoked")
        self.assertEqual(self.mem.readiness()["state"],"collecting")
        self.assertRaises(ValueError,self.mem.candidate)
