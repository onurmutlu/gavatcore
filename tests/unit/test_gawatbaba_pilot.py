import asyncio
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock

from handlers.gawatbaba_pilot import (
    MAX_INPUT_CHARS,
    MAX_OUTPUT_TOKENS,
    MAX_REPLY_CHARS,
    PERSONA,
    Admission,
    GawatBabaPilot,
    Mode,
    Outcome,
    RequestBudget,
    Route,
    Verdict,
)

NORMAL = Admission(Mode.NORMAL, Verdict.NORMAL_OK)
PRIVATE = Admission(Mode.PRIVATE, Verdict.PRIVATE_OK, True, True)


class TestGawatBabaPilot(IsolatedAsyncioTestCase):
    def setUp(self):
        self.external = AsyncMock(return_value="Söyle evlat, dinliyorum.")
        self.local = AsyncMock(return_value="Burası özel oturum.")
        self.review = Mock(side_effect=lambda _text, decision: decision.verdict)

    def router(self, calls=5, **overrides):
        config = {
            "external": self.external,
            "local": self.local,
            "review": self.review,
            "budget": RequestBudget(calls),
        }
        config.update(overrides)
        return GawatBabaPilot(**config)

    async def test_normal_sends_only_current_message_and_persona(self):
        result = await self.router().reply("  Nasılsın abi?  ", NORMAL)
        self.assertEqual((result.outcome, result.route), (Outcome.OK, Route.EXTERNAL))
        self.external.assert_awaited_once_with(PERSONA, "Nasılsın abi?", MAX_OUTPUT_TOKENS)
        self.local.assert_not_awaited()

    async def test_private_only_calls_local_and_does_not_leak_on_next_normal(self):
        router = self.router()
        private = await router.reply("Özel oturum için ayrı metin", PRIVATE)
        public = await router.reply("Merhaba", NORMAL)
        self.assertIs(private.route, Route.LOCAL)
        self.assertIs(public.route, Route.EXTERNAL)
        self.local.assert_awaited_once_with(
            PERSONA, "Özel oturum için ayrı metin", MAX_OUTPUT_TOKENS
        )
        self.external.assert_awaited_once_with(PERSONA, "Merhaba", MAX_OUTPUT_TOKENS)

    async def test_known_menu_and_price_have_zero_provider_cost(self):
        router = self.router(calls=0)
        for command in ["/menu", "/fiyat"]:
            result = await router.reply(command, NORMAL)
            self.assertEqual((result.outcome, result.route), (Outcome.OK, Route.STATIC))
        self.external.assert_not_awaited()
        self.local.assert_not_awaited()
        self.review.assert_not_called()

    async def test_non_static_commands_never_send_arguments_to_providers(self):
        router = self.router()
        for command in ["/menu gizli veri", "/gpt özel metin", "/fiyat ek veri"]:
            for decision in [NORMAL, PRIVATE]:
                result = await router.reply(command, decision)
                self.assertIs(result.outcome, Outcome.BLOCKED)
        self.external.assert_not_awaited()
        self.local.assert_not_awaited()
        self.review.assert_not_called()

    async def test_private_mode_fails_without_verified_age_or_consent(self):
        for decision in [
            Admission(Mode.PRIVATE, Verdict.PRIVATE_OK, False, True),
            Admission(Mode.PRIVATE, Verdict.PRIVATE_OK, True, False),
            Admission(Mode.PRIVATE, Verdict.PRIVATE_OK, "true", True),
        ]:
            with self.subTest(decision=decision):
                self.assertIs((await self.router().reply("Merhaba", decision)).outcome, Outcome.BLOCKED)
        self.local.assert_not_awaited()
        self.external.assert_not_awaited()

    async def test_mode_and_verdict_mismatch_never_calls_provider(self):
        for decision in [
            Admission(Mode.PRIVATE, Verdict.NORMAL_OK, True, True),
            Admission(Mode.NORMAL, Verdict.PRIVATE_OK, True, True),
            Admission(Mode.NORMAL, Verdict.BLOCK),
            Admission("NORMAL", Verdict.NORMAL_OK),
            Admission(Mode.NORMAL, "NORMAL_OK"),
        ]:
            with self.subTest(decision=decision):
                self.assertIs((await self.router().reply("Merhaba", decision)).outcome, Outcome.BLOCKED)
        self.external.assert_not_awaited()
        self.local.assert_not_awaited()

    async def test_review_failure_or_reclassification_never_calls_provider(self):
        for verdict in [Verdict.PRIVATE_OK, Verdict.BLOCK, None]:
            with self.subTest(verdict=verdict):
                self.review.return_value = verdict
                self.review.side_effect = None
                self.assertIs((await self.router().reply("Merhaba", NORMAL)).outcome, Outcome.BLOCKED)
        self.review.side_effect = RuntimeError("local classifier offline")
        self.assertIs((await self.router().reply("Merhaba", PRIVATE)).outcome, Outcome.BLOCKED)
        self.external.assert_not_awaited()
        self.local.assert_not_awaited()

    async def test_blank_oversize_and_client_payload_rejected(self):
        router = self.router()
        for text, admission in [
            (" ", NORMAL),
            ("x" * (MAX_INPUT_CHARS + 1), NORMAL),
            ("Merhaba", {"mode": "NORMAL"}),
        ]:
            self.assertIs((await router.reply(text, admission)).outcome, Outcome.BLOCKED)
        self.review.assert_not_called()
        self.external.assert_not_awaited()

    async def test_private_provider_missing_or_failing_has_no_fallback(self):
        self.assertIs(
            (await self.router(local=None).reply("Merhaba", PRIVATE)).outcome,
            Outcome.UNAVAILABLE,
        )
        self.local.side_effect = RuntimeError("qwen unavailable")
        self.assertIs(
            (await self.router().reply("Merhaba", PRIVATE)).outcome, Outcome.UNAVAILABLE
        )
        self.external.assert_not_awaited()

    async def test_provider_failure_counts_toward_budget_and_never_retries(self):
        self.external.side_effect = RuntimeError("provider error")
        router = self.router(calls=1)
        self.assertIs((await router.reply("Merhaba", NORMAL)).outcome, Outcome.UNAVAILABLE)
        self.assertIs((await router.reply("İkinci mesaj", NORMAL)).outcome, Outcome.LIMIT_REACHED)
        self.external.assert_awaited_once()
        self.local.assert_not_awaited()

    async def test_budget_is_reserved_before_parallel_calls(self):
        router = self.router(calls=2)
        results = await asyncio.gather(*(router.reply("Merhaba", NORMAL) for _ in range(8)))
        self.assertEqual(sum(r.outcome is Outcome.OK for r in results), 2)
        self.assertEqual(sum(r.outcome is Outcome.LIMIT_REACHED for r in results), 6)
        self.assertEqual(self.external.await_count, 2)

    async def test_invalid_or_oversize_model_output_has_no_fallback(self):
        for response in [" ", None, "x" * (MAX_REPLY_CHARS + 1)]:
            self.external.return_value = response
            self.assertIs(
                (await self.router().reply("Merhaba", NORMAL)).outcome, Outcome.UNAVAILABLE
            )
        self.local.assert_not_awaited()

    async def test_timeout_does_not_switch_providers(self):
        async def sleepy(*_args):
            await asyncio.sleep(10)
            return "too late"

        result = await self.router(external=sleepy, timeout_seconds=0.01).reply(
            "Merhaba", NORMAL
        )
        self.assertIs(result.outcome, Outcome.UNAVAILABLE)
        self.local.assert_not_awaited()


class TestRequestBudget(TestCase):
    def test_invalid_quota_is_rejected(self):
        for value in [-1, 1.5, True]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                RequestBudget(value)
