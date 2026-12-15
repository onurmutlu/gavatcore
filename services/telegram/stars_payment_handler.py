"""
Telegram Stars Payment & Webhook/Update Handler.

Connects Telegram Bot API payment events (pre_checkout_query, successful_payment, refundStarPayment)
directly to StarsLedger and state machines:
- pre_checkout_query: Validates order freshness and amount; grants NO license.
- successful_payment: Idempotently verifies telegram_payment_charge_id, grants entitlement, fulfills delivery.
- refundStarPayment: Executes full 4-stage refund state machine and revokes entitlements.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Dict, List, Optional, Union

from services.billing.domain import (
    OrderStatus,
    PaymentStatus,
    EntitlementStatus,
    RefundStatus,
    InvalidStateTransitionError,
)
from services.billing.stars_ledger import StarsLedger

logger = logging.getLogger("gavatcore.stars_handler")


class TelegramStarsPaymentHandler:
    """
    Handles all Telegram Stars billing interactions with end-to-end idempotency,
    entitlement provisioning, and reconciliation integration.
    """

    def __init__(
        self,
        ledger: StarsLedger,
        api_caller: Callable[..., Any],
        catalog: Optional[Dict[str, Dict[str, Any]]] = None,
        on_license_grant: Optional[Callable[[int, str, str], Any]] = None,
        on_license_revoke: Optional[Callable[[int, str, str], Any]] = None,
        on_content_deliver: Optional[Callable[[int, Dict[str, Any]], Any]] = None,
        default_workspace_id: str = "",
    ) -> None:
        self.ledger = ledger
        self.api = api_caller
        self.catalog = catalog or {}
        self.on_license_grant = on_license_grant
        self.on_license_revoke = on_license_revoke
        self.on_content_deliver = on_content_deliver
        self.default_workspace_id = default_workspace_id

    # -------------------------------------------------------------------------
    # 1. Invoice Creation & Dispatch
    # -------------------------------------------------------------------------

    async def send_invoice(
        self,
        chat_id: int,
        user_id: int,
        product_sku_or_dict: Union[str, Dict[str, Any]],
        campaign_id: str = "",
        workspace_id: Optional[str] = None,
    ) -> str:
        """
        Creates an immutable pending order in the sales ledger and sends an official
        Telegram Stars invoice to the customer.
        """
        if isinstance(product_sku_or_dict, str):
            sku = product_sku_or_dict
            product = self.catalog.get(sku)
            if not product:
                raise ValueError(f"Ürün katalogda bulunamadı: '{sku}'")
        else:
            product = product_sku_or_dict
            sku = product.get("sku") or product.get("id") or "custom_item"

        price_xtr = int(product.get("stars", product.get("price", 0)))
        if price_xtr <= 0:
            raise ValueError("Stars tutarı sıfırdan büyük olmalıdır.")

        title = str(product.get("title", sku))[:32]
        description = str(product.get("description", "Dijital hizmet / lisans teslimatı"))[:255]
        ws_id = workspace_id if workspace_id is not None else self.default_workspace_id

        # Create order in Sales Ledger
        order_id = self.ledger.create_order(
            user_id=user_id,
            product=product,
            campaign_id=campaign_id,
            product_id=sku,
            workspace_id=ws_id,
        )

        # Telegram Stars invoices require currency='XTR' and provider_token=''
        invoice_params = {
            "chat_id": chat_id,
            "title": title,
            "description": description,
            "payload": order_id,
            "currency": "XTR",
            "prices": [{"label": title, "amount": price_xtr}],
            "provider_token": "",
        }

        call_result = self.api("sendInvoice", **invoice_params)
        if hasattr(call_result, "__await__"):
            await call_result

        logger.info("Stars invoice dispatched: order=%s user=%s price=%s XTR", order_id, user_id, price_xtr)
        return order_id

    # -------------------------------------------------------------------------
    # 2. Pre-Checkout Query (Intent Validation ONLY)
    # -------------------------------------------------------------------------

    async def handle_pre_checkout_query(self, query: Dict[str, Any]) -> bool:
        """
        Responds to Telegram's pre_checkout_query within 10 seconds.
        Validates payload, expected user, currency, price match, and expiration.
        P0 RULE: pre_checkout_query DOES NOT GRANT LICENSES OR DELIVER CONTENT.
        """
        query_id = query.get("id", "")
        sender_id = (query.get("from") or {}).get("id")
        if not query_id or not sender_id:
            logger.warning("Invalid pre_checkout_query received without id or from")
            return False

        # Validate order in sales ledger
        validated_order = self.ledger.validate_pre_checkout(query, user_id=sender_id)
        is_ok = validated_order is not None

        reply_kwargs: Dict[str, Any] = {
            "pre_checkout_query_id": query_id,
            "ok": is_ok,
        }
        if not is_ok:
            reply_kwargs["error_message"] = "Sipariş süresi doldu veya doğrulanamadı. Lütfen yeniden sipariş verin."

        call_res = self.api("answerPreCheckoutQuery", **reply_kwargs)
        if hasattr(call_res, "__await__"):
            await call_res

        logger.info("pre_checkout_query answered: id=%s ok=%s user=%s", query_id, is_ok, sender_id)
        return is_ok

    # -------------------------------------------------------------------------
    # 3. Successful Payment (Idempotent Entitlement Grant & Delivery)
    # -------------------------------------------------------------------------

    async def handle_successful_payment(self, message: Dict[str, Any]) -> Dict[str, Any]:
        """
        Processes successful_payment update:
        1. Checks DB idempotency via unique telegram_payment_charge_id.
        2. Applies payment to ledger with status='paid'.
        3. Grants active entitlement to user.
        4. Fulfills content / license delivery.
        5. Marks order delivered.
        """
        payment = message.get("successful_payment")
        sender = message.get("from") or {}
        chat = message.get("chat") or {}
        user_id = sender.get("id")
        chat_id = chat.get("id", user_id)

        if not payment or not user_id:
            raise ValueError("successful_payment verisi veya kullanıcı ID'si eksik")

        charge_id = payment.get("telegram_payment_charge_id")
        payload = payment.get("invoice_payload")

        # Apply payment to ledger idempotently
        apply_result = self.ledger.apply_successful_payment(
            payment=payment,
            user_id=user_id,
            on_license_grant=self.on_license_grant,
        )

        order_data = apply_result.get("order") or self.ledger.get_order(payload) or {}

        # If duplicate update re-delivered, do not re-grant; re-send delivery if needed
        if apply_result.get("status") == "already_processed":
            logger.info("Payment re-delivery received for charge %s. Replaying delivery confirmation.", charge_id)
            await self._deliver_content(chat_id=chat_id, user_id=user_id, order=order_data)
            return apply_result

        # Fulfill delivery
        await self._deliver_content(chat_id=chat_id, user_id=user_id, order=order_data)
        self.ledger.mark_delivered(payload)

        # Send confirmation receipt message
        receipt_text = (
            f"✅ **Ödeme Doğrulandı ve Hak Tanımlandı!**\n\n"
            f"⭐ **Tahsil Edilen:** `{payment.get('total_amount', 0)} Stars`\n"
            f"🔑 **İşlem Referansı:** `{charge_id}`\n"
            f"📦 **Ürün:** `{order_data.get('product_id', 'Özel Hizmet')}`\n\n"
            f"Hizmetiniz anında aktif edildi. İyi günlerde kullanın! 🥂"
        )
        call_msg = self.api("sendMessage", chat_id=chat_id, text=receipt_text)
        if hasattr(call_msg, "__await__"):
            await call_msg

        logger.info("Payment completed and delivered: charge=%s order=%s", charge_id, payload)
        return apply_result

    async def _deliver_content(self, chat_id: int, user_id: int, order: Dict[str, Any]) -> None:
        """Executes delivery mechanism (custom callback or content string)."""
        content = order.get("content", "")
        if self.on_content_deliver:
            try:
                res = self.on_content_deliver(user_id, order)
                if hasattr(res, "__await__"):
                    await res
                return
            except Exception as exc:
                logger.error("Error executing on_content_deliver callback: %s", exc)

        if content:
            call_res = self.api("sendMessage", chat_id=chat_id, text=str(content), protect_content=True)
            if hasattr(call_res, "__await__"):
                await call_res

    # -------------------------------------------------------------------------
    # 4. Refund & Entitlement Revocation
    # -------------------------------------------------------------------------

    async def process_refund(
        self,
        telegram_payment_charge_id: str,
        reason: str = "customer_request",
        notify_user: bool = True,
    ) -> Dict[str, Any]:
        """
        Executes full refund:
        1. Calls Telegram refundStarPayment.
        2. Records refund and marks order/payment refunded.
        3. Revokes associated active entitlements.
        4. Optionally notifies user.
        """
        refund_res = await self.ledger.process_refund(
            telegram_payment_charge_id=telegram_payment_charge_id,
            reason=reason,
            api_caller=self.api,
            on_license_revoke=self.on_license_revoke,
        )

        if refund_res.get("status") == "refunded" and notify_user:
            order_id = refund_res.get("order_id")
            order = self.ledger.get_order(order_id) if order_id else None
            user_id = order.get("user_id") if order else None
            if user_id:
                try:
                    notice = (
                        f"ℹ️ **Stars İade Bildirimi**\n\n"
                        f"⭐ `{refund_res.get('amount', 0)} Stars` tutarındaki ödemeniz hesabınıza iade edildi.\n"
                        f"İlgili erişim hakkı ve lisans sonlandırılmıştır."
                    )
                    call_msg = self.api("sendMessage", chat_id=int(user_id), text=notice)
                    if hasattr(call_msg, "__await__"):
                        await call_msg
                except Exception as exc:
                    logger.warning("Failed to send refund notification to user %s: %s", user_id, exc)

        return refund_res

    # -------------------------------------------------------------------------
    # 5. Universal Telegram Update Router
    # -------------------------------------------------------------------------

    async def handle_update(self, update: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Entrypoint for Telegram webhook updates or polling events.
        """
        # A. Pre-checkout query
        if "pre_checkout_query" in update:
            approved = await self.handle_pre_checkout_query(update["pre_checkout_query"])
            return {"type": "pre_checkout_query", "approved": approved}

        # B. Message update
        message = update.get("message") or update.get("channel_post")
        if not message:
            return None

        # Successful payment
        if "successful_payment" in message:
            res = await self.handle_successful_payment(message)
            return {"type": "successful_payment", "result": res}

        sender = message.get("from") or {}
        user_id = sender.get("id")
        text = str(message.get("text", "")).strip()

        if not user_id:
            return None

        # C. Consent & Bot Interaction tracking on /start
        if text.startswith("/start"):
            self.ledger.record_user_consent(
                user_id=user_id,
                bot_started=True,
                marketing_opt_in=True,
            )
            self.ledger.track_event("bot_started", user_id=user_id)
            return {"type": "bot_started", "user_id": user_id}

        # D. /buy <sku> command
        if text.startswith("/buy"):
            parts = text.split(maxsplit=1)
            if len(parts) > 1:
                sku = parts[1].strip()
                chat_id = message.get("chat", {}).get("id", user_id)
                order_id = await self.send_invoice(
                    chat_id=chat_id,
                    user_id=user_id,
                    product_sku_or_dict=sku,
                )
                return {"type": "invoice_sent", "order_id": order_id, "sku": sku}

        return None
