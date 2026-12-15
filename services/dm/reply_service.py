"""
DM Reply Service
Handles generating first-contact canned menu, creator catalog links, and AI replies.
"""
import json
import logging
import time
from typing import Any, Dict, List, Optional
from services.ai.grok_client import GrokClient
from core.tenant_models import TenantDatabase

logger = logging.getLogger(__name__)


def render_business_first_reply(
    settings: Dict[str, Any],
    offers: Optional[List[Dict[str, Any]]] = None
) -> str:
    """Build standardized first-contact message with services menu and creator offers."""
    parts: List[str] = []
    intro = str(settings.get("first_reply_text") or settings.get("welcome_message") or "Merhaba! Nasıl yardımcı olabilirim?").strip()
    if intro:
        parts.append(intro)

    services = settings.get("services") or []
    if isinstance(services, list) and services:
        lines = ["📋 **Hizmet Menüsü:**"]
        for item in services[:20]:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            desc = str(item.get("description") or "").strip()
            price = str(item.get("price") or "").strip()
            if not name:
                continue
            line = f"• **{name}**"
            if price:
                line += f" — `{price}`"
            if desc:
                line += f"\n  _{desc}_"
            lines.append(line)
        if len(lines) > 1:
            parts.append("\n".join(lines))

    # Add creator offers if available (Lara / Geisha pilot)
    if offers:
        offer_lines = ["⭐ **Özel Fotoğraf & Video Satışları:**"]
        for off in offers[:5]:
            title = off.get("title") or "Özel İçerik"
            stars_price = off.get("stars_price") or 0
            target = "Sekreter DM" if off.get("delivery_mode") == "secretary_dm" else (off.get("revenue_channel_title") or "Kanal")
            offer_lines.append(f"• **{title}** — {stars_price} ⭐ (`{target}`)")
        if len(offer_lines) > 1:
            parts.append("\n".join(offer_lines))

    invite_url = str(settings.get("invite_url") or "").strip()
    if invite_url:
        invite_text = str(settings.get("invite_text") or "Resmi Kanalımız").strip()
        parts.append(f"🔗 {invite_text}: {invite_url}")

    return "\n\n".join(parts).strip()[:4000]


class DMReplyService:
    """Orchestrates canned menu responses and Grok AI generation."""

    def __init__(self, db: TenantDatabase, grok_client: Optional[GrokClient] = None) -> None:
        self.db = db
        self.grok = grok_client or GrokClient()
        # Short-lived, account-scoped context; intimate message bodies are not persisted.
        self._history: Dict[tuple, Dict[str, Any]] = {}

    async def generate_reply(
        self,
        tenant_id: int,
        account_id: int,
        chat_id: int,
        incoming_texts: List[str],
        is_first_reply: bool,
        seller_name: Optional[str] = None
    ) -> Optional[str]:
        """Produce the appropriate response text (menu or AI)."""
        account = await self.db.get_account(account_id)
        if not account or int(account["tenant_id"]) != int(tenant_id):
            return None
        license_info = await self.db.get_account_license(account_id)
        if not license_info.get("bot_sub_active"):
            logger.info("Account %s has expired basic license; skipping reply", account_id)
            return None

        settings = await self.db.get_account_dm_settings(account_id)
        if not settings["is_enabled"]:
            self._history.pop((account_id, chat_id), None)
            return None

        latest = incoming_texts[-1].strip().lower() if incoming_texts else ""
        if latest in {"/adult_off", "yetişkin sohbeti kapat"}:
            thread = await self._get_thread(account_id, chat_id)
            if thread:
                await self.db.update_thread_adult_state(account_id, thread["connection_id"], chat_id, opted_in=False)
            return "Yetişkin sohbeti kapatıldı. İstersen normal sohbetle devam edebiliriz."
        if latest in {"/adult_on", "yetişkin sohbetini aç"}:
            thread = await self._get_thread(account_id, chat_id)
            if not settings["adult_mode_enabled"] or not thread or not thread["adult_verified"]:
                return "Bu sohbet modu şu anda kullanılamıyor. Normal sohbetle devam edebiliriz."
            await self.db.update_thread_adult_state(account_id, thread["connection_id"], chat_id, opted_in=True)
            return "Yetişkin sohbeti açıldı. Dilediğin an /adult_off yazarak kapatabilirsin."

        if is_first_reply and settings["first_reply_enabled"]:
            offers = [offer for offer in await self.db.get_creator_offers(tenant_id, account_id=account_id)
                      if offer.get("is_active") and offer.get("delivery_mode") == "secretary_dm"]
            text = render_business_first_reply(settings, offers)
            disclosure = "Bu hesapta bazı yanıtlar AI asistanı tarafından hazırlanabilir."
            return f"{text}\n\n{disclosure}".strip() if text else disclosure

        if not settings["gpt_enabled"] or not license_info.get("gpt_addon_active"):
            return None
        if not incoming_texts or not getattr(self.grok, "is_configured", True):
            return None

        thread = await self._get_thread(account_id, chat_id)
        adult_allowed = bool(settings["adult_mode_enabled"] and thread and thread["adult_verified"] and thread["adult_opt_in"])
        tone = {"warm": "sıcak ve samimi", "flirty": "flörtöz ama baskısız", "professional": "profesyonel"}.get(settings["tone"], "samimi")
        system_instruction = (
            f"Sen {account['account_name']} hesabının AI destekli Telegram asistanısın. "
            f"Türkçe, kısa ve {tone} konuş. Kendini gerçek hesap sahibi veya insanmış gibi tanıtma. "
            "Fiyat, ödeme veya bağlantı uydurma; gerektiğinde insan yöneticiye yönlendir. "
            f"Satıcının persona talimatı: {settings['persona_prompt']}\n"
            + ("Yetişkin sohbet modu, bu görüşmede doğrulanmış yetişkin ve açık katılım ile etkin. "
               "Yalnızca rızaya dayalı yetişkin içerik sınırlarında kal. " if adult_allowed else
               "Bu görüşmede yetişkin sohbeti etkin değil; cinsel açıdan açık içerik üretme. ")
            + "Reşit olmayanlar, zorlama, rızasız mahrem içerik veya gerçek kişiyi aldatıcı taklit kesinlikle yasak."
        )
        key = (account_id, chat_id)
        now = time.monotonic()
        entry = self._history.get(key)
        history = entry["messages"] if entry and now - entry["updated"] < 3600 else []
        prompt = "\n".join(incoming_texts)
        try:
            ai_text = await self.grok.generate_reply(
                system_prompt=system_instruction,
                user_text=prompt,
                context_messages=history[-10:],
            )
        except Exception:
            logger.exception("AI reply generation failed for account %s", account_id)
            return None
        if ai_text:
            self._history[key] = {"updated": now, "messages": (history + [
                {"role": "user", "content": prompt[:2000]},
                {"role": "assistant", "content": ai_text[:2000]},
            ])[-10:]}
        return ai_text or None

    async def _get_thread(self, account_id: int, chat_id: int) -> Optional[Dict[str, Any]]:
        connection = await self.db.get_business_connection_by_account(account_id)
        if not connection:
            return None
        return await self.db.get_secretary_dm_thread(account_id, connection["connection_id"], chat_id)
