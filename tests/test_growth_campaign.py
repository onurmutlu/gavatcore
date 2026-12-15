import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx

from core.growth_campaign import GrowthCampaign, day_bounds
from core.tenant_models import TenantDatabase


def setup_campaign(tmp_path):
    database = TenantDatabase(str(tmp_path / "growth.sqlite"))
    asyncio.run(database.initialize())
    campaign = GrowthCampaign(database.db_path)
    campaign.configure(enabled=True, start_hour=0, end_hour=24, interval_minutes=30, daily_group_cap=3)
    return database, campaign


def test_reservations_limits_pause_and_interval(tmp_path):
    _, campaign = setup_campaign(tmp_path)
    now = datetime(2026, 10, 4, 10, tzinfo=timezone.utc)
    first = campaign.prepare(-123, now)
    assert first and '?start=gc_' in first['text']
    assert campaign.prepare(-123, now) is None
    campaign.finish(first['id'], 'sent')
    assert campaign.prepare(-123, now + timedelta(minutes=29)) is None
    assert campaign.prepare(-123, now + timedelta(minutes=31))
    assert campaign.prepare(-123, now + timedelta(minutes=62))
    assert campaign.prepare(-123, now + timedelta(minutes=93)) is None
    campaign.configure(enabled=False)
    assert campaign.prepare(-999, now) is None


def test_hours_midnight_and_reinitialization(tmp_path):
    database, campaign = setup_campaign(tmp_path)
    campaign.configure(enabled=True, start_hour=10, end_hour=23)
    assert campaign.prepare(-1, datetime(2026,10,4,6,tzinfo=timezone.utc)) is None
    assert campaign.prepare(-1, datetime(2026,10,4,7,tzinfo=timezone.utc))
    assert campaign.prepare(-2, datetime(2026,10,4,20,tzinfo=timezone.utc)) is None
    assert day_bounds(datetime(2026,10,4,22,tzinfo=timezone.utc)) == (
        '2026-10-05', '2026-10-04 21:00:00', '2026-10-05 21:00:00')
    asyncio.run(database.initialize())
    assert campaign.settings()['enabled'] == 1


def test_performer_group_receives_relevant_offer(tmp_path):
    _, campaign = setup_campaign(tmp_path)
    offer = campaign.prepare(-123, group_title='Şovcu Arayış')
    assert offer['creative'] == 'creator_v1'
    assert '7 günlük' in offer['text']
    generic = campaign.prepare(-126, group_title='Arayış Sohbet')
    assert generic['creative'] != 'creator_v1'


def test_sales_and_baron_persona_share_one_daily_group_budget(tmp_path):
    from services.telegram.baron_campaign import approved_persona_messages
    _, campaign = setup_campaign(tmp_path)
    campaign.configure(enabled=True, start_hour=0, end_hour=24, daily_group_cap=1)
    persona = approved_persona_messages()[0]
    assert persona.endswith('Kızlar DM')
    assert not persona.endswith('Bayanlar DM')
    first_day = datetime(2026, 10, 4, 10, tzinfo=timezone.utc)
    sale = campaign.prepare(-123, first_day, persona_text=persona)
    assert sale['creative'] != 'baron_persona'
    assert 'start=gc_' in sale['text']
    campaign.finish(sale['id'], 'sent')
    assert campaign.prepare(-123, first_day + timedelta(hours=1), persona_text=persona) is None
    next_day = campaign.prepare(-123, first_day + timedelta(days=1), persona_text=persona)
    assert next_day['creative'] == 'baron_persona'
    assert next_day['text'] == persona
    assert campaign.prepare(-123, first_day + timedelta(days=1, hours=1), persona_text=persona) is None


def test_first_touch_frozen_invoice_and_only_new_customers_count(tmp_path):
    database, campaign = setup_campaign(tmp_path)
    first = campaign.prepare(-10)
    second = campaign.prepare(-20)
    token = first['text'].split('start=')[1]
    other_token = second['text'].split('start=')[1]
    assert not campaign.capture_lead(101, 'gc_fake')
    assert campaign.capture_lead(101, token)
    assert campaign.capture_lead(101, other_token)
    with sqlite3.connect(database.db_path) as db:
        tenant = db.execute("INSERT INTO tenants(telegram_id) VALUES(101)").lastrowid
        bot = db.execute("INSERT INTO tenant_bots(tenant_id,phone,bot_name) VALUES(?,'+101','test')", (tenant,)).lastrowid
        assert db.execute("SELECT COUNT(*) FROM growth_leads").fetchone()[0] == 1
        assert db.execute("SELECT group_id FROM growth_links l JOIN growth_leads g ON l.id=g.link_id").fetchone()[0] == -10

    async def pay():
        await database.record_payment_intent(tenant,bot,'bot_subscription',250,'first',101)
        assert campaign.report()['new_customers'] == 0
        assert not await database.apply_successful_payment('first','charge',payer_telegram_id=999,currency='XTR',total_amount=250)
        # Concurrent notifications must extend a license once.
        results = await asyncio.gather(*[
            database.apply_successful_payment('first','charge',payer_telegram_id=101,currency='XTR',total_amount=250)
            for _ in range(2)
        ])
        assert sorted(results) == [False, True]
        await database.record_payment_intent(tenant,bot,'bot_subscription',250,'renew',101)
        assert await database.apply_successful_payment('renew','renew-charge',payer_telegram_id=101,currency='XTR',total_amount=250)
        await database.record_payment_intent(tenant,bot,'gpt_addon',750,'ai',101)
        assert await database.apply_successful_payment('ai','ai-charge',payer_telegram_id=101,currency='XTR',total_amount=750)
    asyncio.run(pay())
    report = campaign.report()
    assert report['new_customers'] == 1
    assert report['paid_orders'] == 3
    assert report['gross_stars'] == 1250
    assert report['remaining'] == 4
    assert report['starts'] == 1
    assert next(s for s in report['sources'] if s['group_id'] == -10)['sales'] == 1


def test_expired_attribution_does_not_attach_to_new_invoice(tmp_path):
    database, campaign = setup_campaign(tmp_path)
    draft = campaign.prepare(-10)
    campaign.capture_lead(101,draft['text'].split('start=')[1])
    with sqlite3.connect(database.db_path) as db:
        tenant = db.execute("INSERT INTO tenants(telegram_id) VALUES(101)").lastrowid
        bot = db.execute("INSERT INTO tenant_bots(tenant_id,phone,bot_name) VALUES(?,'+101','test')",(tenant,)).lastrowid
        db.execute("UPDATE growth_leads SET first_seen=datetime('now','-8 days')")
    asyncio.run(database.record_payment_intent(tenant,bot,'bot_subscription',250,'expired',101))
    with sqlite3.connect(database.db_path) as db:
        assert db.execute("SELECT campaign_link_id FROM tenant_payments").fetchone()[0] is None


def test_growth_api_checks_live_super_admin_role(tmp_path, monkeypatch):
    from apis import miniapp_api as api
    database, _ = setup_campaign(tmp_path)
    monkeypatch.setattr(api, 'db', database)
    api.app.dependency_overrides[api.get_current_tenant] = lambda: {'tenant_id':1,'telegram_id':101,'role':'owner'}
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url='http://test') as client:
            assert (await client.get('/api/admin/growth')).status_code == 403
            assert (await client.put('/api/admin/growth',json={'enabled':True})).status_code == 403
            monkeypatch.setattr(database, 'is_super_admin', AsyncMock(return_value=True))
            monkeypatch.setattr(api, 'read_baron_runtime', lambda: {'active':False})
            response = await client.get('/api/admin/growth')
            assert response.status_code == 200
            assert response.json()['daily_goal'] == 5
            assert (await client.put('/api/admin/growth',json={'enabled':True,'start_hour':23,'end_hour':10})).status_code == 400
            assert (await client.put('/api/admin/growth',json={'enabled':False})).status_code == 200
    try:
        asyncio.run(run())
    finally:
        api.app.dependency_overrides.clear()


def test_scheduler_uses_marketing_and_respects_pause(tmp_path, monkeypatch):
    from services.telegram import baron_campaign as sender
    database, campaign = setup_campaign(tmp_path)
    monkeypatch.setattr(sender, 'BOT_DB', __import__('pathlib').Path(database.db_path))
    monkeypatch.setattr(sender, 'is_dedicated_account_paused', lambda: False)
    monkeypatch.setattr(sender, 'read_panel_settings', lambda: {'announcements_enabled':True,'group_ids':[-123],'interval_seconds':480})
    monkeypatch.setattr(sender, 'selected_writable_arayis_groups', lambda: {-123})
    config = sender.load_config()
    config['broadcast']['groups'] = [{'id':-123,'permission_confirmed':True}]
    effective = sender.effective_broadcast(config)
    assert effective['growth_campaign']
    assert effective['interval_seconds'] == 1800
    assert sender.get_next_broadcast_interval(3600) == 3600
    store = sender.Store(':memory:')
    client = SimpleNamespace(get_entity=AsyncMock(return_value=SimpleNamespace(megagroup=True)), send_message=AsyncMock())
    try:
        asyncio.run(sender.send_manual_broadcast(client,config,store,1))
        assert client.send_message.await_count == 1
        assert 'https://t.me/GawatBabaBot?start=gc_' in client.send_message.call_args.args[1]
        assert campaign.report()['sent'] == 1
        campaign.configure(enabled=False)
        assert not sender.effective_broadcast(config)['enabled']
        asyncio.run(sender.send_manual_broadcast(client,config,store,2))
        assert client.send_message.await_count == 1
    finally:
        store.db.close()


def test_sales_start_requires_valid_token_and_private_chat(tmp_path):
    from telegram_miniapp_bot import GavatCorePanelBot
    database, campaign = setup_campaign(tmp_path)
    draft = campaign.prepare(-10)
    token = draft['text'].split('start=')[1]
    bot = GavatCorePanelBot.__new__(GavatCorePanelBot)
    bot.db = database
    bot.stats = {'users':set(),'commands_used':0}
    event = SimpleNamespace(is_private=True, raw_text='/start '+token,
                            get_sender=AsyncMock(return_value=SimpleNamespace(id=101,first_name='Test')),
                            reply=AsyncMock())
    asyncio.run(bot.handle_start(event))
    assert '2.990 ⭐' in event.reply.call_args.args[0]
    assert '14.990 ⭐' in event.reply.call_args.args[0]
    assert campaign.report()['starts'] == 1
    event.reply.reset_mock()
    event.raw_text = '/start pricing'
    asyncio.run(bot.handle_start(event))
    assert '2.990 ⭐' in event.reply.call_args.args[0]
    assert campaign.report()['starts'] == 1  # Public links are not a group lead.
    event.reply.reset_mock()
    event.is_private = False
    asyncio.run(bot.handle_start(event))
    event.reply.assert_not_called()


def test_concurrent_reservations_only_one_sender_claims_slot(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    _, campaign = setup_campaign(tmp_path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: campaign.prepare(-100), range(2)))
    assert sum(item is not None for item in outcomes) == 1


def test_recurring_worker_sends_tracked_product_message(tmp_path, monkeypatch):
    from pathlib import Path
    from services.telegram import baron_campaign as sender
    database, campaign = setup_campaign(tmp_path)
    monkeypatch.setattr(sender,'BOT_DB',Path(database.db_path))
    monkeypatch.setattr(sender, 'is_dedicated_account_paused', lambda: False)
    monkeypatch.setattr(sender,'read_panel_settings',lambda: {'announcements_enabled':True,'group_ids':[-123],'interval_seconds':480})
    monkeypatch.setattr(sender,'selected_writable_arayis_groups',lambda: {-123})
    monkeypatch.setattr(sender,'refresh_group_catalog',AsyncMock())
    class EndCycle(Exception):
        pass
    async def stop(_):
        raise EndCycle()
    monkeypatch.setattr(sender.asyncio,'sleep',stop)
    config = sender.load_config()
    config['broadcast']['groups'] = [{'id':-123,'permission_confirmed':True}]
    store = sender.Store(':memory:')
    store.db.execute('INSERT INTO schedule VALUES(-123,0,0)')
    store.db.commit()
    client = SimpleNamespace(get_entity=AsyncMock(return_value=SimpleNamespace(megagroup=True)),send_message=AsyncMock())
    try:
        try:
            asyncio.run(sender.broadcast(client,config,store))
        except EndCycle:
            pass
        client.send_message.assert_awaited_once()
        assert campaign.report()['sent'] == 1
        assert 'start=gc_' in client.send_message.call_args.args[1]
    finally:
        store.db.close()


def test_forbidden_group_is_disabled_for_system_account_only(tmp_path, monkeypatch):
    from pathlib import Path
    from services.telegram import baron_campaign as sender
    database, _ = setup_campaign(tmp_path)
    monkeypatch.setattr(sender,'BOT_DB',Path(database.db_path))
    monkeypatch.setenv('GAVATCORE_SYSTEM_PHONE','+101')
    with sqlite3.connect(database.db_path) as db:
        for n in (1,2):
            tenant = db.execute('INSERT INTO tenants(telegram_id) VALUES(?)',(n,)).lastrowid
            bot = db.execute("INSERT INTO tenant_bots(tenant_id,phone,bot_name) VALUES(?,?,?)",(tenant,'+101' if n==1 else '+202',str(n))).lastrowid
            db.execute("INSERT INTO tenant_bot_groups(bot_id,telegram_group_id,group_title,is_active,can_send_messages) VALUES(?,-123,'Test',1,1)",(bot,))
    sender.disable_unwritable_group(-123)
    with sqlite3.connect(database.db_path) as db:
        assert db.execute('SELECT is_active,can_send_messages FROM tenant_bot_groups ORDER BY bot_id').fetchall() == [(0,0),(1,1)]
