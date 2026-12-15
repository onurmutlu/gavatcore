import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx

from apis import miniapp_api as api
from core.tenant_models import TenantDatabase
from telegram_miniapp_bot import GavatCorePanelBot


def test_paysupport_creates_ticket_and_admin_reply_is_once(tmp_path, monkeypatch):
    async def run():
        database = TenantDatabase(str(tmp_path / "support.sqlite"))
        await database.initialize()
        bot = GavatCorePanelBot.__new__(GavatCorePanelBot)
        bot.db = database
        event = SimpleNamespace(
            is_private=True,
            raw_text="/paysupport Lisansım görünmüyor, işlem no 123",
            get_sender=AsyncMock(return_value=SimpleNamespace(id=111)),
            reply=AsyncMock(),
        )
        await bot.handle_paysupport(event)
        tickets = await database.list_payment_support_tickets()
        assert len(tickets) == 1
        assert tickets[0]["telegram_user_id"] == 111
        assert "#1" in event.reply.call_args.args[0]

        sent = []
        class FakeResponse:
            def json(self):
                return {"ok": True, "result": {"message_id": 7}}
        class FakeClient:
            def __init__(self, **_kwargs):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *_args):
                return None
            async def post(self, url, json):
                sent.append(json)
                return FakeResponse()
        monkeypatch.setattr(api, "db", database)
        monkeypatch.setattr(api, "BOT_TOKEN", "test-token")
        monkeypatch.setattr(api.httpx, "AsyncClient", FakeClient)
        admin = {"telegram_id": 999, "tenant_id": 1}
        request = api.PaymentSupportReplyRequest(response="Kontrol ediyoruz.", request_id="reply-once-123")
        result = await api.reply_payment_support(1, request, admin)
        assert result["success"] is True
        assert len(sent) == 1
        assert sent[0]["chat_id"] == 111
        assert (await database.list_payment_support_tickets())[0]["status"] == "replied"
        try:
            await api.reply_payment_support(1, request, admin)
        except api.HTTPException as exc:
            assert exc.status_code == 409
        else:
            raise AssertionError("A duplicate reply must be rejected")
        assert len(sent) == 1
    asyncio.run(run())


def test_support_list_requires_live_super_admin(tmp_path, monkeypatch):
    async def run():
        database = TenantDatabase(str(tmp_path / "support-auth.sqlite"))
        await database.initialize()
        monkeypatch.setattr(api, "db", database)
        api.app.dependency_overrides[api.get_current_tenant] = lambda: {
            "telegram_id": 111, "tenant_id": 1, "role": "owner",
        }
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test") as client:
            response = await client.get("/api/admin/billing/support")
            assert response.status_code == 403
    try:
        asyncio.run(run())
    finally:
        api.app.dependency_overrides.clear()


def test_support_ticket_rate_limit(tmp_path):
    async def run():
        database = TenantDatabase(str(tmp_path / "support-limit.sqlite"))
        await database.initialize()
        for _ in range(5):
            await database.create_payment_support_ticket(111, "Ödeme sorusu")
        try:
            await database.create_payment_support_ticket(111, "Bir tane daha")
        except ValueError as exc:
            assert "sınırına" in str(exc)
        else:
            raise AssertionError("Support ticket limit must be enforced")
        assert len(await database.list_payment_support_tickets()) == 5
    asyncio.run(run())
