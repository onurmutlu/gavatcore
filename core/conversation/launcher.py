#!/usr/bin/env python3
"""
🤖 GAVATCore AI-Powered Conversation Launcher (Phase 2 - Natural Conversation Edition)
====================================================================================
ONUR METODU - Phase 2 Advanced Multi-Bot Campaign & Real-Time Reply Tracking
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timedelta
import json
import logging
import os
from pathlib import Path
import random
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("gavatcore.conversation.launcher")

# Import optimizer
try:
    from core.conversation.optimizer import AIConversationOptimizer
except ImportError:
    # If running from a different path
    root = Path(__file__).resolve().parent.parent.parent
    sys.path.insert(0, str(root))
    from core.conversation.optimizer import AIConversationOptimizer

# Telethon imports with safe fallback for simulation/testing
try:
    from telethon import TelegramClient, events
    from telethon.errors import (
        ChatWriteForbiddenError,
        FloodWaitError,
        UserBannedInChannelError,
    )
    TELETHON_AVAILABLE = True
except ImportError:
    TELETHON_AVAILABLE = False


class AIConversationLauncher:
    """
    Phase 2 Conversation Launcher:
    Orchestrates natural conversation campaigns across multiple bot accounts,
    enforces military-grade anti-spam limits, and listens for replies in real-time.
    """

    def __init__(
        self,
        target_group: str = "@arayisonlyvips",
        optimizer: Optional[AIConversationOptimizer] = None,
        api_id: Optional[int] = None,
        api_hash: Optional[str] = None,
        session_dir: str = "sessions",
    ) -> None:
        self.optimizer = optimizer or AIConversationOptimizer()
        self.target_group = target_group
        self.session_dir = session_dir

        # Telegram credentials
        self.api_id = api_id or int(os.getenv("TELEGRAM_API_ID", os.getenv("API_ID", "29943673")))
        self.api_hash = api_hash or os.getenv("TELEGRAM_API_HASH", os.getenv("API_HASH", "c5d8076c4d6d9d6e8b8b8b8b8b8b8b8b"))

        # Default bot profiles
        self.bot_configs = [
            {"name": "YayınCı-Lara", "session_aliases": ["yayincilaraniz", "yayincilara", "_15157448533", "_905382617727"], "persona": "yayincilara"},
            {"name": "Geisha", "session_aliases": ["geishanizx", "xxxgeisha", "_19142879542", "_905486306226"], "persona": "xxxgeisha"},
            {"name": "BabaGAVAT", "session_aliases": ["gawatbaba", "babagavat", "_905513272355"], "persona": "babagavat"},
        ]

        # In-memory tracking structures for real-time reply detection
        # Key: (chat_id, telethon_msg_id) -> metadata
        self.tracked_messages: Dict[Tuple[int, int], Dict[str, Any]] = {}

        # Rate limiting state
        self.bot_hourly_history: Dict[str, List[datetime]] = {}
        self.group_daily_history: Dict[str, List[datetime]] = {}
        self.last_mention_times: Dict[str, datetime] = {}

        # Active Telethon clients
        self.active_clients: List[TelegramClient] = []

    def _resolve_session_path(self, aliases: List[str]) -> Optional[str]:
        """Find an existing session file on disk matching any alias."""
        base_dir = Path(self.session_dir)
        for alias in aliases:
            # Check direct name
            p = base_dir / f"{alias}.session"
            if p.exists():
                return str(base_dir / alias)
            # Check strip leading underscore or extension
            clean_alias = alias.lstrip("_")
            p2 = base_dir / f"{clean_alias}.session"
            if p2.exists():
                return str(base_dir / clean_alias)

        # Fallback: check any file in sessions containing the alias
        for f in base_dir.glob("*.session"):
            for alias in aliases:
                if alias.lower() in f.stem.lower():
                    return str(base_dir / f.stem)

        return None

    # ==================== RATE LIMITING & VALIDATION ====================

    def is_rate_limited(self, bot_name: str, group_name: str) -> bool:
        """
        Anti-Spam Rate Limiting:
        - Max 5 conversations/bot/hour
        - Max 2 conversations/group/day
        - At least 1 hour between conversations in the same group
        """
        now = datetime.now()

        # 1. Bot hourly check
        if bot_name not in self.bot_hourly_history:
            self.bot_hourly_history[bot_name] = []
        self.bot_hourly_history[bot_name] = [
            t for t in self.bot_hourly_history[bot_name] if now - t < timedelta(hours=1)
        ]
        if len(self.bot_hourly_history[bot_name]) >= 5:
            logger.info(f"⏭️ [{bot_name}] Saatlik limit dolu (5/5). Bekleniyor...")
            return True

        # 2. Group daily check
        group_key = f"{bot_name}:{group_name}"
        if group_key not in self.group_daily_history:
            self.group_daily_history[group_key] = []
        self.group_daily_history[group_key] = [
            t for t in self.group_daily_history[group_key] if now - t < timedelta(days=1)
        ]
        if len(self.group_daily_history[group_key]) >= 2:
            logger.info(f"⏭️ [{group_name}] Günlük grup limiti dolu (2/2).")
            return True

        # 3. Minimum 1-hour interval in same group
        if self.group_daily_history[group_key]:
            last_conv = max(self.group_daily_history[group_key])
            if now - last_conv < timedelta(hours=1):
                remaining = int((timedelta(hours=1) - (now - last_conv)).total_seconds() / 60)
                logger.info(f"⏭️ [{group_name}] Grup için {remaining} dk bekleme süresi var.")
                return True

        return False

    def update_rate_limits(self, bot_name: str, group_name: str) -> None:
        """Record a successful conversation dispatch in the rate limiting logs."""
        now = datetime.now()
        self.bot_hourly_history.setdefault(bot_name, []).append(now)
        group_key = f"{bot_name}:{group_name}"
        self.group_daily_history.setdefault(group_key, []).append(now)

    def get_dynamic_delay(self) -> float:
        """Get optimal random delay between message dispatches."""
        if self.optimizer.is_peak_hours():
            # Fast pacing during peak hours (19:00 - 22:00)
            return random.uniform(45.0, 90.0)
        elif self.optimizer.is_avoid_hours():
            # Very slow pacing during night hours (02:00 - 07:00)
            return random.uniform(180.0, 300.0)
        else:
            # Standard pacing
            return random.uniform(90.0, 150.0)

    # ==================== REAL-TIME TELEGRAM REPLY LISTENER ====================

    def setup_reply_listener(self, client: TelegramClient, bot_name: str, persona: str) -> None:
        """Register Telethon event listener on the bot client to intercept replies in real-time."""
        if not TELETHON_AVAILABLE:
            return

        @client.on(events.NewMessage)
        async def on_new_message(event):
            try:
                # 1. Group Reply Detection
                if event.is_reply:
                    reply_to_id = event.message.reply_to_msg_id
                    chat_id = event.chat_id
                    key = (chat_id, reply_to_id)

                    if key in self.tracked_messages:
                        meta = self.tracked_messages[key]
                        sent_time = meta["sent_timestamp"]
                        latency = (datetime.now() - sent_time).total_seconds()
                        sender = await event.get_sender()
                        sender_name = getattr(sender, "first_name", "Kullanıcı") or "Kullanıcı"
                        reply_text = event.message.message or ""

                        logger.info(
                            f"🎯 [REPLY DETECTED] Bot: {bot_name} | Grup: {meta.get('group_name')} | "
                            f"Gönderen: {sender_name} | Gecikme: {latency:.1f}s | Metin: {reply_text[:40]}"
                        )

                        # Save reply to optimizer
                        self.optimizer.record_reply(
                            message_id=meta["message_id"],
                            reply_text=reply_text,
                            user_id=str(event.sender_id),
                            user_name=sender_name,
                            latency_seconds=latency,
                            group_name=meta.get("group_name", ""),
                            persona=persona,
                        )

                        # Trigger auto-learning cycle
                        self.optimizer.auto_learn_and_evolve()

                # 2. Direct Message (DM) Detection
                elif event.is_private and not event.out:
                    sender = await event.get_sender()
                    sender_name = getattr(sender, "first_name", "Kullanıcı") or "Kullanıcı"
                    logger.info(f"💌 [DM RECEIVED] Bot: {bot_name} | Gönderen: {sender_name}")

            except Exception as e:
                logger.error(f"❌ Error in reply listener for {bot_name}: {e}")

    # ==================== CAMPAIGN EXECUTION ====================

    async def run_single_bot(self, bot_info: Dict[str, Any], max_messages: int = 3) -> Dict[str, Any]:
        """Execute conversation campaign for a single bot account."""
        bot_name = bot_info["name"]
        persona = bot_info["persona"]
        session_path = self._resolve_session_path(bot_info["session_aliases"])

        if not session_path:
            logger.warning(f"⚠️ Session not found for {bot_name} (aliases: {bot_info['session_aliases']})")
            return {"bot": bot_name, "status": "session_missing", "sent": 0, "replies": 0}

        if not TELETHON_AVAILABLE:
            logger.error("❌ Telethon is not installed. Run in simulation mode or pip install telethon.")
            return {"bot": bot_name, "status": "telethon_missing", "sent": 0, "replies": 0}

        client = TelegramClient(session_path, self.api_id, self.api_hash)
        self.active_clients.append(client)

        sent_count = 0
        try:
            await client.start()
            me = await client.get_me()
            logger.info(f"✅ {bot_name} (@{getattr(me, 'username', 'no_username')}) bağlandı.")

            # Attach real-time reply listener
            self.setup_reply_listener(client, bot_name, persona)

            # Discover available groups
            dialogs = await client.get_dialogs()
            groups = [
                d.entity for d in dialogs
                if hasattr(d.entity, "megagroup") and d.entity.megagroup
            ]

            logger.info(f"📊 {bot_name} için {len(groups)} megagroup bulundu.")

            # Send starter messages with smart delays
            for group in groups:
                if sent_count >= max_messages:
                    break

                group_name = getattr(group, "title", "Grup")
                if self.is_rate_limited(bot_name, group_name):
                    continue

                # Category selection
                category = self.optimizer.get_best_category_for_persona(persona)
                if self.optimizer.should_mention_arayisvips(persona, self.last_mention_times.get(persona)):
                    category = "arayisvips_soft_mention"
                    self.last_mention_times[persona] = datetime.now()

                # Get optimal conversation starter
                starter_data = self.optimizer.get_optimal_conversation_starter(category, persona, group_name)
                if not starter_data:
                    continue

                content = starter_data["content"]
                msg_id = starter_data["message_id"]

                try:
                    sent_msg = await client.send_message(group, content)
                    sent_count += 1
                    logger.info(f"💬 [{bot_name}] -> [{group_name}]: {content}")

                    # Register in tracker for inbound reply correlation
                    key = (sent_msg.chat_id, sent_msg.id)
                    self.tracked_messages[key] = {
                        "message_id": msg_id,
                        "content": content,
                        "category": category,
                        "persona": persona,
                        "group_name": group_name,
                        "sent_timestamp": datetime.now(),
                    }

                    # Record in optimizer DB
                    self.optimizer.record_conversation_sent(msg_id, content, category, persona, group_name)
                    self.optimizer.update_group_context(group_name, "medium")
                    self.update_rate_limits(bot_name, group_name)

                    # Adaptive delay
                    delay = self.get_dynamic_delay()
                    await asyncio.sleep(delay)

                except FloodWaitError as e:
                    logger.warning(f"⚠️ FloodWait on {group_name}: {e.seconds}s bekleme.")
                    await asyncio.sleep(min(e.seconds, 120))
                except (UserBannedInChannelError, ChatWriteForbiddenError):
                    logger.warning(f"🚫 Yazma yetkisi yok: {group_name}")
                    self.optimizer.record_conversation_engagement(msg_id, "ban_risk", 1)
                except Exception as e:
                    logger.error(f"❌ Mesaj gönderme hatası [{group_name}]: {e}")

            return {"bot": bot_name, "status": "completed", "sent": sent_count}

        except Exception as e:
            logger.error(f"❌ {bot_name} kampanya çalıştırma hatası: {e}")
            return {"bot": bot_name, "status": "error", "error": str(e), "sent": sent_count}

    async def run_campaign(self, max_messages_per_bot: int = 2, listen_seconds: int = 30) -> Dict[str, Any]:
        """Execute parallel conversation campaign across all configured bots."""
        logger.info("🚀 AI-POWERED CONVERSATION KAMPANYASI BAŞLATILIYOR (Phase 2)...")
        tasks = [
            self.run_single_bot(bot_info, max_messages=max_messages_per_bot)
            for bot_info in self.bot_configs
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        if listen_seconds > 0 and self.active_clients:
            logger.info(f"👂 Reply dinleme modu aktif. {listen_seconds} saniye bekleniyor...")
            await asyncio.sleep(listen_seconds)

        # Disconnect clients cleanly
        for client in self.active_clients:
            try:
                await client.disconnect()
            except Exception:
                pass
        self.active_clients.clear()

        # Run auto-learning evolution
        self.optimizer.auto_learn_and_evolve()

        # Export report
        report_path = self.optimizer.export_report_json()
        logger.info(f"✅ Kampanya tamamlandı. Rapor kaydedildi: {report_path}")

        return {
            "results": results,
            "report_path": report_path,
            "analytics": self.optimizer.get_advanced_analytics(),
        }

    # ==================== SIMULATION / DRY-RUN MODE ====================

    def simulate_campaign(self, num_starters: int = 10, simulated_reply_rate: float = 0.4) -> Dict[str, Any]:
        """
        Simulate a full campaign with mock dispatches and realistic simulated user replies.
        Used for testing, demonstration, and validating auto-learning loops.
        """
        logger.info("🧪 Simülasyon Kampanyası Başlatılıyor...")
        personas = ["yayincilara", "xxxgeisha", "babagavat"]
        groups = ["Sohbet & Muhabbet VIP", "İstanbul Gece Hayatı", "Kripto Sohbet Grubu", "Gençlik Sohbet"]

        sent_messages = []
        for i in range(num_starters):
            per = random.choice(personas)
            cat = self.optimizer.get_best_category_for_persona(per)
            grp = random.choice(groups)

            starter = self.optimizer.get_optimal_conversation_starter(cat, per, grp)
            if starter:
                msg_id = starter["message_id"]
                content = starter["content"]
                self.optimizer.record_conversation_sent(msg_id, content, cat, per, grp)
                self.optimizer.update_group_context(grp, "high")
                sent_messages.append({"message_id": msg_id, "content": content, "category": cat, "persona": per, "group": grp})

        # Simulate replies
        replies_recorded = 0
        sample_replies = [
            "Selamlar, hoş geldin aramıza! 🤗",
            "Kahvemi aldım dinleniyorum, sen ne yapıyorsun? ☕",
            "Bu grupta muhabbet hiç bitmez valla :)",
            "Bence en keyifli hobi müzik ve seyahat! 🎵",
            "Çok güzel bir gün olsun herkese ✨",
        ]

        for item in sent_messages:
            if random.random() < simulated_reply_rate:
                reply_text = random.choice(sample_replies)
                latency = random.uniform(15.0, 180.0)
                self.optimizer.record_reply(
                    message_id=item["message_id"],
                    reply_text=reply_text,
                    user_id=f"user_{random.randint(10000, 99999)}",
                    user_name=f"Kullanıcı_{random.randint(10, 99)}",
                    latency_seconds=latency,
                    group_name=item["group"],
                    persona=item["persona"],
                )
                replies_recorded += 1

        # Trigger auto-learning cycle
        evolution = self.optimizer.auto_learn_and_evolve()
        report_path = self.optimizer.export_report_json()

        return {
            "sent_count": len(sent_messages),
            "replies_count": replies_recorded,
            "evolution": evolution,
            "report_path": report_path,
            "analytics": self.optimizer.get_advanced_analytics(),
        }


# ==================== CLI ENTRYPOINT ====================

def main() -> None:
    parser = argparse.ArgumentParser(description="GAVATCore AI-Powered Conversation Launcher (Phase 2)")
    parser.add_argument("--simulate", action="store_true", help="Run campaign in simulation mode without Telegram connections")
    parser.add_argument("--report", action="store_true", help="Print advanced analytics markdown report and exit")
    parser.add_argument("--evolve", action="store_true", help="Execute an auto-learning evolution cycle")
    parser.add_argument("--listen", type=int, default=30, help="Seconds to listen for incoming replies after sending")
    parser.add_argument("--max-messages", type=int, default=2, help="Max messages per bot account")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    launcher = AIConversationLauncher()

    if args.report:
        print(launcher.optimizer.generate_advanced_markdown_report())
        return

    if args.evolve:
        res = launcher.optimizer.auto_learn_and_evolve()
        print(f"🧠 Auto-learning complete: {res}")
        return

    if args.simulate:
        res = launcher.simulate_campaign(num_starters=6, simulated_reply_rate=0.5)
        print("\n" + "=" * 60)
        print(launcher.optimizer.generate_performance_report())
        print(f"\n💾 Detaylı JSON rapor kaydedildi: {res['report_path']}")
        return

    # Real campaign execution
    asyncio.run(launcher.run_campaign(max_messages_per_bot=args.max_messages, listen_seconds=args.listen))


if __name__ == "__main__":
    main()
