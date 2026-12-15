"""Complimentary credit and manual-license accounting stays tenant-scoped and idempotent."""

import asyncio

import aiosqlite
import pytest
from fastapi import HTTPException

from apis import miniapp_api
from core.tenant_models import MAX_ADMIN_CREDIT_GRANT, TenantDatabase


def test_credit_grants_redemption_and_manual_extension(tmp_path):
    async def run():
        database = TenantDatabase(str(tmp_path / "billing.sqlite"))
        await database.initialize()
        async with aiosqlite.connect(database.db_path) as connection:
            first = await connection.execute("INSERT INTO tenants (telegram_id) VALUES (101)")
            tenant_id = first.lastrowid
            second = await connection.execute("INSERT INTO tenants (telegram_id) VALUES (202)")
            other_id = second.lastrowid
            bot = await connection.execute(
                "INSERT INTO tenant_bots (tenant_id, phone, bot_name) VALUES (?, '+101', 'Alpha')",
                (tenant_id,),
            )
            bot_id = bot.lastrowid
            await connection.commit()

        assert (await database.billing_summary(tenant_id))["balance"] == 0
        grant = await database.grant_credits(tenant_id, 300, 101, "Promosyon", "grant-one")
        assert grant == {"applied": True, "balance": 300}
        assert (await database.grant_credits(tenant_id, 300, 101, "Promosyon", "grant-one"))["applied"] is False
        assert (await database.billing_summary(tenant_id))["balance"] == 300
        with pytest.raises(ValueError):
            await database.grant_credits(other_id, 300, 101, "Promosyon", "grant-one")
        with pytest.raises(ValueError):
            await database.extend_license(other_id, bot_id, "bot_subscription", 202, "Yanlış abone", "bad", "admin")

        redeemed = await database.extend_license(
            tenant_id, bot_id, "bot_subscription", 101, "Kredi kullanım", "redeem-one", "credit", 250
        )
        assert redeemed["applied"] is True
        assert (await database.billing_summary(tenant_id))["balance"] == 50
        assert (await database.extend_license(
            tenant_id, bot_id, "bot_subscription", 101, "Kredi kullanım", "redeem-one", "credit", 250
        ))["applied"] is False
        with pytest.raises(ValueError, match="Yetersiz kredi"):
            await database.extend_license(
                tenant_id, bot_id, "gpt_addon", 101, "Kredi kullanım", "redeem-two", "credit", 750
            )
        manual = await database.extend_license(
            tenant_id, bot_id, "bot_subscription", 101, "Destek telafisi", "manual-one", "admin", days=7
        )
        assert manual["expires_at"] > redeemed["expires_at"]
        assert (await database.billing_summary(tenant_id))["balance"] == 50
        assert len((await database.billing_summary(tenant_id))["license_events"]) == 2
        assert (await database.billing_summary(other_id))["balance"] == 0
        assert len(await database.subscriber_list()) == 2

    asyncio.run(run())


def test_large_admin_credit_grant_limit(tmp_path):
    async def run():
        database = TenantDatabase(str(tmp_path / "large-credit.sqlite"))
        await database.initialize()
        tenant = await database.get_or_create_tenant(101)

        result = await database.grant_credits(
            tenant["id"], 250_000, 101, "Kurumsal promosyon", "large-grant-one"
        )
        assert result == {"applied": True, "balance": 250_000}

        with pytest.raises(ValueError, match="Geçersiz kredi işlemi"):
            await database.grant_credits(
                tenant["id"], MAX_ADMIN_CREDIT_GRANT + 1, 101,
                "Limit üstü promosyon", "large-grant-two",
            )

    asyncio.run(run())


def test_credit_grant_request_accepts_250000_and_rejects_over_limit():
    request = miniapp_api.CreditGrantRequest(
        tenant_id=1,
        amount=250_000,
        note="Kurumsal promosyon",
        request_id="large-grant-one",
    )
    assert request.amount == 250_000

    with pytest.raises(ValueError):
        miniapp_api.CreditGrantRequest(
            tenant_id=1,
            amount=MAX_ADMIN_CREDIT_GRANT + 1,
            note="Limit üstü promosyon",
            request_id="large-grant-two",
        )


@pytest.mark.asyncio
async def test_unlicensed_gpt_does_not_discard_other_dm_settings(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "dm-settings.sqlite"))
    await database.initialize()
    tenant = await database.get_or_create_tenant(101)
    async with aiosqlite.connect(database.db_path) as connection:
        bot = await connection.execute(
            "INSERT INTO tenant_bots (tenant_id, phone, bot_name) VALUES (?, '+101', 'Alpha')",
            (tenant["id"],),
        )
        bot_id = bot.lastrowid
        await connection.commit()

    monkeypatch.setattr(miniapp_api, "db", database)
    request = miniapp_api.DMSettingsRequest(
        is_enabled=True,
        gpt_enabled=True,
        first_reply_enabled=True,
        first_reply_text="Hoş geldin",
        services=[{
            "name": "Özel yayın",
            "price": "250 ⭐",
            "description": "30 dakika",
        }],
        invite_text="Grubumuza katıl",
        invite_url="https://t.me/example",
    )

    response = await miniapp_api.update_dm_settings(
        bot_id,
        request,
        {"tenant_id": tenant["id"], "telegram_id": 101, "role": "owner"},
    )

    assert response["success"] is True
    assert response["warning"]
    settings = await database.get_bot_dm_settings(bot_id)
    assert settings["gpt_enabled"] == 0
    assert settings["first_reply_enabled"] == 1
    assert settings["first_reply_text"] == "Hoş geldin"
    assert settings["services"] == [{
        "name": "Özel yayın",
        "price": "250 ⭐",
        "description": "30 dakika",
    }]
    assert settings["invite_text"] == "Grubumuza katıl"
    assert settings["invite_url"] == "https://t.me/example"


@pytest.mark.asyncio
async def test_billing_admin_requires_live_super_admin_role(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "roles.sqlite"))
    await database.initialize()
    owner = await database.get_or_create_tenant(101)
    outsider = await database.get_or_create_tenant(202)
    monkeypatch.setattr(miniapp_api, "db", database)
    with pytest.raises(HTTPException) as denied:
        await miniapp_api.require_billing_super_admin(
            {"tenant_id": owner["id"], "telegram_id": 101, "role": "owner"}
        )
    assert denied.value.status_code == 403
    async with aiosqlite.connect(database.db_path) as connection:
        await connection.execute("UPDATE tenants SET role='super_admin' WHERE id=?", (owner["id"],))
        await connection.commit()
    assert await miniapp_api.require_billing_super_admin(
        {"tenant_id": owner["id"], "telegram_id": 101, "role": "owner"}
    )
    with pytest.raises(HTTPException):
        await miniapp_api.require_billing_super_admin(
            {"tenant_id": outsider["id"], "telegram_id": 101, "role": "admin"}
        )


def test_current_ai_price_is_shared_by_stars_and_credit_redemption():
    assert miniapp_api.STARS_PRICING["intro_week"]["amount"] == 300
    assert miniapp_api.STARS_PRICING["bot_subscription"]["amount"] == 2990
    assert miniapp_api.STARS_PRICING["gpt_addon"]["amount"] == 14990
