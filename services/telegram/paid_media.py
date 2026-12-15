"""
Telegram Paid Media Service
Publishes paid media (photos/videos locked behind Telegram Stars) to seller-owned broadcast channels.
Handles UpdateBotPurchasedPaidMedia updates.
"""
import logging
from typing import Any, Dict, List, Optional
from telethon import TelegramClient, types, functions
from core.tenant_models import TenantDatabase

logger = logging.getLogger(__name__)


class PaidMediaError(Exception):
    """Raised when paid media publication or verification fails."""
    pass


class TelegramPaidMediaService:
    """Manages publishing locked media to Telegram channels and verifying purchases."""

    def __init__(self, db: TenantDatabase, client: Optional[TelegramClient] = None) -> None:
        self.db = db
        self.client = client

    async def publish_paid_media_to_channel(
        self,
        offer_id: int,
        channel_id: int,
        stars_price: int,
        extended_media_items: List[Any],
        request_id: str,
        caption: str = ""
    ) -> Dict[str, Any]:
        """Send locked photo/video to seller's channel with Telegram Stars unlock requirement."""
        raise PaidMediaError("Kanal tahsilatı kapalı; satıcıya ait sekreter botunu kullanın")
        if stars_price <= 0:
            raise PaidMediaError("Stars price must be strictly greater than 0")

        if not self.client:
            # When client is offline or simulated in unit tests
            pub_id = await self.db.record_paid_media_publication(
                offer_id=offer_id,
                channel_id=channel_id,
                telegram_message_id=999999,
                request_id=request_id
            )
            return {"publication_id": pub_id, "telegram_message_id": 999999, "status": "published"}

        try:
            peer = await self.client.get_input_entity(channel_id)
            input_paid_media = types.InputMediaPaidMedia(
                stars_amount=stars_price,
                extended_media=extended_media_items,
                payload=f"offer:{offer_id}:{request_id}"
            )
            res = await self.client(
                functions.messages.SendMediaRequest(
                    peer=peer,
                    media=input_paid_media,
                    message=caption
                )
            )
            msg_id = getattr(res, "id", 0)
            pub_id = await self.db.record_paid_media_publication(
                offer_id=offer_id,
                channel_id=channel_id,
                telegram_message_id=msg_id,
                request_id=request_id
            )
            logger.info("⭐ Published paid media offer %s to channel %s (msg: %s)", offer_id, channel_id, msg_id)
            return {"publication_id": pub_id, "telegram_message_id": msg_id, "status": "published"}
        except Exception as exc:
            logger.error("Failed to publish paid media to channel %s: %s", channel_id, exc)
            raise PaidMediaError(f"Telegram paid media publication error: {exc}") from exc

    async def verify_channel_permissions(
        self,
        channel_id: int,
        bot_token: str
    ) -> Dict[str, Any]:
        """Verify if the bot is an administrator with posting rights in the target channel."""
        import httpx
        async with httpx.AsyncClient(timeout=15.0) as client:
            try:
                me_res = await client.get(f"https://api.telegram.org/bot{bot_token}/getMe")
                me_data = me_res.json()
                if not me_data.get("ok"):
                    return {"can_post": False, "reason": "Bot token geçersiz veya Telegram'a bağlanılamadı."}
                bot_id = me_data["result"]["id"]

                member_res = await client.post(
                    f"https://api.telegram.org/bot{bot_token}/getChatMember",
                    json={"chat_id": channel_id, "user_id": bot_id}
                )
                member_data = member_res.json()
                if not member_data.get("ok"):
                    desc = member_data.get("description", "Kanal bulunamadı veya bot kanala eklenmemiş.")
                    return {"can_post": False, "reason": f"Kanal erişim hatası: {desc}"}

                status = member_data["result"].get("status")
                if status not in ("administrator", "creator"):
                    return {"can_post": False, "reason": "Bot hedef kanalda yönetici (admin) değil."}

                if status == "administrator" and not member_data["result"].get("can_post_messages", True):
                    return {"can_post": False, "reason": "Botun kanalda mesaj gönderme (can_post_messages) yetkisi yok."}

                return {"can_post": True, "status": status}
            except Exception as e:
                return {"can_post": False, "reason": f"Kanal yetki denetimi sırasında ağ hatası: {e}"}

    async def publish_offer_via_bot_api(
        self,
        offer_id: int,
        channel_id: int,
        stars_price: int,
        storage_paths: List[str],
        bot_token: str,
        title: str = "",
        description: str = "",
        request_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Publish paid media directly using Telegram Bot API sendPaidMedia."""
        raise PaidMediaError("Kanal tahsilatı kapalı; satıcıya ait sekreter botunu kullanın")
        import json, uuid, httpx
        from pathlib import Path

        if stars_price <= 0:
            raise PaidMediaError("Stars price must be strictly greater than 0")

        # Verify bot permissions in the target channel first
        perm = await self.verify_channel_permissions(channel_id, bot_token)
        if not perm.get("can_post"):
            raise PaidMediaError(f"Yayın engellendi: {perm.get('reason')}")

        req_id = request_id or str(uuid.uuid4())[:8]
        caption = title.strip()
        if description and description.strip() and description.strip() != title.strip():
            caption = f"{title.strip()}\n\n{description.strip()}"
        if not caption:
            caption = f"Özel İçerik — {stars_price} ⭐"

        repo_root = Path(__file__).resolve().parent.parent.parent
        media_meta = []
        files = {}
        opened_files = []

        try:
            for idx, p in enumerate(storage_paths):
                clean_path = p.strip()
                if not clean_path:
                    continue
                file_path = Path(clean_path)
                if not file_path.is_absolute():
                    file_path = repo_root / file_path

                if not file_path.exists():
                    raise PaidMediaError(f"Medya dosyası sunucuda bulunamadı: {clean_path}")

                ext = file_path.suffix.lower()
                is_video = ext in (".mp4", ".mov", ".m4v")
                media_type = "video" if is_video else "photo"
                attach_name = f"media_{idx}"

                f_obj = open(file_path, "rb")
                opened_files.append(f_obj)
                mime = "video/mp4" if is_video else ("image/png" if ext == ".png" else "image/jpeg")
                files[attach_name] = (file_path.name, f_obj, mime)

                media_meta.append({
                    "type": media_type,
                    "media": f"attach://{attach_name}"
                })

            if not media_meta:
                raise PaidMediaError("En az bir geçerli medya dosyası sağlanmalıdır.")

            data = {
                "chat_id": channel_id,
                "star_count": stars_price,
                "media": json.dumps(media_meta),
                "caption": caption[:1024],
                "payload": f"offer:{offer_id}:{req_id}"
            }

            async with httpx.AsyncClient(timeout=60.0) as http_client:
                res = await http_client.post(
                    f"https://api.telegram.org/bot{bot_token}/sendPaidMedia",
                    data=data,
                    files=files
                )
                res_data = res.json()

            if not res_data.get("ok"):
                desc = res_data.get("description", "Bilinmeyen hata")
                logger.error("Telegram sendPaidMedia error: %s", desc)
                raise PaidMediaError(f"Telegram yayını başarısız oldu: {desc}")

            result = res_data.get("result", {})
            msg_id = result.get("message_id", 0)

            pub_id = await self.db.record_paid_media_publication(
                offer_id=offer_id,
                channel_id=channel_id,
                telegram_message_id=msg_id,
                request_id=req_id
            )
            logger.info("⭐ Successfully published paid media offer %s to chat %s (message_id=%s)", offer_id, channel_id, msg_id)
            return {
                "success": True,
                "publication_id": pub_id,
                "telegram_message_id": msg_id,
                "status": "published"
            }
        finally:
            for f in opened_files:
                try:
                    f.close()
                except Exception:
                    pass

    async def handle_purchased_paid_media_update(
        self,
        update: types.UpdateBotPurchasedPaidMedia,
        seller_name: str
    ) -> bool:
        """Handle raw UpdateBotPurchasedPaidMedia update and record sale."""
        # A purchase notification has no verified amount or transaction id.
        # getStarTransactions on the seller's own bot is the sole ledger source.
        return False
        buyer_id = update.user_id
        payload = getattr(update, "payload", "")
        # Payload format: offer:<offer_id>:<request_id>
        parts = payload.split(":")
        offer_id = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0
        tx_id = f"tx_paid_{buyer_id}_{offer_id}_{getattr(update, 'qts', 0)}"

        recorded = await self.db.record_creator_sale(
            offer_id=offer_id,
            seller_name=seller_name,
            stars_amount=0,  # Revenue accumulates directly in channel balance per Telegram rules
            telegram_transaction_id=tx_id,
            buyer_telegram_id=buyer_id,
            raw_event={"user_id": buyer_id, "payload": payload, "qts": getattr(update, "qts", 0)}
        )
        if recorded:
            logger.info("🎉 Recorded paid media purchase for seller %s by user %s (offer %s)", seller_name, buyer_id, offer_id)
        return recorded


# Backward-compatible alias
PaidMediaManager = TelegramPaidMediaService
