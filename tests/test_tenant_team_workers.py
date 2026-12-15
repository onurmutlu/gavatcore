import asyncio
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import aiosqlite
import pytest
from fastapi import HTTPException

from apis import miniapp_api
from core.tenant_models import TenantDatabase
from launchers import tenant_bot_worker, tenant_worker_supervisor


@pytest.mark.asyncio
async def test_team_invitation_switch_roles_and_revocation(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "team.db"))
    await database.initialize()
    owner = await database.get_or_create_tenant(100, first_name="Owner")
    guest = await database.get_or_create_tenant(200, first_name="Guest")
    assert await database.get_membership(owner["id"], 100) == "owner"
    assert await database.get_membership(guest["id"], 200) == "owner"
    invite_id = await database.create_invitation(owner["id"], 200, "editor", 100)
    assert await database.get_membership(owner["id"], 200) is None
    assert (await database.pending_invitations(200))[0]["id"] == invite_id
    assert await database.accept_invitation(invite_id, 100) is None
    assert await database.accept_invitation(invite_id, 200) == owner["id"]
    assert await database.get_membership(owner["id"], 200) == "editor"
    monkeypatch.setattr(miniapp_api, "db", database)
    monkeypatch.setattr(miniapp_api, "JWT_SECRET", "test-secret-with-at-least-32-bytes-long")
    switched = await miniapp_api.switch_workspace(
        miniapp_api.SwitchWorkspaceRequest(tenant_id=owner["id"]),
        {"tenant_id": guest["id"], "telegram_id": 200, "role": "owner"},
    )
    authenticated = await miniapp_api.get_current_tenant("Bearer " + switched["token"])
    assert authenticated["role"] == "editor"
    assert switched["user"]["first_name"] == "Guest"
    with pytest.raises(HTTPException) as denied:
        miniapp_api.require_tenant_role(authenticated, "admin")
    assert denied.value.status_code == 403
    await database.remove_member(owner["id"], 200)
    with pytest.raises(HTTPException) as revoked:
        await miniapp_api.get_current_tenant("Bearer " + switched["token"])
    assert revoked.value.status_code == 401


@pytest.mark.asyncio
async def test_invitation_is_restricted_and_expires(tmp_path):
    database = TenantDatabase(str(tmp_path / "team.db"))
    await database.initialize()
    owner = await database.get_or_create_tenant(100)
    invite_id = await database.create_invitation(owner["id"], 200, "viewer", 100)
    async with aiosqlite.connect(database.db_path) as connection:
        await connection.execute("UPDATE tenant_invitations SET expires_at = '2000-01-01' WHERE id = ?", (invite_id,))
        await connection.commit()
    assert await database.accept_invitation(invite_id, 200) is None
    assert await database.get_membership(owner["id"], 200) is None


@pytest.mark.asyncio
async def test_worker_is_explicit_and_scoped_to_bot(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "workers.db"))
    await database.initialize()
    first = await database.get_or_create_tenant(100)
    second = await database.get_or_create_tenant(200)
    bot_id = await database.save_or_update_bot(first["id"], "+10000000000", "One", "test-session", 777)
    assert await tenant_worker_supervisor.eligible_bots(Path(database.db_path)) == {}
    assert not await database.set_bot_automation(bot_id, second["id"], True)
    assert await database.set_bot_automation(bot_id, first["id"], True)
    assert await tenant_worker_supervisor.eligible_bots(Path(database.db_path)) == {bot_id: 777}
    monkeypatch.setattr(miniapp_api, "db", database)
    with pytest.raises(HTTPException) as denied:
        await miniapp_api.set_bot_automation(
            bot_id, miniapp_api.BotAutomationRequest(enabled=False),
            {"tenant_id": first["id"], "telegram_id": 100, "role": "viewer"},
        )
    assert denied.value.status_code == 403
    with pytest.raises(ValueError):
        await database.save_or_update_bot(second["id"], "+10000000000", "Duplicate", "other-session", 777)
    async with aiosqlite.connect(database.db_path) as connection:
        await connection.execute(
            "UPDATE tenant_bots SET bot_sub_expires_at = ? WHERE id = ?",
            ((datetime.utcnow() - timedelta(days=1)).isoformat(), bot_id),
        )
        await connection.commit()
    assert await tenant_worker_supervisor.eligible_bots(Path(database.db_path)) == {}


@pytest.mark.asyncio
async def test_dashboard_pause_is_tenant_scoped_and_stops_worker(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "dashboard.db"))
    await database.initialize()
    first = await database.get_or_create_tenant(101)
    second = await database.get_or_create_tenant(202)
    first_id = await database.save_or_update_bot(first["id"], "+10000000001", "First", "session-a", 701)
    second_id = await database.save_or_update_bot(second["id"], "+10000000002", "Second", "session-b", 702)
    await database.set_bot_automation(first_id, first["id"], True)
    await database.set_bot_automation(second_id, second["id"], True)
    monkeypatch.setattr(miniapp_api, "db", database)
    before = await miniapp_api.get_dashboard({"tenant_id": first["id"], "role": "owner"})
    assert before["metrics"]["bots"] == 1
    assert before["metrics"]["paused"] == 0
    with pytest.raises(HTTPException) as denied:
        await miniapp_api.set_bot_pause(first_id, miniapp_api.BotPauseRequest(paused=True), {"tenant_id": first["id"], "role": "viewer"})
    assert denied.value.status_code == 403
    with pytest.raises(HTTPException) as missing:
        await miniapp_api.set_bot_pause(second_id, miniapp_api.BotPauseRequest(paused=True), {"tenant_id": first["id"], "role": "owner"})
    assert missing.value.status_code == 404
    await miniapp_api.set_bot_pause(first_id, miniapp_api.BotPauseRequest(paused=True), {"tenant_id": first["id"], "role": "owner"})
    assert (await miniapp_api.get_dashboard({"tenant_id": first["id"], "role": "owner"}))["metrics"]["paused"] == 1
    assert (await miniapp_api.get_dashboard({"tenant_id": second["id"], "role": "owner"}))["metrics"]["paused"] == 0
    assert first_id not in await tenant_worker_supervisor.eligible_bots(Path(database.db_path))
    await miniapp_api.set_bot_pause(first_id, miniapp_api.BotPauseRequest(paused=False), {"tenant_id": first["id"], "role": "owner"})
    assert (await database.get_bot_by_id(first_id, first["id"]))["automation_enabled"] == 1
    assert first_id in await tenant_worker_supervisor.eligible_bots(Path(database.db_path))


@pytest.mark.asyncio
async def test_super_admin_dashboard_includes_dedicated_broadcasts(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "dashboard.db"))
    await database.initialize()
    tenant = await database.get_or_create_tenant(101)
    async with aiosqlite.connect(database.db_path) as connection:
        await connection.execute("UPDATE tenants SET role='super_admin' WHERE id=?", (tenant["id"],))
        await connection.commit()
    campaign_path = tmp_path / "campaign.db"
    with sqlite3.connect(campaign_path) as connection:
        connection.execute("CREATE TABLE broadcast_deliveries (status TEXT, created REAL)")
        connection.executemany("INSERT INTO broadcast_deliveries VALUES (?,?)", [
            ("sent", time.time()), ("sent", time.time()),
            ("failed", time.time()), ("sent", time.time() - 90000),
        ])
    monkeypatch.setattr(miniapp_api, "db", database)
    monkeypatch.setattr(miniapp_api, "BARON_CAMPAIGN_DB", campaign_path)
    result = await miniapp_api.get_dashboard({"tenant_id": tenant["id"], "telegram_id": 101, "role": "owner"})
    assert result["metrics"]["sent_24h"] == 2
    assert result["metrics"]["failed_24h"] == 1
    assert result["baron_automatic_included"] is True


@pytest.mark.asyncio
async def test_supervisor_starts_and_stops_enabled_worker(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "workers.db"))
    await database.initialize()
    tenant = await database.get_or_create_tenant(100)
    bot_id = await database.save_or_update_bot(tenant["id"], "+10000000000", "One", "test-session", 777)
    await database.set_bot_automation(bot_id, tenant["id"], True)
    supervisor = tenant_worker_supervisor.TenantWorkerSupervisor(Path(database.db_path))

    class FakeProcess:
        pid = 321
        returncode = None

        def terminate(self):
            self.returncode = 0

        async def wait(self):
            return self.returncode

    async def fake_spawn(requested_bot_id):
        assert requested_bot_id == bot_id
        return FakeProcess()

    monkeypatch.setattr(supervisor, "spawn_worker", fake_spawn)
    await supervisor.reconcile()
    assert (await database.get_worker_status(bot_id))["state"] == "starting"
    await supervisor.reconcile()
    assert (await database.get_worker_status(bot_id))["state"] == "running"
    await database.set_bot_automation(bot_id, tenant["id"], False)
    await supervisor.reconcile()
    assert (await database.get_worker_status(bot_id))["state"] == "stopped"


@pytest.mark.asyncio
async def test_dedicated_account_cannot_start_second_worker(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "dedicated.db"))
    await database.initialize()
    owner = await database.get_or_create_tenant(100)
    async with aiosqlite.connect(database.db_path) as connection:
        await connection.execute("UPDATE tenants SET role = 'super_admin' WHERE id = ?", (owner["id"],))
        await connection.commit()
    monkeypatch.setenv("GAVATCORE_SYSTEM_PHONE", "+10000000000")
    dedicated_id = await database.save_or_update_bot(owner["id"], "+10000000000", "Dedicated", "session-1", 777)
    duplicate_id = await database.save_or_update_bot(owner["id"], "+10000000001", "Duplicate", "session-2", 777)
    assert dedicated_id != duplicate_id
    await database.set_bot_automation(duplicate_id, owner["id"], True)
    assert await tenant_worker_supervisor.eligible_bots(Path(database.db_path)) == {}
    monkeypatch.setattr(miniapp_api, "db", database)
    with pytest.raises(HTTPException) as blocked:
        await miniapp_api.set_bot_automation(
            duplicate_id, miniapp_api.BotAutomationRequest(enabled=True),
            {"tenant_id": owner["id"], "telegram_id": 100, "role": "owner"},
        )
    assert blocked.value.status_code == 409


@pytest.mark.asyncio
async def test_inbound_worker_cancels_when_human_replies(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "dm.db"))
    await database.initialize()
    async def active_bot(_bot_id):
        return {"gpt_addon_expires_at": None}
    monkeypatch.setattr(tenant_bot_worker, "load_enabled_bot", active_bot)
    monkeypatch.setattr(tenant_bot_worker, "DM_DELAY_SECONDS", 0.03)
    worker = tenant_bot_worker.InboundDMWorker(SimpleNamespace(), 9, database)
    replies = []

    class Event:
        is_private = True
        raw_text = "Merhaba"
        chat_id = 700

        async def get_sender(self):
            return SimpleNamespace(bot=False, is_self=False)

        async def respond(self, text):
            replies.append(text)

    event = Event()
    await worker.on_incoming(event)
    await worker.on_outgoing(event)
    await asyncio.sleep(0.05)
    assert replies == []
    await worker.on_incoming(event)
    await asyncio.sleep(0.05)
    assert replies == ["Selam! Nasıl yardımcı olabilirim?"]
    event.raw_text = "/ai_off"
    await worker.on_incoming(event)
    assert await database.get_dm_preference(9, 700) is False
    event.raw_text = "Yeniden merhaba"
    await worker.on_incoming(event)
    assert 700 not in worker.pending
    event.raw_text = "/ai_on"
    await worker.on_incoming(event)
    assert await database.get_dm_preference(9, 700) is True


@pytest.mark.asyncio
async def test_first_dm_reply_renders_services_and_is_sent_once(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "first-reply.db"))
    await database.initialize()
    await database.update_bot_dm_settings(
        bot_id=9,
        is_enabled=True,
        welcome_message="Sonraki yanıt",
        rules_json="[]",
        character_id="lara",
        custom_prompt="",
        gpt_enabled=False,
        first_reply_enabled=True,
        first_reply_text="Hoş geldin",
        services_json='[{"name":"Özel yayın","price":"250 ⭐","description":"30 dakika"}]',
        invite_text="Grubumuza gel",
        invite_url="https://t.me/example",
    )

    async def active_bot(_bot_id):
        return {"gpt_addon_expires_at": None}

    monkeypatch.setattr(tenant_bot_worker, "load_enabled_bot", active_bot)
    monkeypatch.setattr(tenant_bot_worker, "FIRST_REPLY_DELAY_SECONDS", 0.01)
    monkeypatch.setattr(tenant_bot_worker, "DM_DELAY_SECONDS", 0.01)
    worker = tenant_bot_worker.InboundDMWorker(SimpleNamespace(), 9, database)
    replies = []

    class Event:
        is_private = True
        raw_text = "Merhaba"
        chat_id = 701

        async def get_sender(self):
            return SimpleNamespace(bot=False, is_self=False)

        async def respond(self, text):
            replies.append(text)

    event = Event()
    await worker.on_incoming(event)
    await asyncio.sleep(0.03)
    assert "Özel yayın — 250 ⭐" in replies[0]
    assert "Grubumuza gel: https://t.me/example" in replies[0]
    assert await database.has_sent_first_reply(9, 701)

    worker.replies[701].clear()
    await worker.on_incoming(event)
    await asyncio.sleep(0.03)
    assert replies == [replies[0], "Sonraki yanıt"]


@pytest.mark.asyncio
async def test_one_time_broadcast_job_is_scoped_to_selected_writable_groups(tmp_path):
    database = TenantDatabase(str(tmp_path / "broadcast.db"))
    await database.initialize()
    tenant = await database.get_or_create_tenant(100)
    bot_id = await database.save_or_update_bot(tenant["id"], "+10000000000", "Lara", "session", 777)
    await database.set_bot_automation(bot_id, tenant["id"], True)
    await database.sync_bot_groups(bot_id, [
        {"telegram_group_id": -1001, "group_title": "Seçili", "can_send_messages": True},
        {"telegram_group_id": -1002, "group_title": "Kapalı", "can_send_messages": True},
        {"telegram_group_id": -1003, "group_title": "Yetkisiz", "can_send_messages": False},
    ])
    groups = await database.get_bot_groups(bot_id)
    selected = next(group for group in groups if group["telegram_group_id"] == -1001)
    await database.toggle_bot_group(bot_id, selected["id"], True)
    templates = await database.get_bot_templates(bot_id, tenant["id"], 100)
    job_id = await database.create_broadcast_job(bot_id, tenant["id"], 100, templates[0]["id"])
    job = await database.claim_next_broadcast_job(bot_id)
    assert job["id"] == job_id
    deliveries = await database.get_pending_broadcast_deliveries(job_id)
    assert [delivery["telegram_group_id"] for delivery in deliveries] == [-1001]
    await database.record_broadcast_delivery(job_id, deliveries[0]["id"], "sent", 55)
    saved = (await database.list_broadcast_jobs(bot_id, tenant["id"]))[0]
    assert saved["status"] == "completed"
    assert saved["sent_count"] == 1


@pytest.mark.asyncio
async def test_delete_bot_cascade_and_api(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "delete_bot.db"))
    await database.initialize()
    tenant = await database.get_or_create_tenant(100, first_name="Owner")
    bot_id = await database.save_or_update_bot(tenant["id"], "+905551234567", "TestBot", "session-token", 99901)
    await database.set_bot_automation(bot_id, tenant["id"], True)
    await database.sync_bot_groups(bot_id, [
        {"telegram_group_id": -2001, "group_title": "Group 1", "can_send_messages": True}
    ])
    async with aiosqlite.connect(database.db_path) as db_conn:
        await db_conn.execute(
            "INSERT INTO tenant_bot_workers (bot_id, pid, state) VALUES (?, ?, ?)",
            (bot_id, 99999, "active"),
        )
        await db_conn.commit()

    # API verification setup
    monkeypatch.setattr(miniapp_api, "db", database)
    admin_tenant = {"tenant_id": tenant["id"], "telegram_id": 100, "role": "admin"}
    viewer_tenant = {"tenant_id": tenant["id"], "telegram_id": 100, "role": "viewer"}

    # Role enforcement: viewer cannot delete
    with pytest.raises(HTTPException) as role_err:
        await miniapp_api.delete_bot(bot_id, viewer_tenant)
    assert role_err.value.status_code == 403

    # Admin successfully deletes bot
    res = await miniapp_api.delete_bot(bot_id, admin_tenant)
    assert res["success"] is True
    assert "TestBot" in res["message"]

    # Verify bot is gone from database
    assert await database.get_bot_by_id(bot_id, tenant["id"]) is None
    worker_state = await database.get_worker_status(bot_id)
    assert worker_state["pid"] is None
    assert worker_state["state"] == "stopped"
    assert await database.get_bot_groups(bot_id) == []

    # Deleting nonexistent bot raises 404
    with pytest.raises(HTTPException) as not_found_err:
        await miniapp_api.delete_bot(bot_id, admin_tenant)
    assert not_found_err.value.status_code == 404
