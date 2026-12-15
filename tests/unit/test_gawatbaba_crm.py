import asyncio
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from handlers.customer_crm import CustomerStore, HistoricalTurn, LoopbackQwen, PrivateCRM, RAW_TTL, classify
from handlers.gawatbaba_hybrid import HybridPilot, HybridStore, Operator, NOTICE, PENDING
from handlers.gawatbaba_pilot import Admission, Mode, Outcome, RequestBudget, Verdict

PRIVATE = Admission(Mode.PRIVATE, Verdict.PRIVATE_OK, True, True)
NORMAL = Admission(Mode.NORMAL, Verdict.NORMAL_OK)


class CRMTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.clock = 1_800_000_000
        self.path = Path(folder.name) / "private-crm.sqlite"
        self.crm = CustomerStore(self.path, clock=lambda: self.clock)
        self.hybrid = HybridStore(Path(folder.name) / "hybrid.sqlite")
        self.alice, self.bob = uuid4(), uuid4()
        self.session, self.other_session = uuid4(), uuid4()
        self.local_calls, self.external_calls = [], []

        async def local(messages):
            self.local_calls.append(messages)
            return "Soruna yardımcı olabilirim."

        async def external(*args):
            self.external_calls.append(args)
            return "Normal sohbet yanıtı."

        review = lambda text, admission: admission.verdict
        self.private = PrivateCRM(self.crm, local, review, RequestBudget(12))
        self.app = HybridPilot(self.hybrid, crm=self.private, review=review, local=None,
                               external=external, budget=RequestBudget(5))

    async def say(self, text, admission=PRIVATE, session=None, customer=None):
        return await self.app.reply(session or self.session, text, admission, customer=customer or self.alice)

    async def test_no_history_without_memory_and_no_private_to_external(self):
        self.assertEqual((await self.say("ilk mesaj")).text, NOTICE)
        await self.say("İade istiyorum")
        await self.say("Devam edelim")
        self.assertEqual(len(self.local_calls[-1]), 2)
        self.assertIsNone(self.crm.snapshot(self.alice)[0])
        self.assertEqual(self.external_calls, [])
        await self.say("Genel sohbet", NORMAL)
        self.assertEqual(len(self.external_calls), 1)
        self.assertNotIn("İade", repr(self.external_calls))

    async def test_reconnect_and_redaction_and_other_customer_isolation(self):
        await self.say("/start")
        await self.say("/hatirla")
        await self.say("İade istiyorum, deneme@example.com ve 05321234567.")
        other_session = uuid4()
        await self.say("/start", session=other_session)
        await self.say("Ne konuşmuştuk?", session=other_session)
        data = repr(self.local_calls[-1])
        self.assertIn("İade istiyorum", data)
        self.assertNotIn("deneme@example.com", data)
        self.assertNotIn("05321234567", data)
        await self.say("/start", session=self.other_session, customer=self.bob)
        await self.say("Merhaba Bob", session=self.other_session, customer=self.bob)
        self.assertNotIn("İade istiyorum", repr(self.local_calls[-1]))
        self.assertEqual(CustomerStore(self.path, clock=lambda: self.clock).snapshot(self.alice)[1].open_topics,
                         ("iade",))
        self.assertIs((await self.say("sızma denemesi", customer=self.bob)).outcome, Outcome.BLOCKED)

    async def test_operator_card_is_assigned_and_customer_scoped_and_forget_deletes(self):
        await self.say("/start")
        await self.say("/hatirla")
        await self.say("İade konusunda sorun var")
        self.assertEqual((await self.say("ekiple görüşmek istiyorum")).text, PENDING)
        actor = Operator(True, uuid4())
        self.assertIsNone(self.app.operator_card(self.session, self.alice, actor))
        self.assertTrue(self.hybrid.set_handoff(self.session, actor, take=True))
        card = self.app.operator_card(self.session, self.alice, actor)
        self.assertEqual(card.open_topics, ("iade",))
        self.assertEqual(card.turns, ())
        self.assertIsNone(self.app.operator_card(self.session, self.bob, actor))
        self.assertIsNone(self.app.operator_card(self.session, self.alice, Operator(True, uuid4())))
        self.assertIn("silindi", (await self.say("/unut", NORMAL)).text)
        self.assertIsNone(self.app.operator_card(self.session, self.alice, actor))
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM crm_turn").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM crm_topic").fetchone()[0], 0)

    async def test_expiration_and_only_explicit_resolution(self):
        await self.say("/start")
        await self.say("/hatirla")
        await self.say("İade bekliyorum")
        self.assertEqual(self.crm.snapshot(self.alice)[1].open_topics, ("iade",))
        await self.say("İade tamamlandı")
        self.assertEqual(self.crm.snapshot(self.alice)[1].recently_closed_topics, ("iade",))
        self.clock += RAW_TTL + 1
        self.assertEqual(self.crm.snapshot(self.alice)[1].turns, ())
        self.crm.prune()
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM crm_turn").fetchone()[0], 0)

    async def test_revoked_midreply_does_not_recreate_history(self):
        await self.say("/start")
        await self.say("/hatirla")
        from_provider, proceed = asyncio.Event(), asyncio.Event()

        async def waiting_model(_):
            from_provider.set()
            await proceed.wait()
            return "Yanıt"

        self.private._local = waiting_model
        pending = asyncio.create_task(self.say("İade istiyorum"))
        await from_provider.wait()
        await self.say("/unut")
        await self.say("/hatirla")
        proceed.set()
        self.assertIs((await pending).outcome, Outcome.BLOCKED)
        self.assertEqual(self.crm.snapshot(self.alice)[1].turns, ())

    async def test_private_admission_fails_closed(self):
        await self.say("/start")
        denied = Admission(Mode.PRIVATE, Verdict.PRIVATE_OK, False, True)
        self.assertIs((await self.say("/hatirla", denied)).outcome, Outcome.BLOCKED)
        self.assertIs((await self.say("merhaba", denied)).outcome, Outcome.BLOCKED)
        self.assertEqual(self.local_calls, [])
        self.assertEqual(classify("Siparişim açılmıyor, endişeliyim.").tone, "sakin ve açıklayıcı")

    async def test_import_is_opted_in_bounded_deduplicated_and_ordered(self):
        now = int(self.clock)
        rows = [
            HistoricalTurn(uuid4(), now - 25 * 86400, "user", "Başvuru hakkında bilgi istiyorum"),
            HistoricalTurn(uuid4(), now - 3600, "user", "İade talebi başlatmak istiyorum"),
            HistoricalTurn(uuid4(), now - 40 * 86400, "user", "Fiyat ne?"),
        ]
        self.assertEqual(self.crm.import_history(self.alice, rows, customer_opted_in=True), 0)
        await self.say("/start")
        await self.say("/hatirla")
        await self.say("İade tamamlandı")
        self.assertEqual(self.crm.import_history(self.alice, rows, customer_opted_in=False), 0)
        self.assertEqual(self.crm.import_history(self.alice, rows, customer_opted_in=True), 2)
        self.assertEqual(self.crm.import_history(self.alice, rows, customer_opted_in=True), 0)
        _, card = self.crm.snapshot(self.alice)
        self.assertEqual(card.recently_closed_topics, ("iade",))
        self.assertEqual(card.open_topics, ("başvuru",))
        self.assertTrue(card.turns[0][1].startswith("İade talebi"))
        self.assertNotIn("Başvuru hakkında bilgi istiyorum", repr(card.turns))
        self.assertEqual(self.crm.snapshot(self.bob)[1].turns, ())
        with self.assertRaises(ValueError):
            self.crm.import_history(self.alice, [
                HistoricalTurn(uuid4(), now + 1, "user", "İade")
            ], customer_opted_in=True)

    async def test_loopback_endpoint_never_uses_ambient_proxy_or_redirect(self):
        client = LoopbackQwen(8080)
        with patch("handlers.customer_crm.build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value.read.return_value = (
                b'{"choices":[{"message":{"content":"ok"}}]}'
            )
            self.assertEqual(await client([{"role": "user", "content": "test"}]), "ok")
            self.assertEqual(opener.call_args.args[0].proxies, {})
            self.assertIsNone(opener.call_args.args[1].redirect_request(None))
            uri = opener.return_value.open.call_args.args[0].full_url
            self.assertEqual(uri, "http://127.0.0.1:8080/v1/chat/completions")
