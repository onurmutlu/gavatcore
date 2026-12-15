"""Public tenant-isolated Telegram Stars storefront lifecycle."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from core.tenant_models import TenantDatabase
from services.telegram.seller_secretary import SellerSecretaryError, SellerSecretaryService

logger = logging.getLogger(__name__)


class StoreConfigurationError(ValueError):
    """Store is not ready to accept a public payment."""


class CreatorStoreService:
    def __init__(self, db: TenantDatabase, secretary: Optional[SellerSecretaryService] = None) -> None:
        self.db = db
        self.secretary = secretary or SellerSecretaryService(db)

    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def _upload_root(product: Dict[str, Any]) -> Path:
        repo_root = Path(__file__).resolve().parents[2]
        return repo_root / "data" / "creator_uploads" / str(product["tenant_id"]) / str(product["account_id"])

    @classmethod
    def _validated_paths(cls, product: Dict[str, Any]) -> List[Path]:
        root = cls._upload_root(product).resolve()
        validated: List[Path] = []
        for entry in product.get("delivery_file_paths", []):
            value = str(entry).strip()
            if not value:
                continue
            repo_root = Path(__file__).resolve().parents[2]
            candidate = (repo_root / value).resolve() if not Path(value).is_absolute() else Path(value).resolve()
            if not candidate.is_relative_to(root) or not candidate.is_file():
                raise SellerSecretaryError("Teslim dosyası satıcının yükleme alanında bulunamadı")
            if candidate.suffix.lower() not in {".jpg", ".jpeg", ".png", ".mp4", ".pdf", ".zip"}:
                raise SellerSecretaryError("Teslim dosyasının biçimi desteklenmiyor")
            if candidate.stat().st_size > 50 * 1024 * 1024:
                raise SellerSecretaryError("Teslim dosyası 50 MB sınırını aşıyor")
            validated.append(candidate)
        return validated

    @staticmethod
    def _public_product(product: Dict[str, Any]) -> Dict[str, Any]:
        return {"product_id": int(product["id"]), "title": product["title"],
                "description": product["description"], "product_type": product["product_type"],
                "stars_price": int(product["stars_price"]), "currency": "XTR",
                "stock_quantity": int(product["stock_quantity"]) if product.get("stock_quantity") is not None else None,
                "vip_duration_days": int(product["vip_duration_days"]) if product["product_type"] == "vip" else None}

    async def public_store(self, slug: str) -> Dict[str, Any]:
        store = await self.db.get_store_by_slug(slug)
        if not store:
            raise ValueError("Mağaza bulunamadı")
        products = await self.db.get_creator_store_products(int(store["tenant_id"]), int(store["account_id"]), active_only=True)
        return {"store": {"slug": store["slug"], "display_name": store["display_name"],
                           "description": store["description"],
                           "support_contact": store["support_contact"],
                           "refund_policy": store["refund_policy"], "terms_policy": store["terms_policy"]},
                "products": [self._public_product(product) for product in products]}

    async def create_invoice(self, slug: str, product_id: int, buyer_telegram_id: int) -> Dict[str, str]:
        if int(buyer_telegram_id) <= 0:
            raise ValueError("Telegram alıcı kimliği geçersiz")
        product = await self.db.get_shop_product(slug, product_id)
        if not product:
            raise ValueError("Mağaza ürünü bulunamadı veya satışta değil")
        store = await self.db.get_store_by_slug(slug)
        if not store or not str(store.get("support_contact", "")).strip() \
                or not str(store.get("refund_policy", "")).strip() \
                or not str(store.get("terms_policy", "")).strip():
            raise StoreConfigurationError("Satış öncesi mağaza destek iletişimi, iade politikası ve koşulları yapılandırılmalı")
        order_id = secrets.token_urlsafe(18)
        access_token = secrets.token_urlsafe(32)
        payload = f"shop:{order_id}"
        if len(payload.encode("utf-8")) > 128:
            raise RuntimeError("Invoice payload sınırını aşıyor")
        order = await self.db.create_shop_order(
            order_id=order_id, slug=slug, product_id=product_id,
            access_token_hash=self._token_hash(access_token), invoice_payload=payload,
            buyer_telegram_id=int(buyer_telegram_id),
        )
        try:
            identity = await self.secretary.identity(int(order["account_id"]))
            invoice_link = await self.secretary._api(identity["token"], "createInvoiceLink", data={
                "title": str(product["title"])[:32],
                "description": str(product["description"] or product["title"])[:255],
                "payload": payload,
                "provider_token": "",
                "currency": "XTR",
                "prices": json.dumps([{"label": str(product["title"])[:32], "amount": int(product["stars_price"])}]),
            })
        except Exception:
            await self.db.mark_shop_invoice_failed(order_id)
            raise
        if not isinstance(invoice_link, str) or not invoice_link.startswith("https://t.me/"):
            await self.db.mark_shop_invoice_failed(order_id)
            raise SellerSecretaryError("Telegram geçerli fatura bağlantısı döndürmedi")
        return {"invoice_link": invoice_link, "order_id": order_id, "access_token": access_token}

    async def buyer_order(self, order_id: str, access_token: str) -> Dict[str, Any]:
        order = await self.db.get_shop_order(order_id)
        if not order or not hmac.compare_digest(str(order["access_token_hash"]), self._token_hash(access_token)):
            raise ValueError("Sipariş bulunamadı")
        response: Dict[str, Any] = {
            "order_id": order["id"], "status": order["status"],
            "delivery_status": order["delivery_status"], "product": order["product_title"],
            "product_type": order["product_type"], "stars_amount": int(order["stars_amount"]),
            "currency": "XTR", "created_at": order["created_at"], "paid_at": order["paid_at"],
        }
        if order["product_type"] == "vip":
            entitlement = await self.db.get_shop_entitlement(order_id)
            if entitlement and order["status"] == "delivered":
                response["membership_expires_at"] = entitlement["membership_expires_at"]
                response["invite_link"] = entitlement["invite_link"]
        return response

    async def handle_pre_checkout(self, query: Dict[str, Any], account_id: int) -> bool:
        query_id = str(query.get("id", ""))
        sender_id = int((query.get("from") or {}).get("id", 0))
        payload = str(query.get("invoice_payload", ""))
        valid = bool(query_id and sender_id and payload)
        # The worker always answers from its own seller token. Validate account ownership
        # before mutating/binding the buyer on a pending order.
        identity = await self.secretary.identity(int(account_id))
        order = await self.db.get_shop_order(payload[5:]) if payload.startswith("shop:") else None
        if not order or int(order["account_id"]) != int(account_id):
            valid = False
        if valid:
            try:
                valid = await self.db.validate_shop_pre_checkout(
                    invoice_payload=payload, payer_id=sender_id,
                    currency=str(query.get("currency", "")), amount=int(query.get("total_amount", -1)),
                )
            except (TypeError, ValueError):
                valid = False
        args: Dict[str, Any] = {"pre_checkout_query_id": query_id, "ok": valid}
        if not valid:
            args["error_message"] = "Sipariş, alıcı veya Stars tutarı doğrulanamadı. Yeni fatura isteyin."
        await self.secretary._api(identity["token"], "answerPreCheckoutQuery", data=args)
        return valid

    async def handle_successful_payment(self, message: Dict[str, Any]) -> Dict[str, Any]:
        payment = message.get("successful_payment") or {}
        payer_id = int((message.get("from") or {}).get("id", 0))
        payload = str(payment.get("invoice_payload", ""))
        if not payer_id or not payload.startswith("shop:"):
            raise ValueError("Başarılı ödeme olayı mağaza siparişiyle eşleşmedi")
        order_id = payload[5:]
        applied = await self.db.apply_shop_successful_payment(
            order_id=order_id, invoice_payload=payload, payer_id=payer_id,
            currency=str(payment.get("currency", "")), amount=int(payment.get("total_amount", -1)),
            telegram_charge_id=str(payment.get("telegram_payment_charge_id", "")),
            provider_charge_id=str(payment.get("provider_payment_charge_id", "")),
        )
        await self.deliver_paid_order(order_id)
        latest = await self.db.get_shop_order(order_id)
        return {"order_id": order_id, "status": latest["status"] if latest else "paid",
                "duplicate": bool(applied.get("duplicate"))}

    async def deliver_paid_order(self, order_id: str) -> bool:
        order = await self.db.claim_shop_delivery(order_id)
        if not order:
            current = await self.db.get_shop_order(order_id)
            return bool(current and current["delivery_status"] == "delivered")
        try:
            identity = await self.secretary.identity(int(order["account_id"]))
            if order["product_type"] == "digital":
                text = str(order["delivery_text"] or "").strip()
                if text:
                    await self.secretary._api(identity["token"], "sendMessage", data={
                        "chat_id": int(order["buyer_telegram_id"]), "text": text[:4096],
                        "protect_content": "true",
                    })
                for path in self._validated_paths(order):
                    with path.open("rb") as handle:
                        await self.secretary._api(identity["token"], "sendDocument", data={
                            "chat_id": int(order["buyer_telegram_id"]), "protect_content": "true",
                        }, files={"document": (path.name, handle, "application/octet-stream")})
            else:
                entitlement = await self.db.get_shop_entitlement(order_id)
                if not entitlement:
                    raise SellerSecretaryError("VIP üyelik kaydı bulunamadı")
                invite = entitlement.get("invite_link")
                expiry_dt = datetime.fromisoformat(str(entitlement["membership_expires_at"]).replace("Z", "+00:00"))
                if expiry_dt.tzinfo is None:
                    expiry_dt = expiry_dt.replace(tzinfo=timezone.utc)
                expiry_epoch = int(expiry_dt.timestamp())
                if not invite:
                    me = await self.secretary._api(identity["token"], "getMe")
                    member = await self.secretary._api(identity["token"], "getChatMember", data={
                        "chat_id": int(entitlement["channel_id"]), "user_id": int(me["id"]),
                    })
                    if member.get("status") != "administrator" or not member.get("can_invite_users"):
                        raise SellerSecretaryError("VIP kanalı için bot yönetici ve davet yetkili olmalı")
                    created = await self.secretary._api(identity["token"], "createChatInviteLink", data={
                        "chat_id": int(entitlement["channel_id"]), "expire_date": expiry_epoch,
                        "member_limit": 1, "name": f"shop-{order_id[:20]}",
                    })
                    invite = str(created["invite_link"])
                    await self.db.save_shop_invite(order_id, invite, entitlement["membership_expires_at"])
                await self.secretary._api(identity["token"], "sendMessage", data={
                    "chat_id": int(order["buyer_telegram_id"]),
                    "text": f"Ödemeniz alındı. VIP kanal davet bağlantınız (30 günlük üyelik): {invite}",
                    "protect_content": "true",
                })
            await self.db.finish_shop_delivery(order_id, success=True)
            return True
        except Exception as exc:
            safe_error = str(exc)[:500] or "teslimat başarısız"
            await self.db.finish_shop_delivery(order_id, success=False, error=safe_error)
            logger.warning("Mağaza teslimatı başarısız; order=%s reason=%s", order_id, safe_error)
            return False

    async def refund_order(self, tenant_id: int, account_id: int, order_id: str, reason: str) -> Dict[str, Any]:
        order = await self.db.claim_shop_refund(order_id, tenant_id, account_id, reason)
        if order.get("already_refunded"):
            return {"order_id": order_id, "status": "refunded", "idempotent": True}
        try:
            identity = await self.secretary.identity(account_id)
            await self.secretary._api(identity["token"], "refundStarPayment", data={
                "user_id": int(order["buyer_telegram_id"]),
                "telegram_payment_charge_id": str(order["telegram_payment_charge_id"]),
            })
        except Exception:
            await self.db.fail_shop_refund(order_id)
            raise
        completed = await self.db.complete_shop_refund(order_id)
        if not completed:
            raise RuntimeError("Telegram iadeyi kabul etti ancak sipariş kaydı tamamlanamadı; uzlaştırma gerekli")
        if completed.get("product_type") == "vip":
            entitlements = await self.db.list_shop_access_revoke_pending(
                int(completed["account_id"]), int(completed["buyer_telegram_id"]), int(completed["vip_channel_id"]),
            )
            for entitlement in entitlements:
                await self.revoke_order_access(str(entitlement["order_id"]), force=True)
        try:
            identity = await self.secretary.identity(account_id)
            await self.secretary._api(identity["token"], "sendMessage", data={
                "chat_id": int(order["buyer_telegram_id"]),
                "text": "Siparişiniz iade edildi. VIP kanal erişiminiz kaldırılıyor.",
            })
        except Exception as exc:
            logger.warning("İade bildirimi gönderilemedi; order=%s reason=%s", order_id, str(exc)[:300])
        pending_access = False
        if completed.get("product_type") == "vip":
            pending_access = await self.db.shop_access_revocation_pending(
                int(completed["account_id"]), int(completed["buyer_telegram_id"]), int(completed["vip_channel_id"]),
            )
        return {"order_id": order_id, "status": "refunded",
                "access_revocation": "pending" if pending_access else "complete"}

    async def revoke_order_access(self, order_id: str, *, force: bool = False) -> bool:
        entitlement = await self.db.get_shop_entitlement(order_id)
        if not entitlement or entitlement["revoke_status"] == "revoked":
            return True
        expiry_dt = datetime.fromisoformat(str(entitlement["membership_expires_at"]).replace("Z", "+00:00"))
        if expiry_dt.tzinfo is None:
            expiry_dt = expiry_dt.replace(tzinfo=timezone.utc)
        if not force and expiry_dt > datetime.now(timezone.utc):
            return False
        try:
            identity = await self.secretary.identity(int(entitlement["account_id"]))
            status = entitlement["revoke_status"]
            if status in {"active", "ban_pending"}:
                await self.secretary._api(identity["token"], "banChatMember", data={
                    "chat_id": int(entitlement["channel_id"]),
                    "user_id": int(entitlement["buyer_telegram_id"]), "revoke_messages": "false",
                })
                await self.db.update_shop_entitlement_revoke(int(entitlement["id"]), "unban_pending")
                status = "unban_pending"
            if status == "unban_pending":
                await self.secretary._api(identity["token"], "unbanChatMember", data={
                    "chat_id": int(entitlement["channel_id"]),
                    "user_id": int(entitlement["buyer_telegram_id"]), "only_if_banned": "true",
                })
            await self.db.update_shop_entitlement_revoke(int(entitlement["id"]), "revoked")
            return True
        except Exception as exc:
            current = await self.db.get_shop_entitlement(order_id)
            pending_status = current["revoke_status"] if current else "ban_pending"
            if pending_status not in {"ban_pending", "unban_pending"}:
                pending_status = "ban_pending"
            await self.db.update_shop_entitlement_revoke(int(entitlement["id"]), pending_status, str(exc)[:500])
            logger.warning("VIP erişim kaldırma bekliyor; order=%s state=%s reason=%s", order_id, pending_status, str(exc)[:300])
            return False

    async def run_maintenance_once(self, account_id: Optional[int] = None) -> Dict[str, int]:
        expired_orders = await self.db.expire_stale_shop_orders(account_id=account_id)
        expired = await self.db.list_expired_shop_entitlements(account_id=account_id)
        revoked = sum([1 for entitlement in expired if await self.revoke_order_access(str(entitlement["order_id"]), force=True)])
        failed_orders = await self.db.retryable_shop_deliveries(account_id=account_id)
        delivered = sum([1 for order_id in failed_orders if await self.deliver_paid_order(order_id)])
        reminders = await self._send_due_renewal_reminders(account_id=account_id)
        return {"revoked": revoked, "delivery_retries": delivered, "expired_orders": expired_orders,
                "renewal_reminders": reminders}

    async def _send_due_renewal_reminders(self, account_id: Optional[int] = None) -> int:
        sent = 0
        due = await self.db.list_due_shop_renewal_reminders(days_before_expiry=3, account_id=account_id)
        for entitlement in due:
            entitlement_id = int(entitlement["id"])
            if not await self.db.claim_shop_renewal_reminder(entitlement_id, days_before_expiry=3):
                continue
            try:
                invoice_link = str(entitlement.get("renewal_invoice_link") or "")
                existing_order_id = str(entitlement.get("renewal_reminder_order_id") or "")
                existing_order = await self.db.get_shop_order(existing_order_id) if existing_order_id else None
                reusable = False
                if invoice_link and existing_order and existing_order["status"] == "pending":
                    try:
                        created_at = datetime.fromisoformat(str(existing_order["created_at"]).replace("Z", "+00:00"))
                        if created_at.tzinfo is None:
                            created_at = created_at.replace(tzinfo=timezone.utc)
                        reusable = (datetime.now(timezone.utc) - created_at).total_seconds() < 30 * 60
                    except ValueError:
                        reusable = False
                if not reusable:
                    invoice = await self.create_invoice(
                        str(entitlement["slug"]), int(entitlement["product_id"]),
                        int(entitlement["buyer_telegram_id"]),
                    )
                    invoice_link = invoice["invoice_link"]
                    await self.db.save_shop_renewal_invoice(
                        entitlement_id, invoice["order_id"], invoice_link,
                    )
                identity = await self.secretary.identity(int(entitlement["account_id"]))
                expires_at = datetime.fromisoformat(
                    str(entitlement["membership_expires_at"]).replace("Z", "+00:00")
                )
                expiry_label = expires_at.strftime("%d.%m.%Y")
                await self.secretary._api(identity["token"], "sendMessage", data={
                    "chat_id": int(entitlement["buyer_telegram_id"]),
                    "text": f"VIP üyeliğiniz {expiry_label} tarihinde sona erecek. "
                            "Devam etmek için aşağıdaki tek seferlik Telegram Stars faturasıyla "
                            "30 gün yenileyebilirsiniz. Otomatik tahsilat yapılmaz.",
                    "reply_markup": json.dumps({"inline_keyboard": [[
                        {"text": "VIP üyeliğini 30 gün yenile", "url": invoice_link},
                    ]]}),
                })
                await self.db.finish_shop_renewal_reminder(entitlement_id, success=True)
                sent += 1
            except Exception as exc:
                await self.db.finish_shop_renewal_reminder(
                    entitlement_id, success=False, error=type(exc).__name__,
                )
                logger.warning(
                    "VIP renewal reminder failed; account=%s entitlement=%s error=%s",
                    entitlement["account_id"], entitlement_id, type(exc).__name__,
                )
        return sent

    async def poll_bot_updates(self, account_id: int, offset: int = 0) -> int:
        identity = await self.secretary.identity(account_id)
        result = await self.secretary._api(identity["token"], "getUpdates", data={
            "offset": offset, "timeout": 25,
            "allowed_updates": json.dumps(["pre_checkout_query", "message"]),
        })
        next_offset = offset
        for update in result or []:
            update_id = int(update.get("update_id", 0))
            try:
                if update.get("pre_checkout_query"):
                    await self.handle_pre_checkout(update["pre_checkout_query"], account_id)
                message = update.get("message") or {}
                if message.get("successful_payment"):
                    await self.handle_successful_payment(message)
            except Exception as exc:
                logger.error("Satıcı ödeme olayı işlenemedi; account=%s update=%s reason=%s", account_id, update_id, str(exc)[:300])
                # Reject failed pre-checkout quickly; successful payments remain recorded/retryable.
            next_offset = max(next_offset, update_id + 1)
        return next_offset
