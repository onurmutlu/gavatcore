"""Stars invoices must never activate a license without a matching Telegram payment."""

import asyncio

import aiosqlite
import pytest
from datetime import datetime, timedelta

from apis import miniapp_api
from core.tenant_models import TenantDatabase
from apis.miniapp_api import STARS_PRICING
from core.trial_access import TrialAccess


@pytest.mark.asyncio
async def test_retired_intro_week_cannot_create_new_invoice(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "retired-intro.sqlite"))
    await database.initialize()
    tenant = await database.get_or_create_tenant(101)
    async with aiosqlite.connect(database.db_path) as connection:
        bot_id = (await connection.execute(
            "INSERT INTO tenant_bots(tenant_id,phone,bot_name) VALUES(?,'+101','trial-test')",
            (tenant["id"],),
        )).lastrowid
        await connection.commit()
    monkeypatch.setattr(miniapp_api, "db", database)
    monkeypatch.setattr(miniapp_api, "BOT_TOKEN", "test-token")
    with pytest.raises(miniapp_api.HTTPException) as denied:
        await miniapp_api.create_stars_invoice(
            miniapp_api.InvoiceCreateRequest(bot_id=bot_id, item_type="intro_week"),
            {"tenant_id": tenant["id"], "telegram_id": 101, "role": "owner"},
        )
    assert denied.value.status_code == 400
    assert "satıştan kaldırıldı" in denied.value.detail


def test_stars_payment_requires_matching_payer_currency_amount_and_unique_charge(tmp_path):
    async def run():
        database = TenantDatabase(str(tmp_path / "billing.sqlite"))
        await database.initialize()
        async with aiosqlite.connect(database.db_path) as connection:
            tenant = await connection.execute(
                "INSERT INTO tenants (telegram_id) VALUES (?)", (123456,)
            )
            tenant_id = tenant.lastrowid
            bot = await connection.execute(
                "INSERT INTO tenant_bots (tenant_id, phone, bot_name) VALUES (?, ?, ?)",
                (tenant_id, "+10000000000", "billing-test"),
            )
            bot_id = bot.lastrowid
            await connection.commit()

        payload = "stars-test-order"
        await database.record_payment_intent(tenant_id, bot_id, "bot_subscription", 250, payload)
        assert not await database.validate_stars_checkout(payload, 999999, "XTR", 250)
        assert not await database.validate_stars_checkout(payload, 123456, "USD", 250)
        assert not await database.validate_stars_checkout(payload, 123456, "XTR", 1)
        assert await database.validate_stars_checkout(payload, 123456, "XTR", 250)
        assert not await database.apply_successful_payment(
            payload, "charge-1", payer_telegram_id=999999, currency="XTR", total_amount=250
        )
        assert not await database.apply_successful_payment(
            payload, "charge-1", payer_telegram_id=123456, currency="XTR", total_amount=1
        )
        assert await database.apply_successful_payment(
            payload, "charge-1", payer_telegram_id=123456, currency="XTR", total_amount=250
        )
        assert not await database.apply_successful_payment(
            payload, "charge-1", payer_telegram_id=123456, currency="XTR", total_amount=250
        )
        async with aiosqlite.connect(database.db_path) as connection:
            cursor = await connection.execute(
                "SELECT bot_sub_expires_at FROM tenant_bots WHERE id = ?", (bot_id,)
            )
            assert (await cursor.fetchone())[0] is not None

    asyncio.run(run())


def test_stars_invoice_can_be_paid_by_workspace_admin_not_other_member(tmp_path):
    async def run():
        database = TenantDatabase(str(tmp_path / "admin-invoice.sqlite"))
        await database.initialize()
        async with aiosqlite.connect(database.db_path) as connection:
            tenant_id = (await connection.execute("INSERT INTO tenants (telegram_id) VALUES (101)")).lastrowid
            bot_id = (await connection.execute(
                "INSERT INTO tenant_bots (tenant_id, phone, bot_name) VALUES (?, '+101', 'Alpha')", (tenant_id,)
            )).lastrowid
            await connection.commit()
        await database.record_payment_intent(tenant_id, bot_id, "bot_subscription", 250, "invoice-admin", 202)
        assert not await database.validate_stars_checkout("invoice-admin", 101, "XTR", 250)
        assert await database.validate_stars_checkout("invoice-admin", 202, "XTR", 250)
        assert await database.apply_successful_payment(
            "invoice-admin", "charge-admin", payer_telegram_id=202, currency="XTR", total_amount=250
        )

    asyncio.run(run())


def test_business_account_only_invoice_activates_account_license(tmp_path):
    async def run():
        database = TenantDatabase(str(tmp_path / "business-account.sqlite"))
        await database.initialize()
        tenant = await database.get_or_create_tenant(303)
        account = await database.get_or_create_account(
            tenant["id"], 303, "Business only", "business"
        )
        await database.record_payment_intent(
            tenant["id"], None, "bot_subscription", 2990,
            "business-account-order", 303, account["id"],
        )
        assert await database.validate_stars_checkout(
            "business-account-order", 303, "XTR", 2990
        )
        assert await database.apply_successful_payment(
            "business-account-order", "business-account-charge",
            payer_telegram_id=303, currency="XTR", total_amount=2990,
        )
        license_info = await database.get_account_license(account["id"])
        assert license_info["bot_sub_active"] is True
        summary = await database.billing_summary(tenant["id"])
        assert summary["accounts"] == [{
            "id": account["id"],
            "account_name": "Business only",
            "dm_carrier": "business",
            "is_active": 1,
            "bot_sub_expires_at": license_info["bot_sub_expires_at"],
            "gpt_addon_expires_at": None,
        }]

    asyncio.run(run())


@pytest.mark.asyncio
async def test_business_account_can_create_stars_invoice_without_bot(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "business-invoice.sqlite"))
    await database.initialize()
    tenant = await database.get_or_create_tenant(304)
    account = await database.get_or_create_account(
        tenant["id"], 304, "Business checkout", "business"
    )
    captured = {}

    class FakeResponse:
        def json(self):
            return {"ok": True, "result": "https://t.me/$business_invoice"}

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, url, json, timeout):
            captured.update({"url": url, "json": json, "timeout": timeout})
            return FakeResponse()

    monkeypatch.setattr(miniapp_api, "db", database)
    monkeypatch.setattr(miniapp_api, "BOT_TOKEN", "billing-token")
    monkeypatch.setattr(miniapp_api.httpx, "AsyncClient", FakeClient)

    response = await miniapp_api.create_stars_invoice(
        miniapp_api.InvoiceCreateRequest(
            account_id=account["id"], item_type="bot_subscription"
        ),
        {"tenant_id": tenant["id"], "telegram_id": 304, "role": "owner"},
    )

    assert response["invoice_link"] == "https://t.me/$business_invoice"
    assert captured["json"]["currency"] == "XTR"
    assert captured["json"]["prices"] == [{
        "label": STARS_PRICING["bot_subscription"]["title"],
        "amount": STARS_PRICING["bot_subscription"]["amount"],
    }]
    async with aiosqlite.connect(database.db_path) as connection:
        row = await (await connection.execute(
            "SELECT bot_id, account_id, payer_telegram_id, status FROM tenant_payments"
        )).fetchone()
    assert row == (None, account["id"], 304, "pending")


@pytest.mark.asyncio
async def test_stars_invoice_requires_one_target_and_configured_payment_bot(monkeypatch):
    actor = {"tenant_id": 1, "telegram_id": 304, "role": "owner"}

    monkeypatch.setattr(miniapp_api, "BOT_TOKEN", "")
    with pytest.raises(miniapp_api.HTTPException) as missing_token:
        await miniapp_api.create_stars_invoice(
            miniapp_api.InvoiceCreateRequest(account_id=1, item_type="bot_subscription"), actor
        )
    assert missing_token.value.status_code == 503

    monkeypatch.setattr(miniapp_api, "BOT_TOKEN", "billing-token")
    with pytest.raises(miniapp_api.HTTPException) as ambiguous_target:
        await miniapp_api.create_stars_invoice(
            miniapp_api.InvoiceCreateRequest(
                bot_id=1, account_id=2, item_type="bot_subscription"
            ),
            actor,
        )
    assert ambiguous_target.value.status_code == 400


def test_license_refund_calls_telegram_and_reverses_only_refunded_terms(tmp_path):
    async def run():
        database = TenantDatabase(str(tmp_path / "refund.sqlite"))
        await database.initialize()
        tenant = await database.get_or_create_tenant(404)
        account = await database.get_or_create_account(tenant["id"], 404, "Refund", "userbot")
        bot_id = await database.save_or_update_bot(
            tenant["id"], "+10000000404", "Refund", "session", 404, trial_days=0,
        )
        async with aiosqlite.connect(database.db_path) as connection:
            await connection.execute(
                "UPDATE tenant_bots SET account_id=? WHERE id=?", (account["id"], bot_id)
            )
            await connection.commit()
        for index in (1, 2):
            await database.record_payment_intent(
                tenant["id"], bot_id, "bot_subscription", 2990,
                f"refund-order-{index}", 404, account["id"],
            )
            assert await database.apply_successful_payment(
                f"refund-order-{index}", f"refund-charge-{index}",
                payer_telegram_id=404, currency="XTR", total_amount=2990,
            )

        calls = []

        async def telegram_api(method, **kwargs):
            calls.append((method, kwargs))
            return True

        first = await database.refund_stars_payment(
            "refund-charge-1", "customer request", telegram_api, 999,
        )
        assert first["status"] == "refunded"
        assert (await database.get_account_license(account["id"]))["bot_sub_active"] is True

        second = await database.refund_stars_payment(
            "refund-charge-2", "customer request", telegram_api, 999,
        )
        assert second["status"] == "refunded"
        assert (await database.get_account_license(account["id"]))["bot_sub_active"] is False
        assert calls == [
            ("refundStarPayment", {
                "user_id": 404,
                "telegram_payment_charge_id": "refund-charge-1",
            }),
            ("refundStarPayment", {
                "user_id": 404,
                "telegram_payment_charge_id": "refund-charge-2",
            }),
        ]
        again = await database.refund_stars_payment(
            "refund-charge-2", "retry", telegram_api, 999,
        )
        assert again["status"] == "already_refunded"
        assert len(calls) == 2
        summary = await database.billing_summary(tenant["id"])
        assert summary["stars_financials"] == {
            "gross_xtr": 5980,
            "refunded_xtr": 5980,
            "net_xtr": 0,
            "paid_count": 0,
            "refund_count": 2,
        }

    asyncio.run(run())


def test_reduced_plan_prices():
    assert STARS_PRICING["intro_week"]["amount"] == 300
    assert STARS_PRICING["bot_subscription"]["amount"] == 2990
    assert STARS_PRICING["gpt_addon"]["amount"] == 14990


def test_intro_week_is_one_time_and_extends_free_trial_atomically(tmp_path):
    async def run():
        database = TenantDatabase(str(tmp_path / "intro.sqlite"))
        await database.initialize()
        tenant = await database.get_or_create_tenant(501)
        tenant_id = tenant["id"]
        bot_id = await database.save_or_update_bot(
            tenant_id, "+10000000000", "Intro", "session", 888, trial_days=0
        )
        trial = TrialAccess(database.db_path)
        assert not await database.intro_week_eligible(tenant_id, bot_id)
        original = await trial.start(bot_id, tenant_id, 501)
        assert await database.intro_week_eligible(tenant_id, bot_id)
        payload = "intro-week-order"
        await database.record_payment_intent(tenant_id, bot_id, "intro_week", 300, payload, 501)
        assert not await database.validate_stars_checkout(payload, 501, "XTR", 299)
        assert not await database.validate_stars_checkout(payload, 501, "XTR", 300)
        assert await database.apply_successful_payment(
            payload, "intro-charge", payer_telegram_id=501, currency="XTR", total_amount=300
        )
        active = await trial.status(bot_id, tenant_id)
        expected = datetime.fromisoformat(original["expires_at"]) + timedelta(days=7)
        assert abs(datetime.fromisoformat(active["expires_at"]) - expected) < timedelta(seconds=1)
        assert active["active"] and active["calls_used"] == 0
        assert (await database.get_bot_by_id(bot_id, tenant_id))["bot_sub_expires_at"] == active["expires_at"]
        assert not await database.intro_week_eligible(tenant_id, bot_id)
        assert not await database.apply_successful_payment(
            payload, "intro-charge", payer_telegram_id=501, currency="XTR", total_amount=300
        )

    asyncio.run(run())
