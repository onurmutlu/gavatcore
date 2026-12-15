#!/usr/bin/env python3
"""
🏢 GAVATCore Business DM Worker
Processes debounced 30-second inbound customer messages for Telegram Business connections.
Dispatches canned services menu on first contact and Grok AI for ongoing conversations.
"""
import asyncio
import json
import logging
import os
import signal
from typing import Optional
from dotenv import load_dotenv
from telethon import TelegramClient

load_dotenv()

from core.tenant_models import TenantDatabase
from services.telegram.business.transport import BusinessTransport, BusinessTransportError
from services.telegram.business.router import BusinessRouter
from services.dm.reply_service import DMReplyService

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("business_dm_worker")


class BusinessDMWorker:
    def __init__(self, db_path: str = "gavatcore_v2.db", client: Optional[TelegramClient] = None,
                 bot_telegram_id: Optional[int] = None) -> None:
        self.db = TenantDatabase(db_path)
        self.transport = BusinessTransport(client)
        self.router = BusinessRouter(self.db)
        self.reply_service = DMReplyService(self.db)
        self.bot_telegram_id = bot_telegram_id
        self.running = False

    async def process_one_batch(self) -> int:
        """Poll and process due DM jobs."""
        jobs = await self.db.get_due_dm_jobs(self.bot_telegram_id)
        if not jobs:
            return 0

        for job in jobs:
            job_id = job["id"]
            connection_id = job["connection_id"]
            chat_id = job["chat_id"]
            account_id = job["account_id"]
            tenant_id = job["tenant_id"]

            # 1. Thread check
            if job.get("is_paused") or job.get("human_takeover"):
                logger.info("Chat %s paused or human takeover active; cancelling job %s", chat_id, job_id)
                await self.db.cancel_dm_job(job_id, "paused_or_human_takeover")
                continue

            # 2. Router check
            route = await self.router.route_connection(connection_id)
            if not route.can_proceed:
                logger.warning("Routing failed for job %s: %s", job_id, route.reason)
                await self.db.cancel_dm_job(job_id, route.reason)
                continue

            # 3. Extract text
            accumulated = []
            try:
                raw_texts = json.loads(job.get("accumulated_texts_json") or "[]")
                accumulated = [item["text"] for item in raw_texts if item.get("text")]
            except Exception:
                accumulated = []

            if not accumulated:
                await self.db.cancel_dm_job(job_id, "no_accumulated_text")
                continue

            is_first_reply = not bool(job.get("first_reply_sent"))
            initial_settings = await self.db.get_account_dm_settings(account_id)
            reply_text = await self.reply_service.generate_reply(
                tenant_id=tenant_id,
                account_id=account_id,
                chat_id=chat_id,
                incoming_texts=accumulated,
                is_first_reply=is_first_reply
            )

            if not reply_text:
                logger.info("No reply text generated for job %s; marking completed", job_id)
                await self.db.complete_dm_job(job_id, thread_first_reply_sent=False)
                continue

            # A panel switch may change while an AI call is in flight.
            current_settings = await self.db.get_account_dm_settings(account_id)
            latest = accumulated[-1].strip().lower()
            control_command = latest in {"/adult_on", "/adult_off", "yetişkin sohbetini aç", "yetişkin sohbeti kapat"}
            was_first_menu = bool(is_first_reply and initial_settings["first_reply_enabled"] and not control_command)
            if (not current_settings["is_enabled"] or
                    (not was_first_menu and not control_command and not current_settings["gpt_enabled"])):
                await self.db.cancel_dm_job(job_id, "automation_disabled_before_send")
                continue
            latest_job = await self.db.get_dm_job(job_id)
            thread = await self.db.get_secretary_dm_thread(account_id, connection_id, chat_id)
            if not latest_job or latest_job["status"] != "waiting":
                continue
            if latest_job["last_incoming_message_id"] != job["last_incoming_message_id"]:
                # A newer incoming message extended the debounce job. Let the
                # next batch answer the combined text instead of losing it.
                continue
            if not thread or thread["is_paused"] or thread["human_takeover"]:
                await self.db.cancel_dm_job(job_id, "stale_or_paused_before_send")
                continue

            # 4. Send message
            try:
                await self.transport.send_message(
                    connection_id=connection_id,
                    chat_id=chat_id,
                    text=reply_text,
                    reply_to_msg_id=job.get("last_incoming_message_id")
                )
                await self.db.complete_dm_job(job_id, thread_first_reply_sent=was_first_menu)
                logger.info("✅ Dispatched business reply to chat %s (job %s)", chat_id, job_id)
            except BusinessTransportError as exc:
                logger.error("Failed to send business reply for job %s: %s", job_id, exc)
                await self.db.cancel_dm_job(job_id, str(exc))
            except Exception as exc:
                logger.exception("Unexpected error processing job %s: %s", job_id, exc)
                await self.db.cancel_dm_job(job_id, str(exc))

        return len(jobs)

    async def run(self) -> None:
        self.running = True
        logger.info("🚀 Business DM Worker started.")
        while self.running:
            try:
                processed = await self.process_one_batch()
                if processed == 0:
                    await asyncio.sleep(2)
                else:
                    await asyncio.sleep(0.5)
            except Exception as e:
                logger.error("Worker loop error: %s", e)
                await asyncio.sleep(5)

    def stop(self) -> None:
        self.running = False


async def main() -> None:
    api_id = int(os.getenv("TELEGRAM_API_ID", "0"))
    api_hash = os.getenv("TELEGRAM_API_HASH", "")
    bot_token = os.getenv("ADMIN_BOT_TOKEN") or os.getenv("BOT_TOKEN", "")

    client: Optional[TelegramClient] = None
    if api_id and api_hash and bot_token:
        client = TelegramClient("gavatcore_business_worker", api_id, api_hash)
        await client.start(bot_token=bot_token)
    if client is None:
        raise RuntimeError("Business DM worker için Telegram bot kimliği gerekli")

    bot_id = int((await client.get_me()).id) if client else None
    worker = BusinessDMWorker(client=client, bot_telegram_id=bot_id)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, worker.stop)
        except NotImplementedError:
            pass

    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
