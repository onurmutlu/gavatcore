"""Seller-owned secretary bot delivery and Telegram Stars reconciliation.

Each account's token is injected via GAVATCORE_SELLER_BOT_<account_id>_TOKEN.
Tokens are never stored in the tenant database or returned to the MiniApp.
"""

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import httpx
import aiosqlite

from core.tenant_models import TenantDatabase

# Bot API URLs contain the token; never emit httpx request lines to logs.
logging.getLogger("httpx").setLevel(logging.WARNING)


class SellerSecretaryError(ValueError):
    pass


class SellerSecretaryService:
    def __init__(self, db: TenantDatabase) -> None:
        self.db = db

    @staticmethod
    def token_env_name(account_id: int) -> str:
        return f"GAVATCORE_SELLER_BOT_{account_id}_TOKEN"

    async def _api(self, token: str, method: str, *, data: Any = None, files: Any = None) -> Any:
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.post(
                    f"https://api.telegram.org/bot{token}/{method}", data=data, files=files
                )
                response.raise_for_status()
                result = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            # httpx exception strings can contain the URL (and bot token).
            raise SellerSecretaryError(f"Telegram {method} bağlantısı başarısız") from None
        if not result.get("ok"):
            # API error text is untrusted; keep diagnostics free of reflected credentials/URLs.
            raise SellerSecretaryError(f"Telegram {method} isteği reddedildi")
        return result["result"]

    async def identity(self, account_id: int) -> Dict[str, Any]:
        account = await self.db.get_account(account_id)
        if not account:
            raise SellerSecretaryError("Satıcı hesabı bulunamadı")
        env_name = self.token_env_name(account_id)
        token = os.getenv(env_name, "")
        if not token:
            raise SellerSecretaryError(f"Bu satıcı için {env_name} yapılandırılmamış")
        if token in {value for value in (os.getenv("ADMIN_BOT_TOKEN"), os.getenv("BOT_TOKEN")) if value}:
            raise SellerSecretaryError("Ortak GawatBaba botu satıcı tahsilatında kullanılamaz")
        me = await self._api(token, "getMe")
        connection = await self.db.get_business_connection_by_account(account_id)
        if not connection or not connection["is_active"] or not connection["can_reply"]:
            raise SellerSecretaryError("Satıcı sekreter botunun aktif Business bağlantısı ve yanıt yetkisi gerekli")
        if int(connection["bot_telegram_id"]) != int(me["id"]):
            raise SellerSecretaryError("Business bağlantısı bu satıcının sekreter botuna ait değil")
        if await self.db.seller_bot_account_count(int(me["id"])) != 1:
            raise SellerSecretaryError("Bu sekreter botu başka bir satıcı hesabına da bağlı; ayrı bot gerekli")
        return {"token": token, "bot_id": int(me["id"]), "username": me.get("username"),
                "connection_id": connection["connection_id"], "account": account}

    async def status(self, account_id: int) -> Dict[str, Any]:
        try:
            identity = await self.identity(account_id)
            sync = await self.db.get_seller_bot_sync(account_id)
            return {"account_id": account_id, "ready": True, "bot_id": identity["bot_id"],
                    "username": identity["username"], "last_synced_at": sync["last_synced_at"] if sync else None}
        except SellerSecretaryError as exc:
            return {"account_id": account_id, "ready": False, "reason": str(exc)}

    async def publish(self, offer: Dict[str, Any], chat_id: int, request_id: str = "") -> Dict[str, Any]:
        if offer.get("delivery_mode") != "secretary_dm":
            raise SellerSecretaryError("Eski kanal teklifi sekreter DM olarak yayınlanamaz; yeni teklif oluşturun")
        if not 1 <= int(offer["stars_price"]) <= 25000:
            raise SellerSecretaryError("Telegram ücretli medya fiyatı 1–25000 Stars olmalı")
        identity = await self.identity(int(offer["account_id"]))
        if chat_id <= 0:
            raise SellerSecretaryError("Yalnızca mevcut özel görüşmelere gönderilebilir")
        thread = await self.db.get_secretary_dm_thread(
            int(offer["account_id"]), identity["connection_id"], chat_id
        )
        if not thread or thread["is_paused"] or thread["human_takeover"] or not thread["last_message_at"]:
            raise SellerSecretaryError("Bu satıcının aktif, yanıtlanabilir bir DM görüşmesi bulunamadı")
        last_message = datetime.fromisoformat(str(thread["last_message_at"]).replace("Z", "+00:00"))
        if last_message.tzinfo is None:
            last_message = last_message.replace(tzinfo=timezone.utc)
        if (datetime.now(timezone.utc) - last_message).total_seconds() >= 24 * 3600:
            raise SellerSecretaryError("Son gelen mesaj 24 saatten eski; Telegram Business yanıt penceresi kapalı")
        req_id = request_id or uuid.uuid4().hex
        previous = await self.db.get_paid_media_publication(req_id)
        if previous:
            raise SellerSecretaryError("Bu işlem kimliği daha önce kullanılmış; olası çift gönderim engellendi")
        paths = [p.strip() for p in str(offer["storage_path"]).split(",") if p.strip()]
        if not 1 <= len(paths) <= 10:
            raise SellerSecretaryError("Bir teklif 1–10 medya dosyası içermeli")
        root = Path(__file__).resolve().parents[2]
        upload_root = (root / "data" / "creator_uploads" / str(offer["tenant_id"]) / str(offer["account_id"])).resolve()
        files: Dict[str, Any] = {}
        handles: List[Any] = []
        media = []
        try:
            for index, name in enumerate(paths):
                path = (root / name).resolve() if not Path(name).is_absolute() else Path(name).resolve()
                if not path.is_relative_to(upload_root) or not path.is_file():
                    raise SellerSecretaryError("Medya dosyası satıcının yükleme alanında bulunamadı")
                ext = path.suffix.lower()
                if ext not in {".jpg", ".jpeg", ".png", ".mp4"}:
                    raise SellerSecretaryError("Yalnızca JPG, PNG veya MP4 ücretli medya desteklenir")
                handle = path.open("rb")
                handles.append(handle)
                key = f"media_{index}"
                files[key] = (path.name, handle, "video/mp4" if ext == ".mp4" else "image/png" if ext == ".png" else "image/jpeg")
                media.append({"type": "video" if ext == ".mp4" else "photo", "media": f"attach://{key}"})
            payload = f"offer:{offer['id']}:{req_id}"
            if len(payload.encode()) > 128:
                raise SellerSecretaryError("İşlem kimliği çok uzun")
            try:
                publication_id = await self.db.reserve_paid_media_publication(int(offer["id"]), chat_id, req_id)
            except aiosqlite.IntegrityError:
                raise SellerSecretaryError("Bu işlem kimliği daha önce kullanılmış; çift gönderim engellendi") from None
            result = await self._api(identity["token"], "sendPaidMedia", data={
                "business_connection_id": identity["connection_id"],
                "chat_id": chat_id, "star_count": int(offer["stars_price"]),
                "media": json.dumps(media), "caption": str(offer["title"])[:1024],
                "payload": payload, "protect_content": "true",
            }, files=files)
            await self.db.complete_paid_media_publication(publication_id, int(result["message_id"]))
            return {"publication_id": publication_id, "message_id": result["message_id"],
                    "bot_username": identity["username"]}
        finally:
            for handle in handles:
                handle.close()

    async def sync_transactions(self, account_id: int, *, max_pages: int = 20) -> Dict[str, Any]:
        identity = await self.identity(account_id)
        offers = await self.db.get_creator_offers(identity["account"]["tenant_id"])
        by_id = {int(o["id"]): o for o in offers if int(o["account_id"]) == account_id and o.get("delivery_mode") == "secretary_dm"}
        added = refunded = skipped = 0
        complete = False
        sync = await self.db.get_seller_bot_sync(account_id)
        offset = int(sync["next_offset"]) if sync and int(sync["bot_telegram_id"]) == identity["bot_id"] else 0
        for page in range(max_pages):
            result = await self._api(identity["token"], "getStarTransactions", data={"offset": offset, "limit": 100})
            transactions = result.get("transactions", [])
            for tx in transactions:
                txid = str(tx.get("id", ""))
                amount = int(tx.get("amount", 0))
                if not txid:
                    continue
                unique_id = f"bot:{identity['bot_id']}:{txid}"
                if amount < 0:
                    if await self.db.record_creator_refund(unique_id, f"refund:{unique_id}", raw_event=tx):
                        refunded += 1
                    continue
                source = tx.get("source") or {}
                if source.get("type") != "user" or source.get("transaction_type") != "paid_media_payment":
                    continue
                payload = source.get("paid_media_payload", "")
                parts = payload.split(":", 2)
                if len(parts) != 3 or parts[0] != "offer" or not parts[1].isdigit():
                    skipped += 1
                    continue
                offer = by_id.get(int(parts[1]))
                publication = await self.db.get_paid_media_publication(parts[2])
                buyer = (source.get("user") or {}).get("id")
                if (not offer or not publication or int(publication["offer_id"]) != int(offer["id"])
                        or not buyer or int(publication["channel_id"]) != int(buyer)
                        or amount != int(offer["stars_price"])):
                    skipped += 1
                    continue
                if await self.db.record_creator_sale(int(offer["id"]), offer["seller_name"], amount,
                                                     unique_id, int(buyer), int(publication["id"]), tx):
                    added += 1
            offset += len(transactions)
            await self.db.mark_seller_bot_synced(account_id, identity["bot_id"], offset, len(transactions) < 100)
            if len(transactions) < 100:
                complete = True
                break
        return {"added": added, "refunded": refunded, "unmatched": skipped,
                "complete": complete, "bot_id": identity["bot_id"]}
