import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import aiosqlite
import pytest
from fastapi import HTTPException

from core.tenant_models import TenantDatabase
from core.trial_access import TrialAccess, TOKEN_BUDGET
from apis import miniapp_api
from launchers import tenant_bot_worker


async def setup_trial(tmp_path):
    database = TenantDatabase(str(tmp_path / 'trial.db'))
    await database.initialize()
    tenant = await database.get_or_create_tenant(501)
    bot = await database.save_or_update_bot(tenant['id'], '+10000000000', 'Trial', 'session', 888, trial_days=0)
    return database, tenant['id'], bot, TrialAccess(database.db_path)


@pytest.mark.asyncio
async def test_trial_start_once_preserves_switches_and_rejects_other_bot(tmp_path):
    db, tenant, bot, trial = await setup_trial(tmp_path)
    before = await db.get_bot_dm_settings(bot)
    first, second = await asyncio.gather(trial.start(bot, tenant, 501), trial.start(bot, tenant, 501))
    assert first['expires_at'] == second['expires_at']
    assert first['active'] and first['calls_used'] == 0
    assert timedelta(days=6, hours=23) < datetime.fromisoformat(first['expires_at']) - datetime.utcnow() < timedelta(days=7)
    assert (await db.get_bot_dm_settings(bot)) == before
    other = await db.save_or_update_bot(tenant, '+10000000001', 'Other', 'other', 889, trial_days=0)
    with pytest.raises(ValueError):
        await trial.start(other, tenant, 501)


@pytest.mark.asyncio
async def test_active_licenses_not_replaced_and_foreign_access_rejected(tmp_path, monkeypatch):
    db, tenant, bot, trial = await setup_trial(tmp_path)
    await db.extend_license(tenant, bot, 'bot_subscription', 501, 'existing license', 'existing-license-1', 'admin')
    before = await db.get_bot_by_id(bot, tenant)
    with pytest.raises(ValueError):
        await trial.start(bot, tenant, 501)
    assert (await db.get_bot_by_id(bot, tenant))['bot_sub_expires_at'] == before['bot_sub_expires_at']
    monkeypatch.setattr(miniapp_api, 'db', db)
    for role in ('viewer', 'editor', 'admin'):
        with pytest.raises(HTTPException) as denied:
            await miniapp_api.start_trial(bot, {'tenant_id':tenant,'telegram_id':501,'role':role})
        assert denied.value.status_code == 403
    with pytest.raises(HTTPException):
        await miniapp_api.start_trial(bot, {'tenant_id':tenant+100,'telegram_id':999,'role':'owner'})


@pytest.mark.asyncio
async def test_concurrent_ai_reservation_limits_and_restart(tmp_path):
    db, tenant, bot, trial = await setup_trial(tmp_path)
    await trial.start(bot, tenant, 501)
    async with aiosqlite.connect(db.db_path) as connection:
        await connection.execute('UPDATE tenant_trials SET calls_used=199')
        await connection.commit()
    answers = await asyncio.gather(*(trial.reserve_ai(bot, f'req-{i}', 'Persona', 'Hello') for i in range(8)))
    assert sum(answers) == 1
    assert (await TrialAccess(db.db_path).status(bot, tenant))['calls_used'] == 200
    assert not await trial.reserve_ai(bot, 'extra', 'Persona', 'Hello')


@pytest.mark.asyncio
async def test_duplicate_and_token_budget_and_expiry(tmp_path):
    db, tenant, bot, trial = await setup_trial(tmp_path)
    await trial.start(bot, tenant, 501)
    assert await trial.reserve_ai(bot, 'same', 'Persona', 'Hello')
    assert not await trial.reserve_ai(bot, 'same', 'Persona', 'Hello')
    async with aiosqlite.connect(db.db_path) as connection:
        await connection.execute('UPDATE tenant_trials SET tokens_reserved=?', (TOKEN_BUDGET-1,))
        await connection.commit()
    assert not await trial.reserve_ai(bot, 'budget', '', '')
    async with aiosqlite.connect(db.db_path) as connection:
        await connection.execute("UPDATE tenant_trials SET tokens_reserved=0,expires_at='2000-01-01'")
        await connection.commit()
    assert not await trial.reserve_ai(bot, 'expired', '', '')
    assert not (await trial.start(bot, tenant, 501))['active']


@pytest.mark.asyncio
async def test_three_groups_and_paid_extension_removes_limit(tmp_path):
    db, tenant, bot, trial = await setup_trial(tmp_path)
    await trial.start(bot, tenant, 501)
    await db.sync_bot_groups(bot, [{'telegram_group_id':-100-i,'group_title':str(i),'can_send_messages':True} for i in range(4)])
    groups = await db.get_bot_groups(bot)
    for group in groups[:3]:
        await db.toggle_bot_group(bot, group['id'], True)
    with pytest.raises(ValueError):
        await db.toggle_bot_group(bot, groups[3]['id'], True)
    assert not await trial.group_allowed(bot, groups[3]['id'])
    original = (await db.get_bot_by_id(bot, tenant))['bot_sub_expires_at']
    result = await db.extend_license(tenant, bot, 'bot_subscription', 501, 'upgrade', 'upgrade-unique', 'admin')
    assert datetime.fromisoformat(result['expires_at']) == datetime.fromisoformat(original) + timedelta(days=30)
    await db.toggle_bot_group(bot, groups[3]['id'], True)
    assert await trial.group_allowed(bot, groups[3]['id'])


@pytest.mark.asyncio
async def test_worker_trial_generates_then_quota_blocks(tmp_path, monkeypatch):
    db, tenant, bot, trial = await setup_trial(tmp_path)
    await trial.start(bot, tenant, 501)
    await db.update_bot_dm_settings(bot, True, 'Hi', '[]', 'custom', 'Persona', True)
    active = await db.get_bot_by_id(bot, tenant)
    monkeypatch.setattr(tenant_bot_worker, 'load_enabled_bot', AsyncMock(return_value=active))
    monkeypatch.setattr(tenant_bot_worker, 'DM_DELAY_SECONDS', 0)
    worker = tenant_bot_worker.InboundDMWorker(SimpleNamespace(), bot, db)
    worker.grok = SimpleNamespace(is_configured=True, generate_reply=AsyncMock(return_value='Hello'))
    event = SimpleNamespace(raw_text='Hi', respond=AsyncMock())
    await worker.respond_after_delay(123, event)
    assert event.respond.await_count == 1
    assert (await trial.status(bot, tenant))['calls_used'] == 1
    async with aiosqlite.connect(db.db_path) as connection:
        await connection.execute('UPDATE tenant_trials SET calls_used=200')
        await connection.commit()
    worker.replies[123].clear()
    await worker.respond_after_delay(123, event)
    assert worker.grok.generate_reply.await_count == 1
    assert event.respond.await_count == 1
