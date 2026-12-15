"""The Telegram test runner uses the test API and an isolated license ledger."""

import sqlite3

import httpx
import pytest

from scripts.payments import telegram_stars_test as runner


@pytest.mark.asyncio
async def test_test_api_route_never_calls_production_endpoint():
    paths = []

    def respond(request):
        paths.append(request.url.path)
        return httpx.Response(200, json={"ok": True, "result": {"username": "test_shop_bot"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        result = await runner.TestBotAPI("test-token", client).call("getMe")

    assert result["username"] == "test_shop_bot"
    assert paths == ["/bottest-token/test/getMe"]


@pytest.mark.asyncio
async def test_invoice_precheckout_and_payment_use_isolated_database(tmp_path):
    db = runner.TenantDatabase(str(tmp_path / "test-only.sqlite"))
    calls = []

    class FakeTestAPI:
        async def call(self, method, payload=None):
            calls.append((method, payload))
            if method == "createInvoiceLink":
                return "https://t.me/$test_invoice"
            return True

    api = FakeTestAPI()
    link, payload, bot_id = await runner.prepare_invoice(db, 901, api)
    assert link == "https://t.me/$test_invoice"
    assert calls[0][0] == "createInvoiceLink"
    assert calls[0][1]["currency"] == "XTR"
    amount = runner.STARS_PRICING["bot_subscription"]["amount"]

    wrong_payer = {"pre_checkout_query": {
        "id": "q1", "from": {"id": 902}, "invoice_payload": payload,
        "currency": "XTR", "total_amount": amount,
    }}
    assert not await runner.handle_payment_update(db, api, wrong_payer, payload, 901)
    assert calls[-1][1]["ok"] is False

    right_payer = {"pre_checkout_query": {
        "id": "q2", "from": {"id": 901}, "invoice_payload": payload,
        "currency": "XTR", "total_amount": amount,
    }}
    assert not await runner.handle_payment_update(db, api, right_payer, payload, 901)
    assert calls[-1][1]["ok"] is True

    payment = {"message": {"from": {"id": 901}, "successful_payment": {
        "invoice_payload": payload, "telegram_payment_charge_id": "test-charge",
        "currency": "XTR", "total_amount": amount,
    }}}
    assert await runner.handle_payment_update(db, api, payment, payload, 901)
    with sqlite3.connect(db.db_path) as connection:
        row = connection.execute(
            "SELECT bot_sub_expires_at FROM tenant_bots WHERE id=?", (bot_id,),
        ).fetchone()
        assert row[0]
        assert connection.execute(
            "SELECT count(*) FROM tenant_payments WHERE status='paid' AND telegram_payment_charge_id='test-charge'"
        ).fetchone()[0] == 1


def test_live_token_is_rejected(monkeypatch):
    monkeypatch.setenv("ADMIN_BOT_TOKEN", "live-token")
    monkeypatch.setenv("TELEGRAM_TEST_BOT_TOKEN", "live-token")
    with pytest.raises(RuntimeError, match="aynı olamaz"):
        runner.test_token()
