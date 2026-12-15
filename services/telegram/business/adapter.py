"""
Telegram Business Adapter
Translates Telethon raw business events into unified database models,
inbox deduplication, human takeover detection, and debounced reply jobs.
"""
import json
import logging
from typing import Any, Dict, Optional
from telethon import types
from core.tenant_models import TenantDatabase

logger = logging.getLogger(__name__)


class TelegramBusinessAdapter:
    """Adapts raw Telegram Business events from Telethon."""

    def __init__(self, db: TenantDatabase) -> None:
        self.db = db

    async def handle_connect(
        self,
        update: types.UpdateBotBusinessConnect,
        bot_telegram_id: int = 0
    ) -> Dict[str, Any]:
        """Handle UpdateBotBusinessConnect event."""
        conn = update.connection
        connection_id = conn.connection_id
        user_id = conn.user_id
        dc_id = getattr(conn, "dc_id", 0)
        is_active = not bool(getattr(conn, "disabled", False))
        
        # Rights conversion: standardize rights.reply to can_reply
        can_reply = False
        rights_dict: Dict[str, Any] = {}
        if hasattr(conn, "rights") and conn.rights:
            rights = conn.rights
            can_reply = bool(getattr(rights, "reply", False))
            rights_dict = {
                "reply": getattr(rights, "reply", False),
                "read_messages": getattr(rights, "read_messages", False),
                "delete_sent_messages": getattr(rights, "delete_sent_messages", False),
            }

        # Deduplication in inbox
        update_id = f"connect:{connection_id}:{int(is_active)}:{getattr(update, 'qts', 0)}"
        await self.db.record_business_update(
            update_id=update_id,
            connection_id=connection_id,
            update_type="connect",
            payload={
                "connection_id": connection_id,
                "user_id": user_id,
                "dc_id": dc_id,
                "is_active": is_active,
                "can_reply": can_reply,
                "rights": rights_dict
            }
        )

        # Reuse a uniquely matching existing account; never attach an arbitrary
        # owner to tenant 1 or to an ambiguous team workspace.
        account = await self.db.find_unique_account_by_owner(user_id)
        if account is None:
            tenant = await self.db.get_or_create_tenant(user_id)
            account = await self.db.get_or_create_account(
                tenant_id=int(tenant["id"]),
                owner_telegram_id=user_id,
                account_name=f"Business_{user_id}",
                dm_carrier="business"
            )
        account_id = account["id"]

        saved = await self.db.upsert_business_connection(
            account_id=account_id,
            bot_telegram_id=bot_telegram_id,
            connection_id=connection_id,
            user_telegram_id=user_id,
            dc_id=dc_id,
            can_reply=can_reply,
            is_active=is_active,
            raw_rights_json=json.dumps(rights_dict)
        )
        logger.info(
            "🏢 Business connection updated: %s (user: %s, active: %s, can_reply: %s)",
            connection_id, user_id, is_active, can_reply
        )
        return saved

    async def handle_message(
        self,
        update: types.UpdateBotNewBusinessMessage,
        bot_telegram_id: int = 0
    ) -> Optional[Dict[str, Any]]:
        """Handle UpdateBotNewBusinessMessage event."""
        connection_id = update.connection_id
        message = update.message
        chat_id = getattr(message.peer_id, "user_id", None) or getattr(message.peer_id, "channel_id", None) or 0
        message_id = message.id
        msg_text = getattr(message, "message", "") or ""

        update_id = f"msg:{connection_id}:{chat_id}:{message_id}"
        recorded = await self.db.record_business_update(
            update_id=update_id,
            connection_id=connection_id,
            update_type="message_new",
            payload={"text": msg_text, "out": getattr(message, "out", False)},
            chat_id=chat_id,
            message_id=message_id
        )
        if not recorded:
            logger.debug("Duplicate business message skipped: %s", update_id)
            return None

        conn = await self.db.get_business_connection(connection_id)
        if not conn:
            logger.warning("Business message received for unknown connection: %s", connection_id)
            return None

        account_id = conn["account_id"]
        account = await self.db.get_account(account_id)
        tenant_id = account["tenant_id"] if account else 1

        # Check sender
        is_out = bool(getattr(message, "out", False))
        from_id = getattr(message.from_id, "user_id", None) if message.from_id else None

        # If outgoing message and not sent by the bot -> Human owner took over!
        if is_out and (from_id != bot_telegram_id):
            logger.info("👤 Human takeover detected in connection %s, chat %s", connection_id, chat_id)
            await self.db.set_thread_pause_state(
                account_id=account_id,
                connection_id=connection_id,
                chat_id=chat_id,
                is_paused=False,
                human_takeover=True
            )
            return {"action": "human_takeover", "chat_id": chat_id}

        # If incoming message from customer
        if not is_out:
            thread = await self.db.get_or_create_dm_thread(
                tenant_id=tenant_id,
                account_id=account_id,
                connection_id=connection_id,
                chat_id=chat_id
            )
            if thread.get("is_paused") or thread.get("human_takeover"):
                logger.info("Skipping auto-reply for chat %s: thread is paused or taken over by human", chat_id)
                return {"action": "skipped_thread_paused", "chat_id": chat_id}

            # 30-second debounce
            job = await self.db.schedule_or_update_dm_job(
                tenant_id=tenant_id,
                account_id=account_id,
                connection_id=connection_id,
                chat_id=chat_id,
                incoming_text=msg_text,
                message_id=message_id,
                generation=conn["generation"],
                delay_seconds=30
            )
            logger.info("⏱️ Scheduled DM job for chat %s (job_id: %s)", chat_id, job.get("job_id"))
            return job

        return None

    async def handle_edit(self, update: types.UpdateBotEditBusinessMessage) -> None:
        """Handle edited message by recording update."""
        connection_id = update.connection_id
        message = update.message
        chat_id = getattr(message.peer_id, "user_id", 0)
        message_id = message.id
        update_id = f"edit:{connection_id}:{chat_id}:{message_id}:{getattr(update, 'qts', 0)}"
        await self.db.record_business_update(
            update_id=update_id,
            connection_id=connection_id,
            update_type="message_edit",
            payload={"text": getattr(message, "message", "")},
            chat_id=chat_id,
            message_id=message_id
        )

    async def handle_delete(self, update: types.UpdateBotDeleteBusinessMessage) -> None:
        """Handle deleted messages."""
        connection_id = update.connection_id
        chat_id = getattr(update.peer, "user_id", 0)
        update_id = f"del:{connection_id}:{chat_id}:{getattr(update, 'qts', 0)}"
        await self.db.record_business_update(
            update_id=update_id,
            connection_id=connection_id,
            update_type="message_delete",
            payload={"deleted_ids": list(update.messages)},
            chat_id=chat_id
        )
