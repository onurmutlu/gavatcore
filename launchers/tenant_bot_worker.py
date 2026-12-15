"""One isolated, inbound-DM-only Telethon worker for an explicitly enabled tenant bot."""

from __future__ import annotations

import argparse
import asyncio
from collections import defaultdict, deque
from datetime import datetime, timezone
import logging
import os
import uuid
from pathlib import Path
from typing import Any

import aiosqlite
from dotenv import load_dotenv
from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from telethon.sessions import StringSession

from core.tenant_models import DB_PATH, TenantDatabase
from core.trial_access import TrialAccess
from services.ai.grok_client import GrokClient


ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
log = logging.getLogger(__name__)
DM_DELAY_SECONDS = 30
FIRST_REPLY_DELAY_SECONDS = 2
BROADCAST_BETWEEN_GROUPS_SECONDS = 3


def render_first_reply(settings: dict[str, Any]) -> str:
    """Build one compact first-contact message from tenant-owned settings."""
    parts: list[str] = []
    intro = str(settings.get("first_reply_text") or "").strip()
    if intro:
        parts.append(intro)
    services = settings.get("services") or []
    if isinstance(services, list) and services:
        lines = ["Hizmetler:"]
        for item in services[:20]:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            description = str(item.get("description") or "").strip()
            price = str(item.get("price") or "").strip()
            if not name:
                continue
            line = f"• {name}"
            if price:
                line += f" — {price}"
            if description:
                line += f"\n  {description}"
            lines.append(line)
        if len(lines) > 1:
            parts.append("\n".join(lines))
    invite_url = str(settings.get("invite_url") or "").strip()
    if invite_url:
        invite_text = str(settings.get("invite_text") or "Grubumuza katıl").strip()
        parts.append(f"{invite_text}: {invite_url}")
    return "\n\n".join(parts).strip()[:4000]


def match_keyword_reply(settings: dict[str, Any], incoming_text: str) -> str | None:
    """Respond only to an explicit inbound topic configured by this tenant."""
    message = incoming_text.casefold()
    rules = settings.get("rules") or []
    if not isinstance(rules, list):
        return None
    for rule in rules[:10]:
        if not isinstance(rule, dict):
            continue
        reply = str(rule.get("reply") or "").strip()
        raw_keywords = str(rule.get("keywords") or "")
        keywords = [part.strip().casefold() for part in raw_keywords.split(",")]
        if reply and any(len(keyword) >= 4 and keyword in message for keyword in keywords):
            return reply[:1000]
    return None


async def load_enabled_bot(bot_id: int) -> dict[str, Any] | None:
    async with aiosqlite.connect(ROOT / DB_PATH) as connection:
        connection.row_factory = aiosqlite.Row
        row = await (await connection.execute(
            """SELECT b.* FROM tenant_bots b JOIN tenants t ON t.id = b.tenant_id
               WHERE b.id = ? AND b.automation_enabled = 1 AND b.automation_paused = 0 AND b.is_active = 1
                 AND b.session_string IS NOT NULL AND b.telegram_user_id IS NOT NULL
                 AND datetime(b.bot_sub_expires_at) > CURRENT_TIMESTAMP
                 AND NOT EXISTS (
                   SELECT 1 FROM tenant_bots dedicated JOIN tenants owner ON owner.id = dedicated.tenant_id
                   WHERE owner.role = 'super_admin' AND dedicated.phone = ?
                     AND dedicated.telegram_user_id = b.telegram_user_id
                 )""",
            (bot_id, os.getenv("GAVATCORE_SYSTEM_PHONE", "")),
        )).fetchone()
        return dict(row) if row else None


class InboundDMWorker:
    def __init__(self, client: TelegramClient, bot_id: int, database: TenantDatabase):
        self.client = client
        self.bot_id = bot_id
        self.database = database
        self.grok = GrokClient(max_retries=0)
        self.pending: dict[int, asyncio.Task[None]] = {}
        self.replies: dict[int, deque[float]] = defaultdict(deque)
        self.sending: set[int] = set()

    def register(self) -> None:
        self.client.add_event_handler(self.on_incoming, events.NewMessage(incoming=True))
        self.client.add_event_handler(self.on_outgoing, events.NewMessage(outgoing=True))

    async def on_outgoing(self, event: Any) -> None:
        if event.is_private and event.chat_id in self.pending and event.chat_id not in self.sending:
            self.pending.pop(event.chat_id).cancel()

    async def on_incoming(self, event: Any) -> None:
        if not event.is_private or not event.raw_text or len(event.raw_text) > 4000:
            return
        if not await load_enabled_bot(self.bot_id):
            return
        sender = await event.get_sender()
        if getattr(sender, "bot", False) or getattr(sender, "is_self", False):
            return
        chat_id = int(event.chat_id)
        command = event.raw_text.strip().casefold()
        if command in ("/ai_off", "/stop", "stop"):
            previous = self.pending.pop(chat_id, None)
            if previous:
                previous.cancel()
            await self.database.set_dm_preference(self.bot_id, chat_id, False)
            await event.respond("Otomatik yanıtlar kapatıldı. Yeniden açmak için /ai_on yazabilirsiniz.")
            return
        if command == "/ai_on":
            await self.database.set_dm_preference(self.bot_id, chat_id, True)
            await event.respond("Otomatik yanıtlar yeniden açıldı. /ai_off ile kapatabilirsiniz.")
            return
        if not await self.database.get_dm_preference(self.bot_id, chat_id):
            return
        settings = await self.database.get_bot_dm_settings(self.bot_id)
        first_reply = bool(
            settings.get("is_enabled")
            and settings.get("first_reply_enabled")
            and not await self.database.has_sent_first_reply(self.bot_id, chat_id)
        )
        previous = self.pending.pop(chat_id, None)
        if previous:
            previous.cancel()
        self.pending[chat_id] = asyncio.create_task(
            self.respond_after_delay(chat_id, event, first_reply=first_reply)
        )

    async def respond_after_delay(self, chat_id: int, event: Any, first_reply: bool = False) -> None:
        try:
            await asyncio.sleep(FIRST_REPLY_DELAY_SECONDS if first_reply else DM_DELAY_SECONDS)
            if not await load_enabled_bot(self.bot_id):
                return
            if not await self.database.get_dm_preference(self.bot_id, chat_id):
                return
            settings = await self.database.get_bot_dm_settings(self.bot_id)
            if not settings.get("is_enabled"):
                return
            if first_reply and not settings.get("first_reply_enabled"):
                return
            now = datetime.now(timezone.utc).timestamp()
            times = self.replies[chat_id]
            while times and now - times[0] > 3600:
                times.popleft()
            if len(times) >= 6 or (times and now - times[-1] < 60):
                return
            if first_reply:
                if await self.database.has_sent_first_reply(self.bot_id, chat_id):
                    return
                text = render_first_reply(settings)
            else:
                text = str(settings.get("welcome_message") or "Merhaba!").strip()
            keyword_reply = None if first_reply else match_keyword_reply(settings, event.raw_text)
            if keyword_reply:
                text = keyword_reply
            bot = await load_enabled_bot(self.bot_id)
            ai_licensed = bool(
                bot and bot.get("gpt_addon_expires_at")
                and bot["gpt_addon_expires_at"] > datetime.utcnow().isoformat()
            )
            trial_access = TrialAccess(self.database.db_path)
            trial = await trial_access.status(self.bot_id, int(bot.get('tenant_id', 0))) if bot and not ai_licensed else {}
            if not first_reply and not keyword_reply and settings.get("gpt_enabled") and (ai_licensed or trial.get('active')) and self.grok.is_configured:
                prompt = str(settings.get("custom_prompt") or "Gelen özel mesaja kısa, açık ve nazik yanıt ver.")
                if not ai_licensed:
                    if not await trial_access.reserve_ai(self.bot_id, uuid.uuid4().hex, prompt, event.raw_text):
                        return
                generated = await self.grok.generate_reply(system_prompt=prompt, user_text=event.raw_text, max_tokens=220)
                if generated:
                    text = generated.strip()[:1000]
            if text:
                latest = await self.database.get_bot_dm_settings(self.bot_id)
                if not latest.get('is_enabled') or not await self.database.get_dm_preference(self.bot_id, chat_id):
                    return
                if not first_reply and settings.get('gpt_enabled') and not latest.get('gpt_enabled'):
                    return
                if not await load_enabled_bot(self.bot_id):
                    return
                if trial.get('active') and not ai_licensed:
                    refreshed = await trial_access.status(self.bot_id, int(bot['tenant_id']))
                    if not refreshed['active']:
                        return
                self.sending.add(chat_id)
                try:
                    await event.respond(text[:4000] if first_reply else text[:1000])
                    times.append(now)
                    if first_reply:
                        await self.database.mark_first_reply_sent(self.bot_id, chat_id)
                finally:
                    self.sending.discard(chat_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Inbound DM reply failed for bot %s", self.bot_id)
        finally:
            if self.pending.get(chat_id) is asyncio.current_task():
                self.pending.pop(chat_id, None)


async def process_broadcast_jobs(
    client: TelegramClient,
    bot_id: int,
    database: TenantDatabase,
) -> None:
    """Deliver queued one-time broadcasts to explicitly selected groups."""
    while client.is_connected():
        if not await load_enabled_bot(bot_id):
            await asyncio.sleep(5)
            continue
        job = await database.claim_next_broadcast_job(bot_id)
        if not job:
            await asyncio.sleep(5)
            continue
        job_id = int(job["id"])
        text = str(job.get("template_text") or "").strip()
        deliveries = await database.get_pending_broadcast_deliveries(job_id)
        for delivery in deliveries:
            if not await load_enabled_bot(bot_id):
                await database.requeue_broadcast_job(job_id, bot_id)
                break
            if not delivery.get("is_active") or not delivery.get("can_send_messages"):
                await database.record_broadcast_delivery(
                    job_id, int(delivery["id"]), "skipped", error="Grup seçimi veya yazma yetkisi kapalı"
                )
                continue
            if not await TrialAccess(database.db_path).group_allowed(bot_id, int(delivery['group_id'])):
                await database.record_broadcast_delivery(job_id, int(delivery['id']), 'skipped', error='Deneme grup sınırı')
                continue
            try:
                message = await client.send_message(int(delivery["telegram_group_id"]), text)
                await database.record_broadcast_delivery(
                    job_id, int(delivery["id"]), "sent", telegram_message_id=int(message.id)
                )
            except FloodWaitError as exc:
                await database.record_broadcast_delivery(
                    job_id, int(delivery["id"]), "failed", error=f"Telegram bekleme sınırı: {int(exc.seconds)} saniye"
                )
            except Exception as exc:
                log.warning("Broadcast delivery failed for bot %s group %s: %s", bot_id, delivery["telegram_group_id"], exc)
                await database.record_broadcast_delivery(
                    job_id, int(delivery["id"]), "failed", error=str(exc)
                )
            await asyncio.sleep(BROADCAST_BETWEEN_GROUPS_SECONDS)


async def main(bot_id: int) -> None:
    bot = await load_enabled_bot(bot_id)
    if not bot:
        raise RuntimeError("Bot is not eligible for an independent worker")
    api_id = int(os.getenv("TELEGRAM_API_ID", "0"))
    api_hash = os.getenv("TELEGRAM_API_HASH", "")
    if not api_id or not api_hash:
        raise RuntimeError("Telegram API credentials are missing")
    client = TelegramClient(StringSession(bot["session_string"]), api_id, api_hash)
    await client.connect()
    try:
        me = await client.get_me()
        if not me or int(me.id) != int(bot["telegram_user_id"]) or (
            getattr(me, "phone", None) and me.phone != str(bot["phone"]).lstrip("+")
        ):
            raise RuntimeError("Telegram session identity does not match bot record")
        handler = InboundDMWorker(client, bot_id, TenantDatabase(str(ROOT / DB_PATH)))
        handler.register()
        log.info("Independent inbound DM worker started for bot %s", bot_id)
        initial_parent_pid = os.getppid()

        async def watch_eligibility() -> None:
            while client.is_connected():
                await asyncio.sleep(10)
                current = await load_enabled_bot(bot_id)
                if os.getppid() != initial_parent_pid or not current or current["session_string"] != bot["session_string"]:
                    await client.disconnect()
                    return

        watcher = asyncio.create_task(watch_eligibility())
        broadcaster = asyncio.create_task(process_broadcast_jobs(client, bot_id, handler.database))
        try:
            await client.run_until_disconnected()
        finally:
            watcher.cancel()
            broadcaster.cancel()
            try:
                await watcher
            except asyncio.CancelledError:
                pass
            try:
                await broadcaster
            except asyncio.CancelledError:
                pass
    finally:
        await client.disconnect()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bot-id", type=int, required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main(args.bot_id))
