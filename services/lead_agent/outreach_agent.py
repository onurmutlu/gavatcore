"""Showgirl DM Outreach & Sales Agent.

Handles automated and manual DM sales outreach, template personalization, quota management,
and hybrid operator safety.
"""
from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime, timezone
from typing import Any, Callable, Coroutine, Dict, List, Optional

from services.lead_agent.lead_db import LeadDatabase
from services.lead_agent.lead_detector import DetectionResult, ShowgirlLeadDetector

logger = logging.getLogger("gavatcore.lead_agent.outreach")


class ShowgirlOutreachAgent:
    """Manages tailored sales messaging to detected show sellers to sell GavatCore software."""

    def __init__(
        self,
        db: Optional[LeadDatabase] = None,
        detector: Optional[ShowgirlLeadDetector] = None,
        send_message_func: Optional[Callable[[int, str], Coroutine[Any, Any, bool]]] = None,
    ) -> None:
        self.db = db or LeadDatabase()
        self.detector = detector or ShowgirlLeadDetector()
        self.send_message_func = send_message_func
        self._is_auto_running = False
        self._last_send_timestamp = 0.0

    def generate_pitch(self, lead: Dict[str, Any]) -> str:
        """Builds tailored pitch message based on detected category and name."""
        category = lead.get("detected_category", "GENERAL")
        name = lead.get("first_name") or (f"@{lead['username']}" if lead.get("username") else "Tatlım")

        templates = self.db.get_templates()
        selected_tpl = None

        # Look for category-specific template
        for tpl in templates:
            if tpl.get("is_active") and tpl.get("category") == category:
                selected_tpl = tpl
                break

        # Fallback to general template
        if not selected_tpl:
            for tpl in templates:
                if tpl.get("is_active") and tpl.get("category") == "GENERAL":
                    selected_tpl = tpl
                    break

        if selected_tpl:
            body = selected_tpl["body"]
        else:
            body = (
                "Selam {name} 💕 İçerik ve show satışlarını otomatikleştiren, IBAN kontrolü ve "
                "manuel teslimat derdini bitiren GavatCore Satış Botunu kurmak ister misin? "
                "5 dakikada kendi botunu açıp Telegram Stars ile tahsilat yapabilirsin. 🌟"
            )

        # Replace tags
        text = body.replace("{name}", str(name).strip())

        settings = self.db.get_settings()
        bot_link = settings.get("sales_bot_link", "https://t.me/gawatbababot/")
        if "{bot_link}" in text:
            text = text.replace("{bot_link}", bot_link)

        return text

    async def send_dm_to_lead(
        self,
        lead_id: int,
        custom_message: Optional[str] = None,
        channel: str = "telegram_dm",
    ) -> Dict[str, Any]:
        """Sends sales pitch to a specific lead and records tracking."""
        lead = self.db.get_lead(lead_id)
        if not lead:
            return {"success": False, "error": "Lead bulunamadı"}

        if lead.get("status") == "blacklisted":
            return {"success": False, "error": "Bu kullanıcı kara listede, mesaj gönderilemez"}

        stats = self.db.get_statistics()
        if stats["remaining_quota"] <= 0:
            return {
                "success": False,
                "error": f"Günlük DM limiti ({stats['daily_limit']}) doldu! Güvenlik için durduruldu.",
            }

        message_text = custom_message or self.generate_pitch(lead)

        # A configured transport is required. A preview must never be recorded as sent.
        if self.send_message_func is None:
            return {
                "success": False,
                "error": "Telegram göndericisi bağlı değil; mesaj gönderilmedi. Önizleme için önerilen metni kullanın.",
            }

        success = False
        status = "failed"

        if self.send_message_func:
            target_id = lead.get("telegram_user_id") or lead.get("username")
            if not target_id:
                return {"success": False, "error": "Geçerli kullanıcı ID veya username yok"}
            try:
                success = await self.send_message_func(target_id, message_text)
                status = "sent" if success else "failed"
            except Exception as e:
                logger.error(f"Mesaj gönderim hatası: {e}")
                success = False
                status = "failed"
        if success:
            log_id = self.db.record_outreach(lead_id, message_text, channel=channel, status=status)
            self._last_send_timestamp = asyncio.get_event_loop().time() if asyncio.get_event_loop().is_running() else 0.0
            return {
                "success": True,
                "lead_id": lead_id,
                "log_id": log_id,
                "message": message_text,
                "status": status,
            }
        else:
            return {"success": False, "error": "Mesaj teslim edilemedi"}

    def process_incoming_group_message(
        self,
        text: str,
        user_id: Optional[int],
        username: Optional[str],
        first_name: Optional[str],
        group_id: Optional[int],
        group_title: Optional[str],
        has_media: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Hook called when a group message is received. Qualifies and saves lead if matched."""
        analysis = self.detector.analyze(
            text=text,
            sender_username=username,
            sender_first_name=first_name,
            has_media=has_media,
        )

        settings = self.db.get_settings()
        min_threshold = int(settings.get("min_confidence_score", "50"))

        if analysis.is_lead and analysis.confidence_score >= min_threshold:
            notes = f"Eşleşmeler: {', '.join(analysis.matched_keywords)} | Sebepler: {'; '.join(analysis.reasons)}"
            lead = self.db.upsert_lead(
                telegram_user_id=user_id,
                username=username,
                first_name=first_name,
                group_id=group_id,
                group_title=group_title,
                detected_category=analysis.category,
                confidence_score=analysis.confidence_score,
                detected_message=text,
                notes=notes,
            )
            logger.info(
                f"🎯 Yeni şovcu tespit edildi! Lead #{lead['id']} (@{username}) | Skor: {analysis.confidence_score}% | Kategori: {analysis.category}"
            )
            return lead

        return None
