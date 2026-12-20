"""Run only Asil Baron's delayed, inbound DM responder from the linked panel session."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path

import aiosqlite
from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.sessions import StringSession

from core.tenant_models import DB_PATH
from services.telegram.asil_baron.dm import AsilBaronDMHandler
from services.telegram.baron_campaign import (
    Store,
    broadcast,
    effective_broadcast,
    get_next_broadcast_interval,
    load_config,
)


ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
log = logging.getLogger("gavatcore.asil_baron_dm_worker")


def stagger_campaign_start(store: Store, campaign: dict) -> None:
    """Preserve rotation while spacing due posts across the configured groups."""
    now = time.time()
    delay = campaign.get("initial_delay_seconds", 30)
    with store.db:
        accumulated = delay
        for group in campaign["groups"]:
            chat = int(group["id"])
            due = now + accumulated
            store.db.execute(
                """INSERT INTO schedule(chat, next_at, cursor) VALUES(?, ?, 0)
                   ON CONFLICT(chat) DO UPDATE SET next_at = MAX(schedule.next_at, excluded.next_at)""",
                (chat, due),
            )
            accumulated += get_next_broadcast_interval(campaign.get("send_gap_seconds", 480))


async def load_panel_persona(database_path: Path, bot_id: int, tenant_id: int) -> str:
    """Read the exact linked account's current persona for every AI request."""
    async with aiosqlite.connect(database_path) as connection:
        row = await (await connection.execute(
            """SELECT d.custom_prompt FROM tenant_bot_dm_settings d
               JOIN tenant_bots b ON b.id = d.bot_id
               JOIN tenants t ON t.id = b.tenant_id
               WHERE b.id = ? AND b.tenant_id = ? AND b.is_active = 1
                 AND t.role = 'super_admin'""", (bot_id, tenant_id),
        )).fetchone()
    if row is None:
        raise RuntimeError("Linked account persona is unavailable")
    return str(row[0] or "")


async def load_panel_switches(database_path: Path, bot_id: int, tenant_id: int) -> dict:
    async with aiosqlite.connect(database_path) as connection:
        row = await (await connection.execute(
            """SELECT d.is_enabled, d.gpt_enabled, b.automation_paused FROM tenant_bot_dm_settings d
               JOIN tenant_bots b ON b.id=d.bot_id JOIN tenants t ON t.id=b.tenant_id
               WHERE b.id=? AND b.tenant_id=? AND b.is_active=1 AND t.role='super_admin'""",
            (bot_id, tenant_id),
        )).fetchone()
    if row is None:
        raise RuntimeError("Linked account switches unavailable")
    return {"is_enabled": bool(row[0]), "gpt_enabled": bool(row[1]), "automation_paused": bool(row[2])}


async def main() -> None:
    phone = os.getenv("GAVATCORE_SYSTEM_PHONE", "")
    if not phone:
        raise RuntimeError("Asil Baron phone is not configured")
    async with aiosqlite.connect(ROOT / DB_PATH) as connection:
        cursor = await connection.execute(
            """SELECT b.session_string, b.telegram_user_id, b.id, b.tenant_id FROM tenant_bots b
               JOIN tenants t ON t.id = b.tenant_id
               WHERE b.phone = ? AND b.is_active = 1 AND t.role = 'super_admin'
                 AND b.session_string IS NOT NULL""",
            (phone,),
        )
        row = await cursor.fetchone()
    if not row:
        raise RuntimeError("Active Asil Baron panel session not found")

    client = TelegramClient(
        StringSession(row[0]),
        int(os.environ["TELEGRAM_API_ID"]),
        os.environ["TELEGRAM_API_HASH"],
    )
    campaign_task = None
    store = None
    try:
        await client.connect()
        me = await client.get_me()
        if not me or me.id != row[1] or me.phone != phone.lstrip("+"):
            raise RuntimeError("Asil Baron panel session identity mismatch")
        adaptive_enabled = os.getenv("ADAPTIVE_WORKER_ENABLED") == "1"
        async def persona_loader():
            base = await load_panel_persona(ROOT / DB_PATH, int(row[2]), int(row[3]))
            if not adaptive_enabled:
                return base
            from character_engine.adaptive_worker import worker_instructions
            return await asyncio.to_thread(worker_instructions,
                os.environ["ADAPTIVE_DB_PATH"], int(row[3]), int(row[2]), base)
        async def learning_command_loader(subject, command, delivered=False):
            if not adaptive_enabled:
                return None
            from character_engine.adaptive_worker import worker_learning_command
            return await asyncio.to_thread(worker_learning_command,
                os.environ["ADAPTIVE_DB_PATH"], int(row[3]), int(row[2]), subject, command,
                os.getenv("ADAPTIVE_ENROLLMENT_ENABLED") == "1", delivered)
        handler = AsilBaronDMHandler(client, "asilbaron", {
            "settings_loader": lambda: load_panel_switches(ROOT / DB_PATH, int(row[2]), int(row[3])),
            "persona_loader": persona_loader,
            "learning_command_loader": learning_command_loader,
            "persona_file": str(ROOT / "data/personas/asil_baron.json"),
            "auto_reply": True,
            "require_opt_in": True,
            "hybrid_mode": False,
            "ai_provider": "grok",
            "grok_only": True,
        })
        if not handler.grok.is_configured:
            log.warning("Grok is not configured; the group campaign remains available")
        panel_prompt = await load_panel_persona(ROOT / DB_PATH, int(row[2]), int(row[3]))
        log.info("Baron persona source=panel bot_id=%d characters=%d", row[2], len(panel_prompt))
        log.info("Baron DM switches source=panel %s", await load_panel_switches(ROOT / DB_PATH, int(row[2]), int(row[3])))
        handler.register_handlers()
        log.info("Asil Baron delayed inbound DM worker started")
        config = load_config()
        store = Store()
        effective = effective_broadcast(config)
        if effective["enabled"]:
            stagger_campaign_start(store, effective)
        campaign_task = asyncio.create_task(broadcast(client, config, store))
        log.info("Baron campaign worker started; selected_groups=%d", len(effective["groups"]))
        await client.run_until_disconnected()
    finally:
        if campaign_task:
            campaign_task.cancel()
            try:
                await campaign_task
            except asyncio.CancelledError:
                pass
        if store:
            store.db.close()
        await client.disconnect()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
