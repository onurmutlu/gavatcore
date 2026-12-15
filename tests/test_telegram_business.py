"""
Unit and Integration Tests for Telegram Business (Secretary Mode) and Creator Paid Media
"""
import pytest
import asyncio
from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock
import aiosqlite

from core.tenant_models import TenantDatabase
from services.creators.catalog import CreatorCatalogError, CreatorCatalogService
from services.creators.revenue import CreatorRevenueService
from services.dm.reply_service import DMReplyService, render_business_first_reply
from services.telegram.business.adapter import TelegramBusinessAdapter
from services.telegram.business.router import BusinessRouter
from services.telegram.business.transport import BusinessTransport


def account_dm_settings(**overrides):
    settings = {
        "is_enabled": True, "gpt_enabled": False, "first_reply_enabled": True,
        "first_reply_text": "Merhaba, menümüz burada.", "welcome_message": "Merhaba!",
        "services": [], "invite_text": "", "invite_url": "", "persona_prompt": "",
        "tone": "warm", "adult_mode_enabled": False,
    }
    return {**settings, **overrides}


@pytest.fixture
async def test_db(tmp_path: Path) -> AsyncGenerator[TenantDatabase, None]:
    db_file = tmp_path / "test_business.db"
    db = TenantDatabase(str(db_file))
    await db.initialize()
    yield db


@pytest.mark.asyncio
async def test_business_connect_adapter_and_rights(test_db: TenantDatabase) -> None:
    adapter = TelegramBusinessAdapter(test_db)
    
    # Mock UpdateBotBusinessConnect
    rights = SimpleNamespace(reply=True, read_messages=True, delete_sent_messages=False)
    conn_obj = SimpleNamespace(
        connection_id="conn_abc123",
        user_id=12345678,
        dc_id=2,
        disabled=False,
        rights=rights
    )
    update = SimpleNamespace(connection=conn_obj, qts=10)

    res = await adapter.handle_connect(update, bot_telegram_id=9999)
    assert res["connection_id"] == "conn_abc123"
    assert res["can_reply"] is True
    assert res["is_active"] is True

    # Check connection in db
    conn = await test_db.get_business_connection("conn_abc123")
    assert conn is not None
    assert conn["can_reply"] == 1
    assert conn["is_active"] == 1
    assert conn["user_telegram_id"] == 12345678

    # Now simulate disable
    conn_obj.disabled = True
    conn_obj.rights.reply = False
    update2 = SimpleNamespace(connection=conn_obj, qts=11)
    res2 = await adapter.handle_connect(update2, bot_telegram_id=9999)
    assert res2["is_active"] is False
    assert res2["can_reply"] is False


@pytest.mark.asyncio
async def test_business_incoming_and_human_takeover(test_db: TenantDatabase) -> None:
    adapter = TelegramBusinessAdapter(test_db)
    
    # Connect
    rights = SimpleNamespace(reply=True)
    conn_obj = SimpleNamespace(connection_id="conn_takeover", user_id=111, dc_id=2, disabled=False, rights=rights)
    await adapter.handle_connect(SimpleNamespace(connection=conn_obj, qts=1), bot_telegram_id=999)

    # Customer message (incoming, out=False)
    peer = SimpleNamespace(user_id=55555)
    msg1 = SimpleNamespace(id=1, peer_id=peer, from_id=SimpleNamespace(user_id=55555), message="Fiyatlar nedir?", out=False)
    up1 = SimpleNamespace(connection_id="conn_takeover", message=msg1)

    job_res = await adapter.handle_message(up1, bot_telegram_id=999)
    assert job_res is not None
    assert job_res["action"] == "created"

    # Second incoming customer message within 30s debounces/appends
    msg2 = SimpleNamespace(id=2, peer_id=peer, from_id=SimpleNamespace(user_id=55555), message="Ve randevu var mı?", out=False)
    up2 = SimpleNamespace(connection_id="conn_takeover", message=msg2)
    job_res2 = await adapter.handle_message(up2, bot_telegram_id=999)
    assert job_res2 is not None
    assert job_res2["action"] == "updated"

    # Duplicate message should be ignored by inbox
    dup_res = await adapter.handle_message(up2, bot_telegram_id=999)
    assert dup_res is None

    # Human owner replies directly from phone (out=True, from_id=111 != bot 999)
    msg_owner = SimpleNamespace(id=3, peer_id=peer, from_id=SimpleNamespace(user_id=111), message="Merhaba ben bakıyorum", out=True)
    up_owner = SimpleNamespace(connection_id="conn_takeover", message=msg_owner)
    takeover_res = await adapter.handle_message(up_owner, bot_telegram_id=999)
    assert takeover_res is not None
    assert takeover_res["action"] == "human_takeover"

    # Verify that waiting job was cancelled
    conn = await test_db.get_business_connection("conn_takeover")
    assert conn is not None
    thread = await test_db.get_or_create_dm_thread(1, conn["account_id"], "conn_takeover", 55555)
    assert thread["human_takeover"] == 1


@pytest.mark.asyncio
async def test_business_router_eligibility(test_db: TenantDatabase) -> None:
    router = BusinessRouter(test_db)
    
    # Nonexistent connection
    r1 = await router.route_connection("invalid_conn")
    assert r1.can_proceed is False
    assert r1.reason == "connection_not_found"

    # Setup valid connection but inactive license
    adapter = TelegramBusinessAdapter(test_db)
    rights = SimpleNamespace(reply=True)
    conn_obj = SimpleNamespace(connection_id="conn_lic_check", user_id=777, dc_id=2, disabled=False, rights=rights)
    await adapter.handle_connect(SimpleNamespace(connection=conn_obj, qts=1), bot_telegram_id=999)

    r2 = await router.route_connection("conn_lic_check")
    assert r2.can_proceed is False
    assert r2.reason == "license_expired"

    # Extend license
    conn = await test_db.get_business_connection("conn_lic_check")
    assert conn is not None
    future_date = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    async with aiosqlite.connect(test_db.db_path) as db:
        await db.execute(
            "UPDATE account_licenses SET bot_sub_expires_at = ? WHERE account_id = ?",
            (future_date, conn["account_id"])
        )
        await db.commit()

    r3 = await router.route_connection("conn_lic_check")
    assert r3.can_proceed is True
    assert r3.reason == "eligible"


@pytest.mark.asyncio
async def test_creator_catalog_isolation_lara_and_geisha(test_db: TenantDatabase) -> None:
    catalog = CreatorCatalogService(test_db)

    # Add media for Lara
    lara_media = await catalog.add_media(
        tenant_id=1,
        account_id=1,
        creator_name="Lara",
        media_type="photo",
        title="Lara Özel Fotoğraf 1",
        description="Özel stüdyo çekimi",
        storage_path="/secure/lara/p1.jpg"
    )

    # Add media for Geisha
    geisha_media = await catalog.add_media(
        tenant_id=1,
        account_id=2,
        creator_name="Geisha",
        media_type="video",
        title="Geisha Dans Videosu",
        description="4K dans videosu",
        storage_path="/secure/geisha/v1.mp4"
    )

    # Lara sees only her media
    lara_items = await catalog.list_media(1, "Lara")
    assert len(lara_items) == 1
    assert lara_items[0]["id"] == lara_media
    assert lara_items[0]["title"] == "Lara Özel Fotoğraf 1"

    # Geisha sees only her media
    geisha_items = await catalog.list_media(1, "Geisha")
    assert len(geisha_items) == 1
    assert geisha_items[0]["id"] == geisha_media

    # Geisha cannot create an offer using Lara's media
    with pytest.raises(CreatorCatalogError):
        await catalog.create_offer(
            tenant_id=1,
            media_id=lara_media,
            seller_name="Geisha",
            revenue_channel_id=-1001234567,
            revenue_channel_title="Geisha Kanal",
            stars_price=250
        )

    # Lara creates offer for her channel
    offer_id = await catalog.create_offer(
        tenant_id=1,
        media_id=lara_media,
        seller_name="Lara",
        revenue_channel_id=-100998877,
        revenue_channel_title="Lara VIP Kanal",
        stars_price=500
    )
    assert offer_id > 0

    # Sales ledger tracking for Lara
    revenue = CreatorRevenueService(test_db)
    await test_db.record_creator_sale(
        offer_id=offer_id,
        seller_name="Lara",
        stars_amount=500,
        telegram_transaction_id="tx_test_lara_001",
        buyer_telegram_id=987654
    )

    lara_summary = await revenue.get_seller_summary("Lara")
    assert lara_summary["total_sales"] == 1
    assert lara_summary["total_stars"] == 500
    assert lara_summary["unique_buyers"] == 1

    # Geisha has 0 sales
    geisha_summary = await revenue.get_seller_summary("Geisha")
    assert geisha_summary["total_sales"] == 0
    assert geisha_summary["total_stars"] == 0

    # Test refund: process reversal entry (ters kayıt) without deleting original history
    refund_success = await revenue.record_refund(
        original_transaction_id="tx_test_lara_001",
        refund_transaction_id="tx_test_lara_001_ref",
        reason="user_requested_refund"
    )
    assert refund_success is True

    # Revenue summary after refund: total_stars nets to 0, total_refunds is 1
    lara_summary_refunded = await revenue.get_seller_summary("Lara")
    assert lara_summary_refunded["total_sales"] == 1
    assert lara_summary_refunded["total_stars"] == 0
    assert lara_summary_refunded["total_refunds"] == 1



def test_render_business_first_reply_menu() -> None:
    settings = {
        "welcome_message": "Hoş geldiniz!",
        "services": [
            {"name": "VIP Sohbet", "price": "100 ⭐", "description": "Özel mesajlaşma"},
            {"name": "Grup Erişimi", "price": "200 ⭐", "description": "Duyuru grubu"}
        ],
        "invite_text": "VIP Kulüp",
        "invite_url": "https://t.me/vipclub"
    }
    offers = [
        {"title": "Özel Fotoğraf Seti", "stars_price": 350, "revenue_channel_title": "Lara VIP"}
    ]
    rendered = render_business_first_reply(settings, offers)
    assert "VIP Sohbet" in rendered
    assert "100 ⭐" in rendered
    assert "Özel Fotoğraf Seti" in rendered
    assert "350 ⭐" in rendered
    assert "https://t.me/vipclub" in rendered


@pytest.mark.asyncio
async def test_business_dm_worker_batch_processing(test_db: TenantDatabase) -> None:
    from launchers.business_dm_worker import BusinessDMWorker

    # Setup connection and eligible license
    adapter = TelegramBusinessAdapter(test_db)
    rights = SimpleNamespace(reply=True)
    conn_obj = SimpleNamespace(connection_id="conn_worker_test", user_id=888, dc_id=2, disabled=False, rights=rights)
    await adapter.handle_connect(SimpleNamespace(connection=conn_obj, qts=1), bot_telegram_id=999)

    conn = await test_db.get_business_connection("conn_worker_test")
    assert conn is not None
    await test_db.update_account_dm_settings(conn["account_id"], 1, account_dm_settings())
    await test_db.get_or_create_dm_thread(1, conn["account_id"], "conn_worker_test", 12345)
    future_date = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    async with aiosqlite.connect(test_db.db_path) as db:
        await db.execute(
            "UPDATE account_licenses SET bot_sub_expires_at = ? WHERE account_id = ?",
            (future_date, conn["account_id"])
        )
        await db.commit()

    # Schedule a job with past due_at so it is immediately due
    past_due = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
    job_info = await test_db.schedule_or_update_dm_job(
        tenant_id=1,
        account_id=conn["account_id"],
        connection_id="conn_worker_test",
        chat_id=12345,
        incoming_text="Merhaba fiyat listesi alabilir miyim?",
        message_id=50,
        generation=conn["generation"],
        delay_seconds=0
    )
    assert job_info is not None
    # Force due_at into past
    async with aiosqlite.connect(test_db.db_path) as db:
        await db.execute("UPDATE account_dm_jobs SET due_at = ? WHERE id = ?", (past_due, job_info["job_id"]))
        await db.commit()

    # Create worker with mocked transport send_message
    worker = BusinessDMWorker(db_path=test_db.db_path)
    worker.transport.send_message = AsyncMock(return_value=True)

    processed = await worker.process_one_batch()
    assert processed == 1
    worker.transport.send_message.assert_awaited_once()

    # Verify job status in db is completed
    async with aiosqlite.connect(test_db.db_path) as db:
        cursor = await db.execute("SELECT status FROM account_dm_jobs WHERE id = ?", (job_info["job_id"],))
        row = await cursor.fetchone()
        assert row is not None
        assert row[0] == "completed"


@pytest.mark.asyncio
async def test_miniapp_business_account_carrier_switch(test_db: TenantDatabase) -> None:
    account = await test_db.get_or_create_account(
        tenant_id=1, owner_telegram_id=999000, account_name="Test Switch Account", dm_carrier="userbot"
    )
    assert account["dm_carrier"] == "userbot"

    # Switch carrier to business
    switched = await test_db.set_account_dm_carrier(account["id"], "business")
    assert switched is True

    updated = await test_db.get_account(account["id"])
    assert updated is not None
    assert updated["dm_carrier"] == "business"

    # Invalid carrier rejected
    bad_switch = await test_db.set_account_dm_carrier(account["id"], "invalid_carrier")
    assert bad_switch is False


@pytest.mark.asyncio
async def test_dm_reply_service_ai_generation(test_db: TenantDatabase) -> None:
    account = await test_db.get_or_create_account(
        tenant_id=1, owner_telegram_id=999111, account_name="AI Reply Test Account"
    )
    future_date = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    async with aiosqlite.connect(test_db.db_path) as db:
        await db.execute(
            """
            UPDATE account_licenses
            SET bot_sub_expires_at = ?, gpt_addon_expires_at = ?
            WHERE account_id = ?
            """,
            (future_date, future_date, account["id"])
        )
        await db.commit()

    mock_grok = MagicMock()
    mock_grok.generate_reply = AsyncMock(return_value="Merhaba! Size nasıl yardımcı olabilirim?")
    await test_db.update_account_dm_settings(
        account["id"], 1,
        account_dm_settings(gpt_enabled=True, first_reply_enabled=False, persona_prompt="Neşeli konuş.")
    )

    reply_service = DMReplyService(db=test_db, grok_client=mock_grok)

    res = await reply_service.generate_reply(
        tenant_id=1,
        account_id=account["id"],
        chat_id=12345,
        incoming_texts=["Fiyatlar nedir?", "Bilgi alabilir miyim?"],
        is_first_reply=False
    )

    assert res == "Merhaba! Size nasıl yardımcı olabilirim?"
    mock_grok.generate_reply.assert_awaited_once()
    await_args = mock_grok.generate_reply.await_args
    assert await_args is not None
    _, kwargs = await_args
    assert kwargs["user_text"] == "Fiyatlar nedir?\nBilgi alabilir miyim?"
    assert "AI destekli Telegram asistanısın" in kwargs["system_prompt"]
    assert "Neşeli konuş." in kwargs["system_prompt"]


@pytest.mark.asyncio
async def test_business_dm_seller_isolation_switches_and_adult_gate(test_db: TenantDatabase) -> None:
    lara = await test_db.get_or_create_account(1, 1201, "Lara", "business")
    geisha = await test_db.get_or_create_account(1, 1202, "Geisha", "business")
    future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    async with aiosqlite.connect(test_db.db_path) as sql:
        await sql.execute(
            "UPDATE account_licenses SET bot_sub_expires_at = ?, gpt_addon_expires_at = ? WHERE account_id IN (?, ?)",
            (future, future, lara["id"], geisha["id"])
        )
        await sql.commit()
    await test_db.upsert_business_connection(lara["id"], 101, "lara-business", 1201, 2, True, True)
    await test_db.upsert_business_connection(geisha["id"], 102, "geisha-business", 1202, 2, True, True)
    await test_db.get_or_create_dm_thread(1, lara["id"], "lara-business", 555)
    await test_db.get_or_create_dm_thread(1, geisha["id"], "geisha-business", 555)
    await test_db.update_account_dm_settings(lara["id"], 1, account_dm_settings(
        persona_prompt="Lara'nın ayrı personası", gpt_enabled=True, adult_mode_enabled=True
    ))
    await test_db.update_account_dm_settings(geisha["id"], 1, account_dm_settings(
        persona_prompt="Geisha'nın ayrı personası", gpt_enabled=True
    ))
    lara_media = await test_db.create_creator_media(1, lara["id"], "Lara", "photo", "Lara Seti", "", "lara.jpg")
    geisha_media = await test_db.create_creator_media(1, geisha["id"], "Geisha", "photo", "Geisha Seti", "", "geisha.jpg")
    await test_db.create_creator_offer(lara_media, "Lara", 0, "", 100)
    await test_db.create_creator_offer(geisha_media, "Geisha", 0, "", 200)
    mock_grok = MagicMock()
    mock_grok.generate_reply = AsyncMock(return_value="Yanıt")
    service = DMReplyService(test_db, mock_grok)

    lara_menu = await service.generate_reply(1, lara["id"], 555, ["Merhaba"], True)
    geisha_menu = await service.generate_reply(1, geisha["id"], 555, ["Merhaba"], True)
    assert "Lara Seti" in lara_menu and "Geisha Seti" not in lara_menu
    assert "Geisha Seti" in geisha_menu and "Lara Seti" not in geisha_menu
    assert "AI asistanı" in lara_menu

    assert await service.generate_reply(1, lara["id"], 555, ["/adult_on"], False) == \
        "Bu sohbet modu şu anda kullanılamıyor. Normal sohbetle devam edebiliriz."
    await service.generate_reply(1, lara["id"], 555, ["Selam"], False)
    lara_kwargs = mock_grok.generate_reply.await_args.kwargs
    assert "Lara'nın ayrı personası" in lara_kwargs["system_prompt"]
    assert "cinsel açıdan açık içerik üretme" in lara_kwargs["system_prompt"]

    await test_db.update_thread_adult_state(lara["id"], "lara-business", 555, verified=True)
    assert "açıldı" in await service.generate_reply(1, lara["id"], 555, ["/adult_on"], False)
    await service.generate_reply(1, lara["id"], 555, ["Devam"], False)
    assert "Yetişkin sohbet modu" in mock_grok.generate_reply.await_args.kwargs["system_prompt"]
    assert "kapatıldı" in await service.generate_reply(1, lara["id"], 555, ["/adult_off"], False)

    await service.generate_reply(1, geisha["id"], 555, ["Selam"], False)
    geisha_kwargs = mock_grok.generate_reply.await_args.kwargs
    assert "Geisha'nın ayrı personası" in geisha_kwargs["system_prompt"]
    assert "Lara'nın ayrı personası" not in geisha_kwargs["system_prompt"]
    assert geisha_kwargs["context_messages"] == []

    await test_db.update_account_dm_settings(lara["id"], 1, account_dm_settings(
        is_enabled=False, gpt_enabled=True
    ))
    calls = mock_grok.generate_reply.await_count
    assert await service.generate_reply(1, lara["id"], 555, ["Selam"], False) is None
    assert mock_grok.generate_reply.await_count == calls

    await test_db.update_account_dm_settings(lara["id"], 1, account_dm_settings(
        is_enabled=True, gpt_enabled=False, first_reply_enabled=False
    ))
    assert await service.generate_reply(1, lara["id"], 555, ["Selam"], False) is None
    assert mock_grok.generate_reply.await_count == calls


@pytest.mark.asyncio
async def test_business_worker_drops_stale_ai_reply_without_losing_new_message(test_db: TenantDatabase) -> None:
    from launchers.business_dm_worker import BusinessDMWorker

    account = await test_db.get_or_create_account(1, 1601, "Lara", "business")
    await test_db.upsert_business_connection(account["id"], 999, "stale-conn", 1601, 2, True, True)
    await test_db.get_or_create_dm_thread(1, account["id"], "stale-conn", 555)
    future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    async with aiosqlite.connect(test_db.db_path) as sql:
        await sql.execute(
            "UPDATE account_licenses SET bot_sub_expires_at = ?, gpt_addon_expires_at = ? WHERE account_id = ?",
            (future, future, account["id"])
        )
        await sql.commit()
    await test_db.update_account_dm_settings(account["id"], 1, account_dm_settings(
        first_reply_enabled=False, gpt_enabled=True
    ))
    job = await test_db.schedule_or_update_dm_job(1, account["id"], "stale-conn", 555, "Selam", 1, 1, 0)
    async with aiosqlite.connect(test_db.db_path) as sql:
        await sql.execute("UPDATE account_dm_jobs SET due_at = '2000-01-01' WHERE id = ?", (job["job_id"],))
        await sql.commit()
    worker = BusinessDMWorker(db_path=test_db.db_path, bot_telegram_id=999)
    worker.transport.send_message = AsyncMock(return_value=True)

    async def slow_reply(**kwargs):
        await test_db.schedule_or_update_dm_job(1, account["id"], "stale-conn", 555, "/adult_off", 2, 1, 30)
        return "Eski yanıt"

    worker.reply_service.generate_reply = AsyncMock(side_effect=slow_reply)
    assert await worker.process_one_batch() == 1
    worker.transport.send_message.assert_not_awaited()
    latest = await test_db.get_dm_job(job["job_id"])
    assert latest["status"] == "waiting" and latest["last_incoming_message_id"] == 2
