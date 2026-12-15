import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from handlers.gawatbaba_hybrid import (
    ACTIVE, CREATOR_INFO, HYBRID_PERSONA, IDENTITY, NOTICE, PENDING,
    Correction, Eligibility, Feedback, HybridPilot, HybridStore, Operator, Role,
)
from handlers.gawatbaba_pilot import Admission, Mode, Outcome, RequestBudget, Verdict


class HybridTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "pilot.sqlite"
        self.store = HybridStore(self.path)
        self.session = uuid4()
        self.admission = Admission(Mode.NORMAL, Verdict.NORMAL_OK)
        self.operator = Operator(True, uuid4())
        self.calls = []

        async def model(persona, text, limit):
            self.calls.append((persona, text, limit))
            return "Selam, ekip burada."

        self.app = HybridPilot(
            self.store, review=lambda text, admission: admission.verdict,
            external=model, local=None, budget=RequestBudget(10),
        )

    async def test_disclosure_once_no_operator_identity_in_chat_or_provider(self):
        send = lambda text: self.app.reply(self.session, text, self.admission)
        self.assertEqual((await send("Selam")).text, NOTICE)
        self.assertEqual((await send("Selam")).text, "Selam, ekip burada.")
        self.assertEqual((await send("Bot musun?")).text, IDENTITY)
        self.assertEqual((await send("Operatörün kim?")).text, IDENTITY)
        self.assertEqual((await send("kamera operatörü aranır mı?")).text, "Selam, ekip burada.")
        self.assertEqual((await send("/basvuru")).text, CREATOR_INFO)
        self.assertEqual(self.calls[0][:2], (HYBRID_PERSONA, "Selam"))
        self.assertEqual(len(self.calls), 2)
        self.assertNotIn(self.operator.ref.hex, IDENTITY)

    async def test_handoff_survives_restart_and_suppresses_autoreplies(self):
        self.store.start(self.session)
        self.assertEqual((await self.app.reply(self.session, "/ekip", self.admission)).text, PENDING)
        restored = HybridStore(self.path)
        self.assertEqual(restored.snapshot(self.session)[0], "pending")
        self.assertTrue(restored.set_handoff(self.session, self.operator, take=True))
        self.assertEqual((await self.app.reply(self.session, "/ekip", self.admission)).text, ACTIVE)
        self.assertIs((await self.app.reply(self.session, "merhaba", self.admission)).outcome, Outcome.BLOCKED)
        self.assertFalse(restored.set_handoff(self.session, Operator(True, uuid4()), take=False))
        self.assertTrue(restored.set_handoff(self.session, self.operator, take=False))
        self.assertEqual((await self.app.reply(self.session, "merhaba", self.admission)).outcome, Outcome.OK)

    async def test_model_result_discarded_if_handoff_starts_midcall(self):
        self.store.start(self.session)
        started, proceed = asyncio.Event(), asyncio.Event()

        async def model(*_):
            started.set()
            await proceed.wait()
            return "Otomatik metin"

        app = HybridPilot(self.store, review=lambda t, a: a.verdict, external=model,
                          local=None, budget=RequestBudget(2))
        task = asyncio.create_task(app.reply(self.session, "merhaba", self.admission))
        await started.wait()
        self.store.request_handoff(self.session)
        proceed.set()
        self.assertIs((await task).outcome, Outcome.BLOCKED)

    async def test_application_requires_consent_and_age_and_is_withdrawable(self):
        self.store.start(self.session)
        role = Role.CREATOR
        for check in (Eligibility(False, True), Eligibility(True, False), {"adult_verified": True}):
            self.assertIsNone(self.store.apply(self.session, role, check))
        case = self.store.apply(self.session, role, Eligibility(True, True))
        self.assertEqual(case, self.store.apply(self.session, role, Eligibility(True, True)))
        self.assertEqual(self.store.applications_for_review(Operator(False, uuid4())), [])
        self.assertEqual(self.store.applications_for_review(self.operator), [(case.hex, role.value)])
        self.assertFalse(self.store.review_application(case, Operator(False, uuid4()), interview=True))
        self.assertTrue(self.store.review_application(case, self.operator, interview=True))
        self.assertEqual(self.store.application_status(self.session), "needs_interview")
        self.assertTrue(self.store.withdraw(self.session))
        self.assertFalse(self.store.review_application(case, self.operator, interview=True))
        self.assertEqual(self.store.application_status(self.session), "withdrawn")

    async def test_approved_correction_persists_applies_immediately_and_rolls_back(self):
        self.store.start(self.session)
        question = "Prova tarihi kesinleşti mi?"
        self.assertEqual((await self.app.reply(self.session, question, self.admission)).text,
                         "Selam, ekip burada.")
        self.assertFalse(self.store.set_correction(Correction.DRAFT, Operator(False, uuid4()), enabled=True))
        self.assertTrue(self.store.set_correction(Correction.DRAFT, self.operator, enabled=True))
        self.assertIn("Taslak", HybridStore(self.path).correction_reply(question))
        self.assertIn("Taslak", (await self.app.reply(self.session, question, self.admission)).text)
        self.assertEqual(len(self.calls), 1)
        private = Admission(Mode.PRIVATE, Verdict.PRIVATE_OK, True, True)
        self.assertIs((await self.app.reply(self.session, question, private)).outcome, Outcome.UNAVAILABLE)
        self.assertTrue(self.store.set_correction(Correction.DRAFT, self.operator, enabled=False))
        self.assertEqual((await self.app.reply(self.session, question, self.admission)).text,
                         "Selam, ekip burada.")

    async def test_feedback_saves_counts_not_text(self):
        for category in (Feedback.CANON, Feedback.CONTINUITY, Feedback.CONTINUITY):
            self.store.count_feedback(category)
        self.assertEqual(HybridStore(self.path).priorities(), [("continuity", 2), ("canon", 1)])
        with self.assertRaises(ValueError):
            self.store.count_feedback("real user chat text")
