"""One process per seller account: Business updates, DM replies and Stars sync.

Start with GAVATCORE_SELLER_ACCOUNT_ID=<id> and the matching
GAVATCORE_SELLER_BOT_<id>_TOKEN secret in the process environment.
"""

import asyncio
import json
import logging
import os

from dotenv import load_dotenv
from telethon import TelegramClient, events
from telethon.tl.types import (
    UpdateBotBusinessConnect, UpdateBotNewBusinessMessage,
    UpdateBotEditBusinessMessage, UpdateBotDeleteBusinessMessage,
    UpdateBotPurchasedPaidMedia,
)

from core.tenant_models import TenantDatabase
from launchers.business_dm_worker import BusinessDMWorker
from services.telegram.business.adapter import TelegramBusinessAdapter
from services.telegram.seller_secretary import SellerSecretaryService
from services.telegram.creator_store import CreatorStoreService

load_dotenv()
logger = logging.getLogger(__name__)


async def main() -> None:
    account_id = int(os.environ["GAVATCORE_SELLER_ACCOUNT_ID"])
    token = os.environ[SellerSecretaryService.token_env_name(account_id)]
    if token in {value for value in (os.getenv("ADMIN_BOT_TOKEN"), os.getenv("BOT_TOKEN")) if value}:
        raise RuntimeError("GawatBaba ortak bot tokenı satıcı sekreteri olamaz")
    db = TenantDatabase()
    await db.initialize()
    account = await db.get_account(account_id)
    if not account:
        raise RuntimeError(f"Satıcı hesabı {account_id} bulunamadı")
    api_id = int(os.environ["TELEGRAM_API_ID"])
    api_hash = os.environ["TELEGRAM_API_HASH"]
    client = TelegramClient(f"seller_secretary_{account_id}", api_id, api_hash)
    await client.start(bot_token=token)
    bot_id = int((await client.get_me()).id)
    adapter = TelegramBusinessAdapter(db)
    seller = SellerSecretaryService(db)
    shop = CreatorStoreService(db, seller)
    dm_worker = BusinessDMWorker(client=client, bot_telegram_id=bot_id)

    async def on_connect(update: UpdateBotBusinessConnect) -> None:
        connection = update.connection
        if int(connection.user_id) != int(account["owner_telegram_id"]):
            logger.error("Ignoring foreign Business connection on seller bot %s", bot_id)
            return
        rights = getattr(connection, "rights", None)
        await db.upsert_business_connection(
            account_id=account_id, bot_telegram_id=bot_id,
            connection_id=connection.connection_id,
            user_telegram_id=connection.user_id,
            dc_id=getattr(connection, "dc_id", 0),
            can_reply=bool(getattr(rights, "reply", False)),
            is_active=not bool(getattr(connection, "disabled", False)),
            raw_rights_json=json.dumps({"reply": bool(getattr(rights, "reply", False))}),
        )

    async def on_message(update: UpdateBotNewBusinessMessage) -> None:
        connection = await db.get_business_connection(update.connection_id)
        if connection and int(connection["account_id"]) == account_id and int(connection["bot_telegram_id"]) == bot_id:
            await adapter.handle_message(update, bot_telegram_id=bot_id)

    async def on_edit(update: UpdateBotEditBusinessMessage) -> None:
        connection = await db.get_business_connection(update.connection_id)
        if connection and int(connection["account_id"]) == account_id:
            await adapter.handle_edit(update)

    async def on_delete(update: UpdateBotDeleteBusinessMessage) -> None:
        connection = await db.get_business_connection(update.connection_id)
        if connection and int(connection["account_id"]) == account_id:
            await adapter.handle_delete(update)

    async def on_purchase(_update: UpdateBotPurchasedPaidMedia) -> None:
        # Notification has neither amount nor transaction id; reconcile with Telegram.
        try:
            await seller.sync_transactions(account_id)
        except Exception:
            logger.exception("Satıcı %s Stars eşitlemesi başarısız", account_id)

    client.add_event_handler(on_connect, events.Raw(UpdateBotBusinessConnect))
    client.add_event_handler(on_message, events.Raw(UpdateBotNewBusinessMessage))
    client.add_event_handler(on_edit, events.Raw(UpdateBotEditBusinessMessage))
    client.add_event_handler(on_delete, events.Raw(UpdateBotDeleteBusinessMessage))
    client.add_event_handler(on_purchase, events.Raw(UpdateBotPurchasedPaidMedia))

    async def periodic_sync() -> None:
        while True:
            try:
                await seller.sync_transactions(account_id)
            except Exception as exc:
                logger.warning("Satıcı %s Stars eşitlemesi bekliyor: %s", account_id, exc)
            try:
                outcome = await shop.run_maintenance_once(account_id=account_id)
                if (outcome["revoked"] or outcome["delivery_retries"] or outcome["expired_orders"]
                        or outcome["renewal_reminders"]):
                    logger.info("Satıcı %s mağaza bakımı: %s", account_id, outcome)
            except Exception as exc:
                logger.error("Satıcı %s mağaza bakımı başarısız: %s", account_id, exc)
            await asyncio.sleep(60)

    async def payment_updates() -> None:
        offset = 0
        while True:
            try:
                offset = await shop.poll_bot_updates(account_id, offset)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.error("Satıcı %s ödeme güncellemeleri bekliyor: %s", account_id, exc)
                await asyncio.sleep(3)

    logger.info("Satıcı sekreteri başladı: hesap=%s bot=%s", account_id, bot_id)
    dm_task = asyncio.create_task(dm_worker.run())
    sync_task = asyncio.create_task(periodic_sync())
    payment_task = asyncio.create_task(payment_updates())
    try:
        await client.run_until_disconnected()
    finally:
        dm_worker.stop()
        dm_task.cancel()
        sync_task.cancel()
        payment_task.cancel()
        await asyncio.gather(dm_task, sync_task, payment_task, return_exceptions=True)
        await client.disconnect()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
