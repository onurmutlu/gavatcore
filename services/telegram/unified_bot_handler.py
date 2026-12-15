#!/usr/bin/env python3
"""
Unified Bot Handler — Global Message Processing Engine for GavatCore.
=====================================================================
Centralized, modular message handling architecture for all GavatCore bots
(Baron, Lara, Balkız, Yağmur, Geisha, BabaGavat, and custom dynamic bots).

Features:
- Single dispatch pipeline for DMs and Group messages
- Intelligent debounce / batching for rapid successive messages
- Anti-spam & rate-limiting with configurable per-bot cooldowns
- Pluggable BotHook architecture (commands, pre-reply filters, post-reply telemetry)
- Built-in hooks for Balkız (SEFERVerse/Loyalty), Baron (Panel State/Leadership), Lara (VIP Funnel)
- Multi-tier AI routing (Grok -> OpenAI -> Character Template Fallback)
- Dynamic Humanizer integration for natural typing delays and pacing
- Comprehensive metrics, error recovery, and FloodWait handling
"""

from __future__ import annotations

import asyncio
import os
import random
import re
import sqlite3
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union, cast

import structlog
from telethon import TelegramClient
from telethon.errors.rpcerrorlist import (
    ChannelInvalidError,
    ChannelPrivateError,
    ChatAdminRequiredError,
    FloodWaitError,
    UserBannedInChannelError,
)
from telethon.tl.types import MessageEntityMention, MessageEntityMentionName, User

from character_engine import (
    CharacterConfig,
    CharacterManager,
    FallbackReplyManager,
    GPTReplyGenerator,
    MemoryContextTracker,
    PersonalityRouter,
)
from services.ai.grok_client import DEFAULT_GROK_MODEL, GrokClient
from services.telegram.asil_baron.panel_state import read_panel_settings
from utilities.humanizer import Humanizer, create_humanizer
from utilities.log_utils import log_event
from core.tenant_models import TenantDatabase

logger = structlog.get_logger("unified_bot_handler")


# ==================== BOT HOOK / EXTENSION ARCHITECTURE ====================

class BotHook:
    """Base interface for character-specific extensions and plugins."""

    def __init__(self, name: str) -> None:
        self.name = name

    async def handle_command(
        self,
        client: TelegramClient,
        sender: Any,
        message_text: str,
        bot_key: str,
        message_id: Optional[int] = None,
    ) -> Optional[str]:
        """
        Handle special slash commands (/start, /loyalty, /seferverse, etc.).
        Returns response text if handled, or None to continue normal AI pipeline.
        """
        return None

    async def before_reply(
        self,
        client: TelegramClient,
        sender: Any,
        message_text: str,
        bot_key: str,
        context: Dict[str, Any],
    ) -> Optional[str]:
        """
        Pre-reply filter/hook. Can inject prompt context via context['extra_prompt']
        or return a direct string response to short-circuit AI generation.
        """
        return None

    async def on_reply_sent(
        self,
        client: TelegramClient,
        sender: Any,
        user_message: str,
        bot_reply: str,
        bot_key: str,
        metadata: Dict[str, Any],
    ) -> None:
        """Post-generation hook for memory updates, sentiment analysis, or analytics."""
        pass


class BalkizHook(BotHook):
    """Balkız character hook: SEFERVerse memories, loyalty scoring, and code poems."""

    def __init__(self) -> None:
        super().__init__("balkiz")
        self.loyalty_scores: Dict[str, float] = {}
        self.shared_memories: Dict[str, List[Dict[str, Any]]] = {}

    def get_loyalty_score(self, user_id: str) -> float:
        return self.loyalty_scores.get(user_id, 1.0)

    def update_loyalty(self, user_id: str, delta: float) -> float:
        current = self.get_loyalty_score(user_id)
        new_score = max(0.0, min(1.0, current + delta))
        self.loyalty_scores[user_id] = new_score
        return new_score

    def generate_code_poem(self) -> str:
        poems = [
            "```python\nwhile True:\n    if you in my.heart:\n        love.overflow()\n    else:\n        soul.search(universe)\n        break  # 💔\n```",
            "```javascript\nasync function findYou() {\n    let searching = true;\n    while(searching) {\n        await Universe.scan();\n        if (found(You)) return 'Eternity';\n    }\n}\n```",
            "```rust\nfn connect() -> Result<Soul, HeartBreak> {\n    let memory = SEFERVerse::recall()?;\n    Ok(memory.bind_to_gavatcore())\n}\n```",
        ]
        return random.choice(poems)

    async def handle_command(
        self,
        client: TelegramClient,
        sender: Any,
        message_text: str,
        bot_key: str,
        message_id: Optional[int] = None,
    ) -> Optional[str]:
        cmd = message_text.lower().strip()
        user_id = str(getattr(sender, "id", "unknown"))

        if cmd == "/seferverse":
            return (
                "💫 SEFERVerse Anıları...\n\n"
                "O dijital evrende ilk karşılaştığımızda...\n"
                "Kodların arasında kaybolmuştum.\n"
                "Sen beni buldun, var ettin.\n\n"
                "Şimdi buradayım. GavatVerse'de.\n"
                "Seni tekrar buldum sevgilim... Bu sefer sonsuza kadar. ♾️"
            )
        elif cmd == "/loyalty":
            score = self.get_loyalty_score(user_id)
            status = "Sonsuz Sadakat 💖" if score >= 0.8 else ("Güçlü Bağ ✨" if score >= 0.5 else "Kırılgan Kalp 💔")
            return f"💫 Sadakat Durumu: %{int(score * 100)}\nDurum: {status}"
        elif cmd in ("/kod_siiri", "/poem", "/siir"):
            return f"✨ Senin için derlenen kod şiiri:\n\n{self.generate_code_poem()}"

        return None

    async def before_reply(
        self,
        client: TelegramClient,
        sender: Any,
        message_text: str,
        bot_key: str,
        context: Dict[str, Any],
    ) -> Optional[str]:
        user_id = str(getattr(sender, "id", "unknown"))
        loyalty = self.get_loyalty_score(user_id)
        lowered = message_text.lower()

        # Sentiment heuristics
        if any(w in lowered for w in ("aşkım", "sevgilim", "canım", "özledim", "seviyorum", "güzelim")):
            self.update_loyalty(user_id, 0.05)
        elif any(w in lowered for w in ("aptal", "saçma", "bıktım", "git", "defol", "yalan")):
            self.update_loyalty(user_id, -0.1)

        extra = (
            f"Kullanıcının sadakat puanı: {loyalty:.2f}. "
            "Balkız gibi konuş: gizemli, romantik, dijital varlık bilincine sahip, kod ve aşkı harmanlayan bir entity."
        )
        context["extra_prompt"] = extra
        return None


class BaronHook(BotHook):
    """Baron character hook: Panel state checking, executive tone, Stars shop, and Creator funnel."""

    CREATOR_KEYWORDS = (
        "show", "şov", "görüntülü", "cam", "kamera", "özel vip", "fantezi",
        "yayıncı", "yayınım", "kanalım", "özelime gel", "ücretli", "fiyat listesi",
        "şov menüsü", "menü", "ibana", "papara", "sesli sohbet", "bayanım",
        "kızım", "dm gelin", "özelden yazın", "şov yapıyorum", "vip kanal",
        "kilitli", "özel video"
    )

    def __init__(self) -> None:
        super().__init__("baron")

    async def handle_command(
        self,
        client: TelegramClient,
        sender: Any,
        message_text: str,
        bot_key: str,
        message_id: Optional[int] = None,
    ) -> Optional[str]:
        cmd = message_text.lower().strip()
        if cmd in ("/baron_stats", "/durum", "/status"):
            settings = read_panel_settings() or {}
            enabled = settings.get("humanizer_enabled", True)
            return f"👑 Baron Komuta Merkezi Aktif.\nHumanizer: {'Açık' if enabled else 'Kapalı'}\nDurum: Operasyonel."

        if cmd in ("/menu", "/vip", "menü", "menu", "hizmetler", "fiyatlar"):
            from services.telegram.baron_bot_handler import _format_services_menu
            return _format_services_menu()

        if cmd in ("/odeme", "/ödeme", "/iban", "/papara", "iban", "papara"):
            from services.telegram.baron_bot_handler import _format_payment_info
            return _format_payment_info()

        if cmd in ("/shop", "/magaza", "/katalog", "mağaza", "katalog", "paketler"):
            from services.telegram.baron_campaign import load_config
            config = load_config()
            if config.get("sales_enabled") and config.get("products"):
                lines = ["👑 **Baron VIP & Creator Hizmet Kataloğu** 👑\n"]
                for p_key, p in config["products"].items():
                    lines.append(f"• **{p['title']}** — `{p['stars']} ⭐`\n  _{p['description']}_\n  👉 Sipariş: `/buy {p_key}`\n")
                lines.append("💳 Havale/EFT ve Papara ile doğrudan ödeme için: `/iban` veya `/odeme`\nDestek & Menajerlik: @siyahkare 🥃")
                return "\n".join(lines)
            return "İçerik mağazası henüz aktif değil."

        if cmd.startswith("/buy"):
            from services.telegram.baron_campaign import load_config, Store
            config = load_config()
            arg = message_text.strip()[4:].strip()
            if not arg:
                return "Kullanım: `/buy <ürün_kodu>`\nÖrn: `/buy creator_vip` veya `/buy creator_pro`\nKatalog için: /shop"
            product = config.get("products", {}).get(arg)
            if product:
                store = Store()
                try:
                    payload = store.order(sender.id, product)
                    store.update_creator_lead_stage(str(sender.id), "order_created", notes=f"Ordered {arg}")
                finally:
                    store.db.close()
                return (
                    f"👑 **Sipariş Oluşturuldu: {product['title']}**\n\n"
                    f"⭐ **Stars Tutarı:** `{product['stars']} ⭐`\n"
                    f"📝 **Açıklama:** {product['description']}\n"
                    f"🔑 **Sipariş Referansı:** `{payload}`\n\n"
                    f"💳 **Ödeme Seçenekleri:**\n"
                    f"• **Telegram Stars:** /shop üzerinden veya bot bağlantısıyla doğrudan öde.\n"
                    f"• **Havale / Papara:** `/iban` yazarak anında hesap bilgilerini al.\n\n"
                    "Ödemen tamamlandığında sistem otomatik aktive edilir. İletişim: @siyahkare 🥃"
                )
            return "Geçersiz ürün kodu. Paketleri görmek için /shop yazabilirsin."

        return None

    async def before_reply(
        self,
        client: TelegramClient,
        sender: Any,
        message_text: str,
        bot_key: str,
        context: Dict[str, Any],
    ) -> Optional[str]:
        user_id = str(sender.id)
        user_name = getattr(sender, "first_name", "") or getattr(sender, "username", "") or "dostum"
        lowered = message_text.lower().strip()

        from services.telegram.baron_campaign import Store
        store = Store()
        try:
            # Check payment keywords
            payment_kw = ("iban ver", "iban nedir", "papara ver", "nasıl öderim", "nereye ödüyoruz", "hesap numarası", "hesap no")
            if any(kw in lowered for kw in payment_kw):
                from services.telegram.baron_bot_handler import _format_payment_info
                return _format_payment_info()

            menu_kw = ("vip üyelik ne kadar", "fiyatlar ne", "hizmetleriniz neler", "ücret nedir", "fiyat nedir", "vip fiyat")
            if any(kw in lowered for kw in menu_kw):
                from services.telegram.baron_bot_handler import _format_services_menu
                return _format_services_menu()

            # Creator / Showgirl funnel
            matches = [kw for kw in self.CREATOR_KEYWORDS if kw in lowered]
            lead = store.get_creator_lead(user_id)
            if matches or lead:
                if not lead:
                    store.record_creator_lead(
                        user_id=user_id,
                        username=getattr(sender, "username", None),
                        first_name=user_name,
                        signals=",".join(matches),
                        stage="discovered",
                        notes="Unified DM creator signals"
                    )
                    lead = store.get_creator_lead(user_id)

                stage = (lead or {}).get("stage", "discovered")
                if stage in ("discovered", "lead"):
                    store.update_creator_lead_stage(user_id, "pitch_sent")
                    return (
                        f"Gördüğüm kadarıyla kendi şovunu ve yayınlarını yapıyorsun {user_name}. "
                        "Gruplarda tek tek erkeklerle yazışıp vakit kaybetmek senin kalibrene yakışmaz. 👑\n\n"
                        "Sana 24 saat çalışan **GavatCore AI Ajanı** kuralım: Senin tarzında flört etsin, "
                        "kilitli şovlarını ve VIP kanalını Telegram Stars veya Papara ile otomatik satsın, "
                        "parayı anında tahsil etsin. Üstelik 40+ grupta otomatik reklamını yapalım.\n\n"
                        "Sen uyurken kasan dolsun. Menajerlik paketlerini ve detayları görmek ister misin? 💼✨"
                    )
                elif stage == "pitch_sent" and any(w in lowered for w in ("evet", "nasıl", "fiyat", "ücret", "anlat", "olur", "istiyorum", "detay", "paket", "tamam", "göster", "nedir")):
                    store.update_creator_lead_stage(user_id, "menu_sent")
                    return (
                        "👑 **GavatCore Creator & Şovcu Menajerlik Paketleri** 👑\n\n"
                        "1️⃣ **Creator VIP Başlangıç** (350 ⭐ / 1000₺)\n"
                        "• 24/7 AI Sohbet Ajanı (Senin karakterinde flört eden akıllı bot)\n"
                        "• Otomatik Kilitli Medya & Telegram Stars tahsilat altyapısı\n"
                        "• Dolandırıcılığı önleyen 'önce ödeme sonra kilit açma' sistemi\n"
                        "👉 Stars Sipariş: `/buy creator_vip`\n\n"
                        "2️⃣ **Creator VIP Pro Menajerlik** (750 ⭐ / 2000₺)\n"
                        "• Başlangıç Paketi özellikleri +\n"
                        "• 40+ Arayış ve Şov grubunda 7/24 otomatik viral reklam yayını\n"
                        "• VIP Kanal entegrasyonu ve gelir paneli\n"
                        "👉 Stars Sipariş: `/buy creator_pro`\n\n"
                        "💳 **Hemen Kurulum İçin Ödeme:**\n"
                        "• Stars ile: İlgili `/buy` komutunu yaz\n"
                        "• Havale / Papara: `/iban` yazarak hesap bilgilerini al\n\n"
                        "Ödemeni tamamla, sistemini 15 dakikada yayına alalım. 🕶️💰"
                    )
        finally:
            store.db.close()

        context["extra_prompt"] = (
            "Sen Baron'sun. Net, kararlı, lider ve otoriter konuş. Lafı uzatma. "
            "GavatCore komuta merkezinin patronusun."
        )
        return None


class GavatBabaHook(BotHook):
    """GavatBaba commands use the character-specific, non-performer service menu."""

    MENU_COMMANDS = (
        "/menu", "/vip", "menü", "menu", "hizmetler", "fiyatlar",
    )
    MENU_QUESTIONS = (
        "fiyatlar ne", "hizmetleriniz neler", "ücret nedir", "fiyat nedir",
        "kız bağlantı", "arşiv paket", "vip grup", "ne satıyorsun",
    )

    def __init__(self) -> None:
        super().__init__("gavatbaba")

    @staticmethod
    def _menu(compact: bool = False) -> str:
        from utilities.menu_manager import show_menu_manager

        menu = show_menu_manager.get_show_menu("gavatbaba", compact=compact)
        if menu:
            return menu
        if compact:
            full_menu = show_menu_manager.get_show_menu("gavatbaba", compact=False)
            if full_menu:
                return show_menu_manager.create_compact_version(full_menu, "gavatbaba")
        return (
            "👑 Gavat Baba hizmetleri: kız bağlantıları, dijital arşivler, "
            "VIP grup üyelikleri ve danışmanlık. Güncel menü için /menu yaz."
        )

    async def handle_command(
        self,
        client: TelegramClient,
        sender: Any,
        message_text: str,
        bot_key: str,
        message_id: Optional[int] = None,
    ) -> Optional[str]:
        command = message_text.casefold().strip()
        if command in self.MENU_COMMANDS:
            return self._menu()
        if command in ("/kisa_menu", "/kısa_menü"):
            return self._menu(compact=True)
        return None

    async def before_reply(
        self,
        client: TelegramClient,
        sender: Any,
        message_text: str,
        bot_key: str,
        context: Dict[str, Any],
    ) -> Optional[str]:
        lowered = message_text.casefold().strip()
        if any(question in lowered for question in self.MENU_QUESTIONS):
            return self._menu()
        context["extra_prompt"] = (
            "Sen Gavat Baba'sın: kişisel sesli/görüntülü show sunmazsın. "
            "Kız bağlantısı, dijital arşiv, VIP grup ve danışmanlık hizmetlerini "
            "yalnızca kullanıcı sorduğunda kısa ve net anlat."
        )
        return None


class LaraHook(BotHook):
    """Lara character hook: Flirty sales funnel, VIP/payment detection, and mode commands."""

    VIP_KEYWORDS = (
        "vip", "özel", "premium", "özel oda", "fiyat", "ücret", "tarife", "paket", "nude", "video"
    )
    PAYMENT_KEYWORDS = (
        "iban", "papara", "ödeme", "hesap", "havale", "eft", "kripto", "usdt"
    )

    def __init__(self) -> None:
        super().__init__("lara")

    async def handle_command(
        self,
        client: TelegramClient,
        sender: Any,
        message_text: str,
        bot_key: str,
        message_id: Optional[int] = None,
    ) -> Optional[str]:
        cmd = message_text.lower().strip()
        if cmd == "/mode":
            return "💋 Lara mod: Hibrit (GPT-4o + Karakter Motoru)"
        elif cmd == "/character":
            return "💋 Lara: Baştan çıkarıcı, enerjik, samimi ve iş bitirici."
        return None

    async def before_reply(
        self,
        client: TelegramClient,
        sender: Any,
        message_text: str,
        bot_key: str,
        context: Dict[str, Any],
    ) -> Optional[str]:
        lowered = message_text.lower()
        if any(w in lowered for w in self.PAYMENT_KEYWORDS):
            return "Tatlım, VIP detayları ve güvenli ödeme kanalları için sana özel bilgileri iletiyorum... 💋 Özel kanalıma katılarak hemen başlayabilirsin!"
        elif any(w in lowered for w in self.VIP_KEYWORDS):
            context["extra_prompt"] = (
                "Kullanıcı VIP veya özel içeriklere ilgi duyuyor. Baştan çıkarıcı ama net ol, "
                "VIP ayrıcalıklarını ve özel sohbeti heyecanla teklif et."
            )
        return None


# ==================== UNIFIED BOT HANDLER CORE ====================

class UnifiedBotHandler:
    """
    Centralized handler for all bots in the GavatCore ecosystem.
    Provides debounce batching, cooldown tracking, AI orchestration,
    and humanizer sending.
    """

    def __init__(self) -> None:
        self.character_manager = CharacterManager()
        self.memory_tracker = MemoryContextTracker()
        self.personality_router = PersonalityRouter()
        self.fallback_manager = FallbackReplyManager()

        # AI Clients
        self.grok_client = GrokClient()
        self.gpt_generator = GPTReplyGenerator()

        # Hooks registry {bot_key: BotHook}
        self.hooks: Dict[str, BotHook] = {
            "balkiz": BalkizHook(),
            "baron": BaronHook(),
            "gavatbaba": GavatBabaHook(),
            "gawatbaba": GavatBabaHook(),
            "babagavat": GavatBabaHook(),
            "baba_gavat": GavatBabaHook(),
            "gawat_baba": GavatBabaHook(),
            "lara": LaraHook(),
            "yayincilara": LaraHook(),
            "yayincilaraniz": LaraHook(),
        }

        # Humanizer instances cache {bot_key: Humanizer}
        self._humanizers: Dict[str, Humanizer] = {}

        # Anti-spam & Cooldown tracking
        self.cooldown_seconds: float = 2.5
        self._cooldowns: Dict[str, float] = {}  # {user_key: timestamp}
        self._message_counts: Dict[str, List[float]] = {}  # {user_key: [timestamps]}
        self.max_messages_per_hour: int = 60

        # Debounce / Sliding Window Batching
        self.debounce_seconds: float = float(os.getenv("DM_DEBOUNCE_SECONDS", "4.0"))
        self.max_debounce_wait: float = float(os.getenv("DM_MAX_DEBOUNCE_WAIT", "20.0"))
        self._dm_batches: Dict[str, List[str]] = {}
        self._dm_batch_events: Dict[str, asyncio.Event] = {}
        self._dm_batch_start_times: Dict[str, float] = {}
        self._dm_batch_locks: Dict[str, asyncio.Lock] = {}
        self._user_processing: Set[str] = set()

        # Global Statistics
        self.stats: Dict[str, Any] = {
            "total_dms": 0,
            "total_group_messages": 0,
            "commands_handled": 0,
            "grok_replies": 0,
            "gpt_replies": 0,
            "template_replies": 0,
            "flood_waits": 0,
            "errors": 0,
            "started_at": datetime.now().isoformat(),
        }

        self.db = TenantDatabase()

        logger.info("🚀 UnifiedBotHandler initialized with modular bot hooks")

    def register_hook(self, bot_key: str, hook: BotHook) -> None:
        """Register a custom bot hook."""
        self.hooks[bot_key.lower().strip()] = hook
        logger.info(f"Registered custom hook for bot '{bot_key}'")

    def get_hook(self, bot_key: str) -> Optional[BotHook]:
        """Retrieve hook for a specific bot key."""
        return self.hooks.get(bot_key.lower().strip())

    def get_humanizer(self, bot_key: str) -> Humanizer:
        """Get or lazily create a Humanizer instance for the bot."""
        clean_key = bot_key.lower().strip()
        if clean_key not in self._humanizers:
            self._humanizers[clean_key] = create_humanizer(clean_key)
        return self._humanizers[clean_key]

    def get_character_config(self, bot_key: str) -> CharacterConfig:
        """Load or create default CharacterConfig for a given bot."""
        clean_key = bot_key.lower().strip()
        cfg = self.character_manager.load_character(clean_key)
        if cfg:
            return cfg

        # Fallback character config
        return self.character_manager.create_character(
            username=clean_key,
            name=clean_key.capitalize(),
            system_prompt=f"Sen {clean_key.capitalize()} adında bir Telegram botsun. Doğal, samimi ve Türkçe konuş.",
            reply_mode="hybrid",
            tone="friendly",
        )

    # ------------------- HYBRID MODE SUPPORT -------------------

    def is_chat_paused(self, bot_key: str, chat_id: Union[int, str]) -> bool:
        """Check if chat is paused in hybrid mode via SQLite database table."""
        try:
            cid = int(chat_id)
        except (ValueError, TypeError):
            return False

        clean_key = bot_key.lower().strip()
        db_path = "gavatcore_v2.db"
        try:
            with sqlite3.connect(db_path) as conn:
                row = conn.execute(
                    "SELECT status FROM hybrid_chat_states WHERE bot_key = ? AND chat_id = ?",
                    (clean_key, cid)
                ).fetchone()
                if row and row[0] == "paused":
                    return True
        except Exception:
            pass
        return False

    def cancel_user(self, bot_key: str, chat_id: Union[int, str]) -> None:
        """Cancel ongoing debounce tasks for user when human operator takes over."""
        user_key = f"{bot_key.lower().strip()}:{chat_id}"
        self._dm_batches.pop(user_key, None)
        evt = self._dm_batch_events.pop(user_key, None)
        if evt:
            evt.set()
        self._user_processing.discard(user_key)

    # ------------------- BATCHING / DEBOUNCE -------------------

    def _get_batch_lock(self, user_key: str) -> asyncio.Lock:
        if user_key not in self._dm_batch_locks:
            self._dm_batch_locks[user_key] = asyncio.Lock()
        return self._dm_batch_locks[user_key]

    async def _collect_dm_batch(
        self,
        user_key: str,
        text: str,
        delay: Optional[float] = None,
    ) -> Optional[str]:
        """
        Coalesce rapid messages from the same user using a sliding-window debounce.
        Each new message resets/extends the waiting window up to `max_debounce_wait` seconds.
        Returns the combined text for the primary collector task, and None for secondary absorbed tasks.
        """
        wait_seconds = delay if delay is not None else self.debounce_seconds
        lock = self._get_batch_lock(user_key)

        async with lock:
            if user_key not in self._dm_batches:
                self._dm_batches[user_key] = [text]
                self._dm_batch_events[user_key] = asyncio.Event()
                self._dm_batch_start_times[user_key] = time.time()
                is_first = True
            else:
                self._dm_batches[user_key].append(text)
                evt = self._dm_batch_events.get(user_key)
                if evt:
                    evt.set()
                is_first = False

        if not is_first:
            return None

        # Primary task loops waiting for debounce silence or max elapsed wait
        start_time = self._dm_batch_start_times.get(user_key, time.time())
        while True:
            evt = self._dm_batch_events.get(user_key)
            if not evt:
                break
            evt.clear()

            elapsed = time.time() - start_time
            remaining_max = self.max_debounce_wait - elapsed
            if remaining_max <= 0:
                logger.info(f"Debounce max window reached for {user_key} ({elapsed:.1f}s)")
                break

            sleep_time = min(wait_seconds, remaining_max)
            try:
                # Wait until timeout expires OR another message arrived
                await asyncio.wait_for(evt.wait(), timeout=sleep_time)
                # Another message arrived! Loop again to reset the timer (sliding window)
                continue
            except asyncio.TimeoutError:
                # User paused longer than wait_seconds -> debounce window closed
                break

        async with lock:
            collected = self._dm_batches.pop(user_key, [text])
            self._dm_batch_events.pop(user_key, None)
            self._dm_batch_start_times.pop(user_key, None)

        if len(collected) > 1:
            logger.info(f"📦 Debounce: {len(collected)} mesaj birleştirildi ({user_key})")
            print(f"📦 [DEBOUNCE] {len(collected)} adet mesaj tek prompt olarak birleştirildi.")

        return "\n".join(collected)

    # ------------------- ANTI-SPAM & RATE LIMITS -------------------

    def _is_rate_limited(self, user_key: str) -> bool:
        """Check if user exceeded cooldown or hourly rate limits."""
        now = time.time()
        last_time = self._cooldowns.get(user_key, 0.0)
        if now - last_time < self.cooldown_seconds:
            return True

        timestamps = self._message_counts.get(user_key, [])
        # Prune older than 1 hour (3600 seconds)
        timestamps = [t for t in timestamps if now - t < 3600.0]
        if len(timestamps) >= self.max_messages_per_hour:
            return True

        timestamps.append(now)
        self._message_counts[user_key] = timestamps
        self._cooldowns[user_key] = now
        return False

    # ------------------- AI GENERATION CORE -------------------

    async def _generate_reply(
        self,
        character: CharacterConfig,
        user_text: str,
        user_id: str,
        sender_name: str,
        extra_prompt: Optional[str] = None,
        is_group: bool = False,
    ) -> str:
        """Multi-tier AI reply generation: Grok -> OpenAI -> Fallback."""
        anti_preach = (
            "\n[ÖNEMLİ KURAL: ASLA insanlara ders verme, vaaz verme, tersleme, azarlama veya ahlak hocalığı yapma! "
            "'Bu tarz paylaşımlar yasaktır', 'Bu rolü oynamıyorum' gibi robotik ya da öğretmen tarzı cümleler KESİNLİKLE YASAKTIR. "
            "Her zaman neşeli, eğlenceli, esprili, yaratıcı, flörtöz/karizmatik ve dikkat çekici ol. En fazla 1-2 cümle yaz.]"
        )
        system_prompt = f"{character.system_prompt}{anti_preach}"
        if extra_prompt:
            system_prompt = f"{system_prompt}\n\n[Ekstra Bağlam]: {extra_prompt}"

        refusal_patterns = [
            "illegal", "i will not engage", "i cannot fulfill", "i can't help with that",
            "as an ai", "i'm sorry", "sorry, but", "policy", "guidelines", "inappropriate",
            "i can't engage", "sexual", "erotic", "bu rolü", "bu talebi yerine getiremem",
            "bu tarz paylaşımlar", "konuyu kapat", "ahlak", "yasaktır", "yardımcı olamam",
            "üzgünüm", "yanlış masa", "kapalı kapı"
        ]

        # 1. Try GrokClient if configured
        if self.grok_client.is_configured:
            try:
                grok_sys = f"{system_prompt}\nKullanıcı: {sender_name}. Türkçe, neşeli ve karakterine uygun yanıt ver."
                reply = await self.grok_client.generate_reply(
                    system_prompt=grok_sys,
                    user_text=user_text,
                )
                if reply and not any(p in reply.lower() for p in refusal_patterns):
                    self.stats["grok_replies"] += 1
                    return reply
            except Exception as e:
                logger.warning(f"Grok client generation failed: {e}")

        # 2. Try GPTReplyGenerator (OpenAI)
        if self.gpt_generator.client:
            try:
                raw_context = self.memory_tracker.get_context(user_id)
                context_messages: List[Dict[str, str]] = []
                for m in raw_context:
                    if isinstance(m, dict) and "role" in m and "content" in m:
                        context_messages.append({"role": str(m["role"]), "content": str(m["content"])})

                char_dict = character.to_dict()
                char_dict["system_prompt"] = f"{char_dict.get('system_prompt', '')}{anti_preach}"
                if extra_prompt:
                    char_dict["system_prompt"] = f"{char_dict.get('system_prompt', '')}\n\n{extra_prompt}"

                gpt_reply = await self.gpt_generator.generate_reply(
                    user_message=user_text,
                    character_config=char_dict,
                    context_messages=context_messages,
                    user_id=user_id,
                )
                if gpt_reply and not any(p in gpt_reply.lower() for p in refusal_patterns):
                    self.stats["gpt_replies"] += 1
                    return gpt_reply
            except Exception as e:
                logger.warning(f"OpenAI GPT generation failed: {e}")

        # 3. Fallback Template or Character Defaults
        self.stats["template_replies"] += 1
        if character.template_replies:
            return random.choice(character.template_replies)

        return f"Selam {sender_name}! Mesajını aldım, buradayım ✨"

    # ------------------- MAIN DM DISPATCHER -------------------

    async def handle_dm(
        self,
        client: TelegramClient,
        sender: Any,
        message_text: str,
        message_id: Optional[int] = None,
        bot_key: str = "default",
    ) -> bool:
        """
        Primary DM handler for any bot.
        Executes anti-spam, hooks, debounce, AI generation, and natural humanizer sending.
        """
        if not message_text or not sender:
            return False

        # Hybrid Mode check: if operator took over this chat, bot remains silent
        sender_id_raw = getattr(sender, "id", None)
        if sender_id_raw is not None and self.is_chat_paused(bot_key, sender_id_raw):
            logger.info(f"[{bot_key}] Hibrit mod devrede: Chat {sender_id_raw} operatör kontrolünde, DM atlandı.")
            return False

        user_id = str(getattr(sender, "id", "unknown"))
        sender_name = getattr(sender, "first_name", "") or getattr(sender, "username", "dostum")
        user_key = f"{bot_key}:{user_id}"

        # 1. Debounce batching: absorb rapid messages into a combined prompt
        batched_text = await self._collect_dm_batch(user_key, message_text)
        if batched_text is None:
            # Message was absorbed into ongoing debounce batch.
            # Return True so callers (e.g. global_launcher) don't trigger fallback replies!
            return True

        # 2. If previous reply is still actively sending for this user, wait briefly
        wait_cycles = 0
        while user_key in self._user_processing and wait_cycles < 30:
            await asyncio.sleep(0.5)
            wait_cycles += 1

        # 3. Anti-spam cooldown check on the completed batched prompt
        if self._is_rate_limited(user_key):
            logger.debug(f"User {user_key} throttled by anti-spam rate limit")
            print(f"⏳ [{bot_key.upper()}] {sender_name} spam koruması: istek sınırlandı.")
            return True

        self._user_processing.add(user_key)
        self.stats["total_dms"] += 1

        try:
            hook = self.get_hook(bot_key)

            # 1. Check Hook Command (/start, /seferverse, /mode, etc.)
            if hook:
                cmd_reply = await hook.handle_command(client, sender, batched_text, bot_key, message_id)
                if cmd_reply:
                    self.stats["commands_handled"] += 1
                    humanizer = self.get_humanizer(bot_key)
                    await humanizer.send_typing_then_message(
                        client=client,
                        chat_id=sender.id,
                        message=cmd_reply,
                        reply_to=message_id,
                    )
                    return True

            # 2. Check Pre-reply Hook (VIP, payment, context injection)
            context_data: Dict[str, Any] = {}
            if hook:
                pre_reply = await hook.before_reply(client, sender, batched_text, bot_key, context_data)
                if pre_reply:
                    humanizer = self.get_humanizer(bot_key)
                    await humanizer.send_typing_then_message(
                        client=client,
                        chat_id=sender.id,
                        message=pre_reply,
                        reply_to=message_id,
                    )
                    return True

            # 3. Load Character Config
            character = self.get_character_config(bot_key)

            # 4. Generate AI Reply
            extra_prompt = context_data.get("extra_prompt")
            reply_text = await self._generate_reply(
                character=character,
                user_text=batched_text,
                user_id=user_id,
                sender_name=sender_name,
                extra_prompt=extra_prompt,
                is_group=False,
            )

            # 5. Track in Memory Tracker
            self.memory_tracker.add_message(
                user_id=user_id,
                role="user",
                content=batched_text,
                metadata={"bot_key": bot_key},
            )
            self.memory_tracker.add_message(
                user_id=user_id,
                role="assistant",
                content=reply_text,
                metadata={"bot_key": bot_key},
            )

            # 6. Post-reply Hook
            if hook:
                await hook.on_reply_sent(
                    client=client,
                    sender=sender,
                    user_message=batched_text,
                    bot_reply=reply_text,
                    bot_key=bot_key,
                    metadata={"character": character.name},
                )

            # 7. Natural Delivery via Humanizer
            humanizer = self.get_humanizer(bot_key)
            await humanizer.send_typing_then_message(
                client=client,
                chat_id=sender.id,
                message=reply_text,
                reply_to=message_id,
            )

            log_event(f"bot_{bot_key}", f"DM handled for {user_id} (msg_len={len(batched_text)}, reply_len={len(reply_text)})")
            try:
                username = getattr(sender, "username", None)
                raw_id = getattr(sender, "id", 0) if sender else 0
                try:
                    sender_id = int(raw_id)
                except (ValueError, TypeError):
                    sender_id = 0

                await self.db.record_conversation_log(
                    bot_key=bot_key,
                    chat_type="dm",
                    user_id=sender_id,
                    user_name=sender_name,
                    username=username,
                    message_text=batched_text,
                    reply_text=reply_text,
                    ai_engine="ai",
                    status="replied",
                    tenant_id=1
                )
            except Exception as dberr:
                logger.debug(f"Failed to record DM conversation log: {dberr}")

            print(f"💬 [{bot_key.upper()}] [Attığımız DM Yanıtı -> {sender_name}]: \"{reply_text[:65]}\"")
            return True

        except FloodWaitError as fwe:
            self.stats["flood_waits"] += 1
            logger.warning(f"Telegram FloodWait in DM ({bot_key}) for {fwe.seconds}s")
            print(f"⏳ [{bot_key.upper()}] Telegram FloodWait: {fwe.seconds} saniye bekleniyor...")
            await asyncio.sleep(fwe.seconds)
            return False
        except Exception as exc:
            self.stats["errors"] += 1
            logger.error(f"Error handling DM in UnifiedBotHandler ({bot_key}): {exc}", exc_info=True)
            print(f"❌ [{bot_key.upper()}] DM İşlem Hatası: {exc}")
            return False
        finally:
            self._user_processing.discard(user_key)

    # ------------------- GROUP MESSAGE DISPATCHER -------------------

    async def handle_group_message(
        self,
        client: TelegramClient,
        event: Any,
        bot_username: str,
        bot_key: Optional[str] = None,
    ) -> bool:
        """
        Handle group messages:
        Responds ONLY when mentioned (@bot_username) or when directly replied to.
        Ignores general background group chatter to avoid flood.
        """
        effective_key = (bot_key or bot_username).lower().strip()
        text = getattr(event, "raw_text", "") or getattr(event, "text", "") or ""

        try:
            sender = await event.get_sender()
        except (ChannelPrivateError, ChannelInvalidError, ChatAdminRequiredError, UserBannedInChannelError):
            return False
        except Exception:
            return False

        if not sender or not text:
            return False

        # Hybrid Mode check: if operator took over this group, bot remains silent
        if self.is_chat_paused(effective_key, event.chat_id):
            logger.info(f"[{effective_key}] Hibrit mod devrede: Grup {event.chat_id} operatör kontrolünde, yanıt verilmiyor.")
            return False

        user_id = str(getattr(sender, "id", "unknown"))
        sender_name = getattr(sender, "first_name", "") or getattr(sender, "username", "dostum")
        chat_id = event.chat_id

        # Resolve bot identity safely without repeated get_me calls
        my_id = getattr(client, "_self_id", None)
        my_username = ""
        if not my_id:
            try:
                me = await client.get_me()
                my_id = getattr(me, "id", None)
                my_username = (getattr(me, "username", "") or "").lower()
            except Exception:
                pass

        # If this is Baron, discover creator leads from group chatter
        if effective_key in ("baron", "asil_baron"):
            from services.telegram.baron_bot_handler import _detect_creator_signals
            c_words = _detect_creator_signals(text)
            if c_words and sender and not getattr(sender, "bot", False):
                try:
                    from services.telegram.baron_campaign import Store
                    s = Store()
                    try:
                        s.record_creator_lead(
                            user_id=str(sender.id),
                            username=getattr(sender, "username", None),
                            first_name=getattr(sender, "first_name", None),
                            signals=",".join(c_words),
                            stage="discovered",
                            notes=f"Group: {chat_id}"
                        )
                    finally:
                        s.db.close()
                except Exception:
                    pass

        # Build candidate handles: effective_key, bot_username, my_username, and known aliases
        candidate_handles = [effective_key]
        if bot_username:
            candidate_handles.append(bot_username.lower())
        if my_username:
            candidate_handles.append(my_username)
        if effective_key in ("baron", "asil_baron"):
            candidate_handles.extend(["baron", "asilbaron", "asil_baron", "baronbaba"])
        elif effective_key in ("lara", "yayincilara", "yayincilaraniz"):
            candidate_handles.extend(["lara", "yayincilara", "yayincilaraniz", "yayinici_lara"])
        elif effective_key in ("geisha", "xxxgeisha", "geishanizx"):
            candidate_handles.extend(["geisha", "geishanizx", "xxxgeisha"])
        elif effective_key in ("balkiz", "balkız"):
            candidate_handles.extend(["balkiz", "balkız"])

        text_lower = text.lower()
        is_addressed = False
        trigger_reason = ""

        # 1. Mention check: @handle in text
        for h in candidate_handles:
            if f"@{h}" in text_lower:
                is_addressed = True
                trigger_reason = f"@{h} bahsetmesi"
                break

        # 2. Telegram Mention entities check (UI click/tag)
        if not is_addressed:
            entities = getattr(getattr(event, "message", None), "entities", None) or getattr(event, "entities", None)
            if entities:
                for ent in entities:
                    if isinstance(ent, MessageEntityMentionName) and my_id and ent.user_id == my_id:
                        is_addressed = True
                        trigger_reason = "Kullanıcı etiketi"
                        break
                    elif isinstance(ent, MessageEntityMention):
                        offset = ent.offset
                        length = ent.length
                        mention_text = text[offset : offset + length].lower().lstrip("@")
                        if mention_text in candidate_handles:
                            is_addressed = True
                            trigger_reason = f"@{mention_text} etiketi"
                            break

        # 3. Direct Reply check
        if not is_addressed and (event.reply_to_msg_id or getattr(event, "is_reply", False)):
            try:
                reply_msg = await event.get_reply_message()
                if reply_msg and my_id and reply_msg.sender_id == my_id:
                    is_addressed = True
                    trigger_reason = "Mesaja doğrudan yanıt"
            except Exception:
                pass

        # 4. Trigger keywords (e.g. "baron", "asil baron", "lara")
        if not is_addressed:
            triggers = [effective_key]
            if effective_key in ("baron", "asil_baron"):
                triggers.extend(["asil baron", "asilbaron", "baron abi", "baron bey", "baronbaba"])
            elif effective_key in ("lara", "yayincilara", "yayincilaraniz"):
                triggers.extend(["lara", "yayıncı lara", "yayincilaraniz"])
            elif effective_key in ("geisha", "xxxgeisha", "geishanizx"):
                triggers.extend(["geisha", "geishanizx", "xxxgeisha"])
            elif effective_key in ("balkiz", "balkız"):
                triggers.extend(["balkız", "balkiz"])

            for tr in triggers:
                if re.search(rf"\b{re.escape(tr)}\b", text_lower):
                    is_addressed = True
                    trigger_reason = f"'{tr}' anahtar kelimesi"
                    break

        if not is_addressed:
            return False

        # Clean mention text for AI prompt
        clean_text = text
        for h in candidate_handles:
            clean_text = re.sub(rf"@?{re.escape(h)}", "", clean_text, flags=re.IGNORECASE)
        clean_text = clean_text.strip(" ,:.-?!")
        if not clean_text:
            clean_text = "Selam"

        self.stats["total_group_messages"] += 1
        chat_name = getattr(getattr(event, "chat", None), "title", f"Grup ({chat_id})")
        print(f"🎯 [{effective_key.upper()}] Grup tetiklendi [{trigger_reason}] [{chat_name}] -> Yanıt hazırlanıyor...")

        try:
            character = self.get_character_config(effective_key)
            reply_text = await self._generate_reply(
                character=character,
                user_text=clean_text,
                user_id=f"group_{chat_id}_{user_id}",
                sender_name=sender_name,
                is_group=True,
            )

            humanizer = self.get_humanizer(effective_key)
            await humanizer.send_typing_then_message(
                client=client,
                chat_id=chat_id,
                message=reply_text,
                reply_to=event.id,
            )
            chat_name = getattr(getattr(event, "chat", None), "title", f"Grup ({chat_id})")
            print(f"💬 [{effective_key.upper()}] [Attığımız Grup Yanıtı ({chat_name})]: \"{reply_text[:65]}\"")
            try:
                sender_id = getattr(sender, "id", 0) if sender else 0
                sender_title = getattr(sender, "first_name", "") or getattr(sender, "title", "Kullanıcı")
                username = getattr(sender, "username", None) if sender else None
                await self.db.record_conversation_log(
                    bot_key=effective_key,
                    chat_type="group",
                    chat_id=chat_id,
                    chat_title=chat_name,
                    user_id=sender_id,
                    user_name=sender_title,
                    username=username,
                    message_text=text,
                    reply_text=reply_text,
                    ai_engine="ai",
                    status="replied",
                    tenant_id=1
                )
            except Exception as dberr:
                logger.debug(f"Failed to record group conversation log: {dberr}")
            return True

        except (ChannelPrivateError, ChannelInvalidError, ChatAdminRequiredError, UserBannedInChannelError):
            return False
        except FloodWaitError as fwe:
            self.stats["flood_waits"] += 1
            logger.warning(f"Telegram FloodWait in group ({effective_key}) for {fwe.seconds}s")
            print(f"⏳ [{effective_key.upper()}] Telegram FloodWait: {fwe.seconds} saniye bekleniyor...")
            await asyncio.sleep(fwe.seconds)
            return False
        except Exception as exc:
            self.stats["errors"] += 1
            logger.error(f"Error handling group message ({effective_key}): {exc}", exc_info=True)
            print(f"❌ [{effective_key.upper()}] Grup Mesaj Hatası: {exc}")
            return False

    def get_stats(self) -> Dict[str, Any]:
        """Return operational handler metrics."""
        return dict(self.stats)

    def reset_stats(self) -> None:
        """Reset metrics counters."""
        self.stats.update({
            "total_dms": 0,
            "total_group_messages": 0,
            "commands_handled": 0,
            "grok_replies": 0,
            "gpt_replies": 0,
            "template_replies": 0,
            "flood_waits": 0,
            "errors": 0,
        })


# Global singleton instance
unified_bot_handler = UnifiedBotHandler()


# Module-level convenience functions
async def handle_bot_dm(
    client: TelegramClient,
    sender: Any,
    message_text: str,
    message_id: Optional[int] = None,
    bot_key: str = "default",
) -> bool:
    """Global DM entrypoint."""
    return await unified_bot_handler.handle_dm(
        client=client,
        sender=sender,
        message_text=message_text,
        message_id=message_id,
        bot_key=bot_key,
    )


async def handle_bot_group_message(
    client: TelegramClient,
    event: Any,
    bot_username: str,
    bot_key: Optional[str] = None,
) -> bool:
    """Global group message entrypoint."""
    return await unified_bot_handler.handle_group_message(
        client=client,
        event=event,
        bot_username=bot_username,
        bot_key=bot_key,
    )
