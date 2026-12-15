"""Exercise the whole acquisition-to-license sale without charging real Stars."""

import sqlite3

import pytest

from apis import miniapp_api
from core.growth_campaign import GrowthCampaign
from core.product_catalog import STARS_PRICING
from core.tenant_models import TenantDatabase


@pytest.mark.asyncio
async def test_campaign_start_invoice_payment_and_license(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "sale.sqlite"))
    await database.initialize()
    campaign = GrowthCampaign(database.db_path)
    campaign.configure(enabled=True, start_hour=0, end_hour=24, daily_group_cap=1)

    promotion = campaign.prepare(-123, group_title="Şovcu Arayış")
    assert promotion["creative"] == "creator_v1"
    campaign.finish(promotion["id"], "sent")
    assert campaign.capture_lead(901, promotion["text"].split("start=")[1])

    tenant = await database.get_or_create_tenant(901)
    with sqlite3.connect(database.db_path) as connection:
        bot_id = connection.execute(
            "INSERT INTO tenant_bots(tenant_id,phone,bot_name) VALUES(?,'+901','Müşteri botu')",
            (tenant["id"],),
        ).lastrowid

    sent_invoice = {}

    class FakeResponse:
        def json(self):
            return {"ok": True, "result": "https://t.me/$isolated_test_invoice"}

    class FakeTelegram:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, url, json, timeout):
            sent_invoice.update(url=url, body=json)
            return FakeResponse()

    monkeypatch.setattr(miniapp_api, "db", database)
    monkeypatch.setattr(miniapp_api, "BOT_TOKEN", "isolated-test-token")
    monkeypatch.setattr(miniapp_api.httpx, "AsyncClient", FakeTelegram)
    invoice = await miniapp_api.create_stars_invoice(
        miniapp_api.InvoiceCreateRequest(bot_id=bot_id, item_type="bot_subscription"),
        {"tenant_id": tenant["id"], "telegram_id": 901, "role": "owner"},
    )
    price = STARS_PRICING["bot_subscription"]["amount"]
    assert invoice["invoice_link"] == "https://t.me/$isolated_test_invoice"
    assert invoice["amount"] == price
    assert sent_invoice["body"]["currency"] == "XTR"
    assert sent_invoice["body"]["prices"][0]["amount"] == price

    payload = invoice["payload"]
    assert not await database.validate_stars_checkout(payload, 902, "XTR", price)
    assert not await database.validate_stars_checkout(payload, 901, "XTR", price - 1)
    assert await database.validate_stars_checkout(payload, 901, "XTR", price)
    assert campaign.report()["new_customers"] == 0
    assert not await database.apply_successful_payment(
        payload, "isolated-charge", payer_telegram_id=902, currency="XTR", total_amount=price,
    )
    assert await database.apply_successful_payment(
        payload, "isolated-charge", payer_telegram_id=901, currency="XTR", total_amount=price,
    )
    with sqlite3.connect(database.db_path) as connection:
        expiry = connection.execute(
            "SELECT bot_sub_expires_at FROM tenant_bots WHERE id=?", (bot_id,),
        ).fetchone()[0]
    assert expiry
    assert not await database.apply_successful_payment(
        payload, "isolated-charge", payer_telegram_id=901, currency="XTR", total_amount=price,
    )
    with sqlite3.connect(database.db_path) as connection:
        assert connection.execute(
            "SELECT bot_sub_expires_at FROM tenant_bots WHERE id=?", (bot_id,),
        ).fetchone()[0] == expiry
    report = campaign.report()
    assert (report["sent"], report["starts"], report["invoice_intents"]) == (1, 1, 1)
    assert (report["new_customers"], report["paid_orders"], report["gross_stars"]) == (1, 1, price)
