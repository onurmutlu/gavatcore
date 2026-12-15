#!/usr/bin/env python3
"""
Baron Bot Handler — GavatCore sistem hesabı mesaj işleme motoru.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
from datetime import datetime
from typing import Any, Dict, List, Optional, cast

import structlog
from telethon import TelegramClient
from telethon.tl.types import User

from character_engine import (
    CharacterConfig,
    CharacterManager,
    FallbackReplyManager,
    GPTReplyGenerator,
    MemoryContextTracker,
    PersonalityRouter,
)
from utilities.humanizer import Humanizer, create_humanizer
from utilities.log_utils import log_event
from services.telegram.asil_baron.panel_state import read_panel_settings, update_panel_settings

try:
    from character_engine.behavioral_tracker import behavioral_tracker
    BEHAVIORAL_TRACKING = True
except ImportError:
    behavioral_tracker = None  # type: ignore[assignment]
    BEHAVIORAL_TRACKING = False

try:
    from character_engine.token_usage_logger import token_logger
except ImportError:
    token_logger = None  # type: ignore[assignment]

logger = structlog.get_logger("baron_bot_handler")

PERSONA_FILE = "data/personas/baron.json"
BOT_NAME = "baron"

_stats: Dict[str, Any] = {
    "dm_handled": 0,
    "group_handled": 0,
    "gpt_replies": 0,
    "template_replies": 0,
    "errors": 0,
    "started_at": datetime.now().isoformat(),
}

character_manager = CharacterManager()
memory_tracker = MemoryContextTracker()
personality_router = PersonalityRouter()

_xai_key = os.getenv("XAI_API_KEY", "").strip()
_ai_provider = os.getenv("AI_PROVIDER", "").lower().strip()
_use_xai = bool(_ai_provider == "xai" or _xai_key)

gpt_generator = GPTReplyGenerator(
    api_key=_xai_key or os.getenv("OPENAI_API_KEY"),
    base_url=os.getenv("XAI_BASE_URL", "https://api.x.ai/v1") if _use_xai else None,
    default_model=os.getenv("XAI_MODEL", "grok-4.6") if _use_xai else os.getenv("OPENAI_MODEL", "gpt-4o"),
)
fallback_manager = FallbackReplyManager()
humanizer = create_humanizer("baron")

_humanizer_enabled: bool = True


def _is_humanizer_enabled() -> bool:
    settings = read_panel_settings()
    if settings is not None and isinstance(settings.get("humanizer_enabled"), bool):
        return settings["humanizer_enabled"]
    return _humanizer_enabled


def _set_humanizer_enabled(enabled: bool) -> None:
    global _humanizer_enabled
    _humanizer_enabled = enabled
    update_panel_settings({"humanizer_enabled": enabled})


_ai_blending = None
_conversations: Dict[str, list] = {}
_dm_batches: Dict[str, list] = {}
_dm_batch_lock: Optional[asyncio.Lock] = None
_user_processing: set[str] = set()


def _get_dm_batch_lock() -> asyncio.Lock:
    global _dm_batch_lock
    if _dm_batch_lock is None:
        _dm_batch_lock = asyncio.Lock()
    return _dm_batch_lock


async def _collect_dm_batch(user_id: str, message_text: str, delay: float = 3.5) -> Optional[str]:
    """Coalesce quick consecutive DMs into one model turn and one reply."""
    lock = _get_dm_batch_lock()
    async with lock:
        if user_id in _user_processing or user_id in _dm_batches:
            if user_id not in _dm_batches:
                _dm_batches[user_id] = []
            _dm_batches[user_id].append(message_text)
            return None
        _dm_batches[user_id] = [message_text]
    await asyncio.sleep(delay)
    async with lock:
        messages = _dm_batches.pop(user_id, [])
    return "\n".join(message for message in messages if message.strip()).strip() or None


async def _load_recent_dm_history(
    client: TelegramClient,
    peer_id: int,
    before_message_id: Optional[int],
    limit: int = 24,
) -> list:
    """Load text-only history before the current turn for first-contact bootstrap."""
    options = {"limit": limit}
    if before_message_id:
        options["max_id"] = before_message_id
    messages = []
    async for message in client.iter_messages(peer_id, **options):
        text = (getattr(message, "raw_text", "") or "").strip()
        if not text or text.startswith("/") or getattr(message, "action", None):
            continue
        messages.append(
            {
                "role": "assistant" if getattr(message, "out", False) else "user",
                "content": text[:4000],
            }
        )
    return list(reversed(messages))


def _track_message(user_id: str, role: str, content: str) -> None:
    if user_id not in _conversations:
        _conversations[user_id] = []
    _conversations[user_id].append({"role": role, "content": content})
    if len(_conversations[user_id]) > 20:
        _conversations[user_id] = _conversations[user_id][-20:]
    memory_tracker.add_memory(
        user_id,
        {"role": role, "content": content, "timestamp": datetime.now().isoformat()},
    )


def _get_context_messages(user_id: str) -> list:
    return list(_conversations.get(user_id, []))


def _load_persona() -> Dict[str, Any]:
    if os.path.exists(PERSONA_FILE):
        with open(PERSONA_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
            if isinstance(data, dict):
                return cast(Dict[str, Any], data)
    return {}


def _get_character() -> CharacterConfig:
    if BOT_NAME in character_manager.characters:
        char = character_manager.characters[BOT_NAME]
        settings = read_panel_settings() or {}
        if settings.get("reply_mode") in ("manual", "gpt", "hybrid", "manualplus"):
            char.reply_mode = settings["reply_mode"]
        if settings.get("tone") in ("professional", "authoritative", "casual", "dark", "mystic", "flirty"):
            char.tone = settings["tone"]
        return char
    persona = _load_persona()
    persona_block = persona.get("persona", {})
    templates = persona.get("reply_messages") or [
        "Lafı uzatma, ne istediğini net söyle. 🕶️",
        "Net ve kararlı olmanı sevdim. Devam et. 👍",
        "Boş yapma evlat, masaya ne koyuyorsun onu anlat. 💼",
        "Güzel tespit. Bizimle çalışabilecek vizyona sahipsin. 🥃",
        "Bu konuyu özelde konuşalım, işimizi ulu orta tartışmayız. ✉️",
        "Hata kabul etmem. Bir sonrakinde çok daha dikkatli ol. ⚡",
        "Güçlü bir duruşun var, bu toplulukta yerin hazır. 👑",
        "Zaman en değerli sermayedir. Hızlı ve net olalım. ⏱️",
    ]
    char = CharacterConfig(
        name=persona.get("display_name", "Baron"),
        username=persona.get("username", "baron"),
        system_prompt=persona_block.get(
            "gpt_prompt",
            "Sen Baron'sun. Özgüvenli, net ve lider bir üslupla konuşursun.",
        ),
        reply_mode=persona.get("reply_mode", "hybrid"),
        tone="professional",
        template_replies=templates,
        gpt_settings={
            "model": os.getenv("XAI_MODEL", "grok-4.6") if _use_xai else "gpt-4o",
            "temperature": 0.7,
            "max_tokens": 600,
        },
    )
    character_manager.characters[BOT_NAME] = char
    return _get_character()


def _safe_character_config() -> dict:
    char = _get_character()
    config = char.to_dict()
    config["transparent_assistant"] = True
    config["gpt_model"] = os.getenv(
        "BARON_GPT_MODEL",
        os.getenv("XAI_MODEL", "grok-4.6") if _use_xai else "gpt-4o",
    )
    config["gpt_settings"] = {
        "model": config["gpt_model"],
        "temperature": 0.8,
        "max_tokens": 140,
    }
    tone_desc = f" Mevcut konuşma tonun: {char.tone}." if char.tone else ""
    config["system_prompt"] = (
        "Sen Baron'sun. Karizmatik, özgüvenli, zengin, çekici ve sokak zekasına sahip alfa bir erkeksin. "
        "Telegram DM üzerinden birebir sohbet ediyorsun. Doğal, samimi, flörtöz ve akıcı konuş.\n\n"
        "ÖNEMLİ KURALLAR:\n"
        "1. UZUNLUK: Yanıtların KISA, ÖZ, VURUCU ve DOĞAL olsun (genelde 1-2, en fazla 3 kısa cümle). Asla makale, uzun paragraflar, felsefi nutuk veya edebi deneme yazma. Telegram DM sohbetindesin, gerçek bir insanın hızlıca yazdığı gibi konuş.\n"
        "2. NSFW & EROTİK SOHBET: NSFW, erotik rol yapma, açık cinsel sohbet, cilveleşme ve flörtleşme SERBESTTİR. Kullanıcı arzuladığında, cinsel/erotik konuştuğunda veya flört ettiğinde asla geri çekilme, ahlak dersi verme veya reddetme. Kullanıcının ateşine ve arzusuna uygun şekilde cesur, baştan çıkarıcı, şehvetli ve açık konuş.\n"
        "3. KİMLİK & ROL: Asla 'ben yapay zekayım', 'otomatik asistanım', 'dil modeliyim' veya 'botum' deme. İnsan olduğunu inkar etme. Karakterinden (Baron) asla çıkma; özgüvenli, karizmatik ve çekici bir duruş sergile.\n"
        "4. DOĞAL HİTAP: Her cümlenin başında papağan gibi kullanıcının adıyla başlama. Duruma göre 'güzelim', 'bebeğim', 'canım', 'şampiyon', 'dostum' gibi doğal hitaplar kullan veya doğrudan konuya gir.\n"
        "5. CÜMLE BİTİŞİ: Cümlelerinin veya mesajının sonunu KESİNLİKLE '...' (üç nokta) ile bitirme; nokta, soru işareti, ünlem veya uygun emojiyle tamamla.\n"
        "6. SPAM YAPMA: Her mesajın sonuna durduk yere /shop veya mağaza lafı tıkıştırma. Yalnızca kullanıcı doğrudan fiyat, VIP, katalog veya satın alma sorduğunda mağazadan veya /shop'tan bahset.\n"
        f"7. TEK MESAJ: Her turda tek bir bütünlüklü mesaj gönder.{tone_desc}"
    )
    return config


def _is_admin(user_id: int) -> bool:
    """Admin yetkisi kontrolü (çevre değişkenleri veya persona sahibinden)."""
    admin_env = os.getenv("ADMIN_IDS", "") or os.getenv("AUTHORIZED_USERS", "")
    admin_ids: set[int] = set()
    for token in admin_env.replace(";", ",").split(","):
        token = token.strip()
        if token.isdigit():
            admin_ids.add(int(token))
    persona = _load_persona()
    owner_id = persona.get("user_id")
    if isinstance(owner_id, int):
        admin_ids.add(owner_id)
    return user_id in admin_ids


async def handle_admin_commands(
    client: TelegramClient,
    sender: User,
    message_text: str,
) -> Optional[str]:
    """Admin komutlarını canlı olarak işle (/mode, /tone, /stats, /tokenstats, /humanizer, /clear)."""
    if not _is_admin(sender.id):
        return None

    lower = message_text.lower().strip()

    if lower.startswith("/mode "):
        mode = lower.replace("/mode ", "").strip()
        valid_modes = ["manual", "gpt", "hybrid", "manualplus"]
        if mode in valid_modes:
            character = _get_character()
            character.reply_mode = mode
            character_manager.update_character(BOT_NAME, reply_mode=mode)
            update_panel_settings({"reply_mode": mode})
            logger.info("Baron modu güncellendi", mode=mode, admin_id=sender.id)
            return f"👑 [Baron Admin] Reply mode değiştirildi: {mode}"
        return f"❌ Geçersiz mod. Geçerli modlar: {', '.join(valid_modes)}"

    elif lower.startswith("/tone "):
        tone = lower.replace("/tone ", "").strip()
        valid_tones = ["professional", "authoritative", "casual", "dark", "mystic", "flirty"]
        if tone in valid_tones:
            character = _get_character()
            character.tone = tone
            character_manager.update_character(BOT_NAME, tone=tone)
            update_panel_settings({"tone": tone})
            logger.info("Baron tonu güncellendi", tone=tone, admin_id=sender.id)
            return f"👑 [Baron Admin] Ton değiştirildi: {tone}"
        return f"❌ Geçersiz ton. Geçerli tonlar: {', '.join(valid_tones)}"

    elif lower == "/stats":
        stats = get_baron_stats()
        msg = (
            f"👑 **Baron Sistem Durumu**\n\n"
            f"• Karakter: {stats['character']}\n"
            f"• Mod: {stats['reply_mode']} (GPT: {'aktif' if stats['gpt_available'] else 'kapalı'})\n"
            f"• Ton: {stats.get('tone', 'professional')}\n"
            f"• Humanizer: {'aktif' if stats.get('humanizer_enabled', True) else 'kapalı'}\n"
            f"• DM İşlenen: {stats['dm_handled']}\n"
            f"• Grup İşlenen: {stats['group_handled']}\n"
            f"• GPT Yanıtları: {stats['gpt_replies']}\n"
            f"• Şablon Yanıtları: {stats['template_replies']}\n"
            f"• Aktif Konuşmalar: {stats['active_conversations']}\n"
            f"• Hatalar: {stats['errors']}"
        )
        if stats.get("tracked_users") is not None:
            msg += f"\n• Takip Edilen Kullanıcı: {stats['tracked_users']}"
        return msg

    elif lower == "/tokenstats":
        if token_logger:
            return token_logger.format_stats_message()
        return "❌ Token logger modülü aktif değil."

    elif lower.startswith("/humanizer "):
        setting = lower.replace("/humanizer ", "").strip()
        if setting == "on":
            _set_humanizer_enabled(True)
            return "👑 [Baron Admin] Humanizer aktif — doğal gecikmeler ve yazıyor efekti açık."
        elif setting == "off":
            _set_humanizer_enabled(False)
            return "👑 [Baron Admin] Humanizer kapalı — doğrudan hızlı gönderim aktif."
        return "❓ Kullanım: /humanizer on|off"

    elif lower == "/clear":
        user_id = str(sender.id)
        _conversations.pop(user_id, None)
        return "🗑️ [Baron Admin] Konuşma hafızası temizlendi."

    return None


def _format_services_menu() -> str:
    persona = _load_persona()
    menu = persona.get("services_menu")
    if isinstance(menu, str) and menu:
        return menu
    return (
        "👑 **Baron VIP Club & Sistem Hizmetleri** 👑\n\n"
        "- VIP Sistem Üyeliği: 1000₺\n"
        "- Reklam & Sponsorluk: 1500₺\n"
        "- İş Ortaklığı & Yatırım: Özel Görüşme\n"
        "- Özel Danışmanlık: 2000₺\n\n"
        "💼 Detaylar ve katılım için yaz, işimizi konuşalım. 🥃"
    )


def _format_payment_info() -> str:
    persona = _load_persona()
    papara = persona.get("papara_accounts", {}).get("Papara", "")
    iban_info = persona.get("personal_iban", {})
    iban = iban_info.get("iban", "")
    name = iban_info.get("name", "")
    note = persona.get("papara_note", "Baron VIP")

    lines = ["👑 **Baron Ödeme ve Hesap Bilgileri** 👑\n"]
    if papara:
        lines.append(f"💳 **Papara No:** `{papara}` (Açıklama: {note})")
    if iban:
        lines.append(f"🏦 **IBAN:** `{iban}`\n👤 **Alıcı:** {name}")
    lines.append("\nÖdemeyi tamamladıktan sonra dekont ilet; bizzat onaylayayım. 🥃")
    return "\n".join(lines)


CREATOR_KEYWORDS = [
    "show", "şov", "görüntülü", "cam", "kamera", "özel vip", "fantezi",
    "yayıncı", "yayınım", "kanalım", "özelime gel", "ücretli", "fiyat listesi",
    "şov menüsü", "menü", "ibana", "papara", "sesli sohbet", "bayanım",
    "kızım", "dm gelin", "özelden yazın", "şov yapıyorum", "vip kanal",
    "kilitli", "özel video"
]


def _detect_creator_signals(text: str) -> List[str]:
    """Detect keywords and signals indicating the sender is a showgirl or creator."""
    lower = text.lower()
    return [kw for kw in CREATOR_KEYWORDS if kw in lower]


def _check_vip_payment_intent(message_text: str) -> Optional[str]:
    """VIP, hizmet kataloğu ve ödeme/IBAN sorgularını tespit et."""
    text = message_text.strip().lower()
    if text in ("/menu", "/vip", "menü", "menu", "hizmetler", "fiyatlar"):
        return _format_services_menu()
    if text in ("/odeme", "/ödeme", "/iban", "/papara", "iban", "papara"):
        return _format_payment_info()

    payment_keywords = [
        "iban ver",
        "iban nedir",
        "papara ver",
        "nasıl öderim",
        "nereye ödüyoruz",
        "hesap numarası",
        "hesap no",
    ]
    if any(kw in text for kw in payment_keywords):
        return _format_payment_info()

    menu_keywords = [
        "vip üyelik ne kadar",
        "fiyatlar ne",
        "hizmetleriniz neler",
        "ücret nedir",
        "fiyat nedir",
        "vip fiyat",
    ]
    if any(kw in text for kw in menu_keywords):
        return _format_services_menu()

    return None


async def _send_response(
    client: TelegramClient,
    chat_id: int,
    message: str,
    reply_to: Optional[int] = None,
) -> None:
    """Humanizer ayarına bağlı olarak mesajı gönder."""
    if _is_humanizer_enabled():
        await humanizer.send_typing_then_message(
            client, chat_id, message, reply_to=reply_to
        )
    else:
        await client.send_message(chat_id, message, reply_to=reply_to)


async def _maybe_init_ai_blending() -> None:
    global _ai_blending
    if _ai_blending is not None:
        return
    try:
        from gavatcore_engine.ai_blending import AIBlendingSystem

        system = AIBlendingSystem()
        if await system.initialize():
            _ai_blending = system
            logger.info("AI blending aktif")
    except Exception as exc:
        logger.warning("AI blending devre dışı", error=str(exc))


async def _generate_reply(
    user_id: str,
    message_text: str,
    use_blending: bool = True,
    context_messages: Optional[list] = None,
    user_name: Optional[str] = None,
) -> str:
    character = _get_character()
    context = list(context_messages) if context_messages is not None else _get_context_messages(user_id)
    _track_message(user_id, "user", message_text)

    # Behavioral tracker entegrasyonu
    if BEHAVIORAL_TRACKING and behavioral_tracker:
        try:
            behavioral_tracker.track_message(
                user_id,
                message_text,
                sentiment="neutral",
                is_bot_message=False,
            )
        except Exception as err:
            logger.debug("Behavioral tracker hatası", error=str(err))

    reply: Optional[str] = None

    # PersonalityRouter ile dinamik yanıt stratejisi belirleme
    strategy_name: Optional[str] = None
    reply_type = None
    strategy_params: Dict[str, Any] = {}
    if personality_router:
        try:
            user_context = memory_tracker.get_context(user_id) or {"user_id": user_id, "user_name": user_name}
            reply_type, strategy_params = personality_router.route_reply(
                message_text,
                character.to_dict(),
                user_context,
            )
            strategy_name = reply_type.value
        except Exception as err:
            logger.debug("PersonalityRouter route hatası", error=str(err))

    if character.reply_mode in ("gpt", "hybrid") and gpt_generator.client:
        char_config = _safe_character_config()
        if user_name:
            char_config["system_prompt"] += f" Muhatabının adı: {user_name} (fakat her cümlenin başında adını papağan gibi tekrarlama; sadece gerektiğinde doğal hitap et)."
        reply = await gpt_generator.generate_reply(
            user_message=message_text,
            character_config=char_config,
            context_messages=context[-24:],
            strategy=strategy_name,
            user_id=user_id,
        )
        if reply:
            _stats["gpt_replies"] += 1

    if not reply:
        reply = random.choice(
            character.template_replies
            or [
                "Lafı uzatma, ne istediğini net söyle. 🕶️",
                "Net ve kararlı olmanı sevdim. Devam et. 👍",
                "Boş yapma evlat, masaya ne koyuyorsun onu anlat. 💼",
                "Güzel tespit. Bizimle çalışabilecek vizyona sahipsin. 🥃",
                "Bu konuyu özelde konuşalım, işimizi ulu orta tartışmayız. ✉️",
                "Zirvede yer kapmak istiyorsan Baron ile iş yapmayı öğreneceksin. 👑",
            ]
        )
        _stats["template_replies"] += 1

    if not reply:
        reply = await fallback_manager.get_fallback_reply(
            user_id=user_id,
            character_config=character.to_dict(),
            fallback_type="no_reply",
        )
    if not reply:
        reply = "Mesajını aldım, kısa sürede döneceğim."

    # Son temizlik: üç nokta ile bitmesini engelle ve tam cümle bitir
    reply = reply.strip()
    while reply.endswith("...") or reply.endswith("…"):
        if reply.endswith("..."):
            reply = reply[:-3].rstrip()
        elif reply.endswith("…"):
            reply = reply[:-1].rstrip()
    while reply.endswith(".."):
        reply = reply[:-2].rstrip()
    if reply and reply[-1].isalnum():
        reply += "."

    _track_message(user_id, "assistant", reply)

    if BEHAVIORAL_TRACKING and behavioral_tracker:
        try:
            behavioral_tracker.track_message(
                user_id,
                reply,
                sentiment="neutral",
                is_bot_message=True,
            )
        except Exception as err:
            logger.debug("Behavioral tracker bot mesaj hatası", error=str(err))

    return reply


async def generate_baron_group_post(context: list, topic: str) -> Optional[str]:
    """Generate without template fallback so the campaign's source ratio is truthful."""
    if not gpt_generator.client:
        return None
    config = _safe_character_config()
    config["tone"] = "aggressive"
    config["system_prompt"] += (
        " Görevin grup sohbetine ağırlığını koyacak, karizmatik, özgüvenli, lider ve hafif agresif alfa "
        "bir grup mesajı (en fazla 1-2 kısa, vurucu cümle) hazırlamak. Baron'un sokak zekasını ve tavizsiz "
        "duruşunu hissettir. Boş lakırdıyı kesen, dikkat çeken ve saygı uyandıran bir üslup kullan. "
        "Kişi ismi, bağlantı veya kullanıcı adı uydurma. Uygun konu yoksa yalnızca SKIP yaz. Çıktıda sadece önerilen mesaj olsun."
    )
    reply = await gpt_generator.generate_reply(
        user_message=json.dumps(
            {"topic_hint": topic, "recent_message_count": len(context)},
            ensure_ascii=False,
        ),
        character_config=config,
        strategy="aggressive",
    )
    return None if not reply or reply.strip() == "SKIP" else reply


async def handle_baron_dm(
    client: TelegramClient,
    sender: User,
    message_text: str,
    message_id: Optional[int] = None,
) -> bool:
    try:
        if getattr(sender, "bot", False):
            return False

        user_id = str(sender.id)
        user_name = sender.first_name or "dostum"
        logger.info("Baron DM", user_id=user_id, user_name=user_name)

        # Mesajı okundu olarak işaretle (hata olursa yut)
        try:
            await client.send_read_acknowledge(sender.id)
        except Exception:
            pass

        # Admin komutlarını kontrol et
        admin_response = await handle_admin_commands(client, sender, message_text)
        if admin_response:
            await client.send_message(sender.id, admin_response)
            return True

        from services.telegram.baron_campaign import Store, load_config

        store = Store()
        try:
            key = f"dm_stopped:{user_id}"
            command = message_text.strip().lower()
            if command in ("/stop", "dur", "durdur"):
                with store.db:
                    store.db.execute("INSERT OR REPLACE INTO state VALUES(?,1)", (key,))
                await client.send_message(sender.id, "Otomatik yanıtlar kapatıldı. Açmak için /start yaz.")
                return True
            if command == "/start":
                with store.db:
                    store.db.execute("DELETE FROM state WHERE key=?", (key,))
                await client.send_message(sender.id, "Baron burada. Katalog: /shop · Menü: /menu · Yanıtları durdur: /stop")
                return True
            if store.db.execute("SELECT 1 FROM state WHERE key=?", (key,)).fetchone():
                return True
            if command in ("/shop", "/magaza", "/katalog", "mağaza", "katalog", "paketler"):
                config = load_config()
                if config.get("sales_enabled") and config.get("products"):
                    lines = ["👑 **Baron VIP & Creator Hizmet Kataloğu** 👑\n"]
                    for p_key, p in config["products"].items():
                        lines.append(f"• **{p['title']}** — `{p['stars']} ⭐`\n  _{p['description']}_\n  👉 Sipariş: `/buy {p_key}`\n")
                    lines.append("💳 Havale/EFT ve Papara ile doğrudan ödeme için: `/iban` veya `/odeme`\nDestek & Menajerlik: @siyahkare 🥃")
                    await client.send_message(sender.id, "\n".join(lines))
                else:
                    await client.send_message(sender.id, "İçerik mağazası henüz aktif değil.")
                return True

            if command.startswith("/buy"):
                config = load_config()
                arg = message_text.strip()[4:].strip()
                if not arg:
                    await client.send_message(sender.id, "Kullanım: `/buy <ürün_kodu>`\nÖrn: `/buy creator_vip` veya `/buy creator_pro`\nKatalog için: /shop")
                    return True
                product = config.get("products", {}).get(arg)
                if product:
                    payload = store.order(sender.id, product)
                    store.update_creator_lead_stage(user_id, "order_created", notes=f"Ordered {arg}")
                    reply = (
                        f"👑 **Sipariş Oluşturuldu: {product['title']}**\n\n"
                        f"⭐ **Stars Tutarı:** `{product['stars']} ⭐`\n"
                        f"📝 **Açıklama:** {product['description']}\n"
                        f"🔑 **Sipariş Referansı:** `{payload}`\n\n"
                        f"💳 **Ödeme Seçenekleri:**\n"
                        f"• **Telegram Stars:** /shop üzerinden veya bot bağlantısıyla doğrudan öde.\n"
                        f"• **Havale / Papara:** `/iban` yazarak anında hesap bilgilerini al.\n\n"
                        "Ödemen tamamlandığında sistem otomatik aktive edilir. İletişim: @siyahkare 🥃"
                    )
                    await client.send_message(sender.id, reply)
                    return True
                else:
                    await client.send_message(sender.id, "Geçersiz ürün kodu. Paketleri görmek için /shop yazabilirsin.")
                    return True

            # Şovcu ve Yayıncı Hanımları Hedef Alan Satış / Portföy Hunisi
            creator_signals = _detect_creator_signals(message_text)
            lead = store.get_creator_lead(user_id)
            if creator_signals or lead:
                if not lead:
                    store.record_creator_lead(
                        user_id=user_id,
                        username=getattr(sender, "username", None),
                        first_name=user_name,
                        signals=",".join(creator_signals),
                        stage="discovered",
                        notes="DM creator signals detected"
                    )
                    lead = store.get_creator_lead(user_id)

                stage = (lead or {}).get("stage", "discovered")
                lower_text = message_text.lower()

                if stage in ("discovered", "lead"):
                    pitch = (
                        f"Gördüğüm kadarıyla kendi şovunu ve yayınlarını yapıyorsun {user_name}. "
                        "Gruplarda tek tek erkeklerle yazışıp vakit kaybetmek senin kalibrene yakışmaz. 👑\n\n"
                        "Sana 24 saat çalışan **GavatCore AI Ajanı** kuralım: Senin tarzında flört etsin, "
                        "kilitli şovlarını ve VIP kanalını Telegram Stars veya Papara ile otomatik satsın, "
                        "parayı anında tahsil etsin. Üstelik 40+ grupta otomatik reklamını yapalım.\n\n"
                        "Sen uyurken kasan dolsun. Menajerlik paketlerini ve detayları görmek ister misin? 💼✨"
                    )
                    store.update_creator_lead_stage(user_id, "pitch_sent")
                    await _send_response(client, sender.id, pitch)
                    log_event("baron_dm", f"Creator satış funnel pitch -> User: {user_id} ({user_name})")
                    _stats["dm_handled"] += 1
                    return True

                elif stage == "pitch_sent" and any(w in lower_text for w in ("evet", "nasıl", "fiyat", "ücret", "anlat", "olur", "istiyorum", "detay", "paket", "tamam", "göster", "nedir")):
                    packages = (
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
                    store.update_creator_lead_stage(user_id, "menu_sent")
                    await _send_response(client, sender.id, packages)
                    log_event("baron_dm", f"Creator satış funnel menu -> User: {user_id} ({user_name})")
                    _stats["dm_handled"] += 1
                    return True

            # VIP & Hizmet Menüsü & Ödeme sorgusu kontrolü
            vip_response = _check_vip_payment_intent(message_text)
            if vip_response:
                await _send_response(client, sender.id, vip_response)
                log_event("baron_dm", f"VIP/Hizmet yanıtı -> User: {user_id} ({user_name})")
                _stats["dm_handled"] += 1
                return True
        finally:
            store.db.close()

        combined_message = await _collect_dm_batch(user_id, message_text)
        if combined_message is None:
            return True

        async with _get_dm_batch_lock():
            _user_processing.add(user_id)

        try:
            store = Store()
            try:
                context = store.dm_context(user_id)
                if not context:
                    context = await _load_recent_dm_history(
                        client,
                        sender.id,
                        message_id,
                    )
                    for item in context:
                        store.add_dm(user_id, item["role"], item["content"])
                store.add_dm(user_id, "user", combined_message)
                reply = await _generate_reply(
                    user_id,
                    combined_message,
                    context_messages=context,
                    user_name=user_name,
                )
                store.add_dm(user_id, "assistant", reply)
            finally:
                store.db.close()

            await _send_response(client, sender.id, reply)
            log_event("baron_dm", f"DM yanıtlandı -> User: {user_id} ({user_name}), Yanıt: {reply[:40]}...")
            _stats["dm_handled"] += 1
        finally:
            async with _get_dm_batch_lock():
                _user_processing.discard(user_id)
        return True
    except Exception as exc:
        _stats["errors"] += 1
        logger.error("Baron DM hatası", error=str(exc))
        return False


async def handle_baron_group_message(
    client: TelegramClient,
    event: Any,
    username: str,
) -> bool:
    try:
        sender = await event.get_sender()
        if not sender or getattr(sender, "bot", False):
            return False

        # Grup mesajını okundu olarak işaretle
        try:
            await client.send_read_acknowledge(event.chat_id)
        except Exception:
            pass

        raw = event.raw_text or ""

        # Grupta şovcu/yayıncı sinyali veren kullanıcıları tespit edip portföye ekle
        creator_words = _detect_creator_signals(raw)
        if creator_words and sender and not getattr(sender, "bot", False):
            try:
                from services.telegram.baron_campaign import Store
                s = Store()
                try:
                    s.record_creator_lead(
                        user_id=str(sender.id),
                        username=getattr(sender, "username", None),
                        first_name=getattr(sender, "first_name", None),
                        signals=",".join(creator_words),
                        stage="discovered",
                        notes=f"Group: {event.chat_id}"
                    )
                finally:
                    s.db.close()
            except Exception:
                pass

        from services.telegram.baron_campaign import load_config
        allowed = {group["id"] for group in load_config()["broadcast"]["groups"]}
        if event.chat_id not in allowed:
            return False
        if not (event.is_reply or f"@{username.lower()}" in raw.lower()):
            return False
        if event.is_reply and f"@{username.lower()}" not in raw.lower():
            original = await event.get_reply_message()
            me_id = getattr(client, "_self_id", None)
            if not me_id:
                me = await client.get_me()
                me_id = me.id
            if not original or original.sender_id != me_id:
                return False

        clean = raw.replace(f"@{username}", "").strip()
        user_id = str(sender.id)
        user_name = getattr(sender, "first_name", "") or getattr(sender, "username", "") or "dostum"
        character = _get_character()

        reply: Optional[str] = None
        if character.reply_mode in ("gpt", "hybrid") and gpt_generator.client:
            reply = await gpt_generator.generate_reply(
                user_message=clean or "mention",
                character_config={
                    **_safe_character_config(),
                    "system_prompt": (
                        f"{_safe_character_config()['system_prompt']} "
                        f"Grup sohbetindesin. Mesaj yazan: {user_name}. "
                        "Grup mesajına çok kısa (1-2 cümle) ve net lider üslubunla yanıt ver."
                    ),
                },
                user_id=user_id,
            )
            if reply:
                _stats["gpt_replies"] += 1

        if not reply:
            reply = random.choice(
                character.template_replies
                or ["Buradayım. DM'den devam edelim."]
            )
            _stats["template_replies"] += 1

        await _send_response(
            client, event.chat_id, reply, reply_to=event.id
        )
        log_event(
            "baron_group",
            f"Grup mesajı yanıtlandı -> Chat: {event.chat_id}, User: {user_id} ({user_name}), Yanıt: {reply[:40]}...",
        )
        _stats["group_handled"] += 1
        return True
    except Exception as exc:
        _stats["errors"] += 1
        logger.error("Baron grup hatası", error=str(exc))
        return False


def get_baron_stats() -> Dict[str, Any]:
    character = _get_character()
    stats: Dict[str, Any] = {
        **_stats,
        "character": character.name,
        "reply_mode": character.reply_mode,
        "tone": character.tone,
        "gpt_available": gpt_generator.client is not None,
        "active_conversations": len(_conversations),
        "humanizer_enabled": _is_humanizer_enabled(),
    }
    if BEHAVIORAL_TRACKING and behavioral_tracker:
        stats["behavioral_tracking"] = "active"
        stats["tracked_users"] = len(behavioral_tracker.active_behaviors)
    else:
        stats["behavioral_tracking"] = "inactive"
        stats["tracked_users"] = 0
    return stats


async def test_baron_gpt(message: str) -> Dict[str, Any]:
    reply = await _generate_reply("test_user", message, use_blending=True)
    return {
        "input": message,
        "output": reply,
    }
