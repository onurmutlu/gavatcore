"""
Services / Telegram / Stars Migration Campaign
Automated campaign engine for the Nov 17 Telegram Stars mandate.

Broadcasts tailored messages:
- Turkish text for Turkish groups and admins.
- English text for International / English groups and admins.
- Admin Harvester: Finds group & channel creators/admins and sends direct messages (DM).
- Safe pacing, deduplication, and rate limiting to prevent flood or spam blocks.
"""

from __future__ import annotations

import asyncio
import logging
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger("gavatcore.stars_migration_campaign")

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DB_PATH = ROOT_DIR / "gavatcore_v2.db"

# Exact campaign texts requested by user:
STARS_CAMPAIGN_TR = (
    "Telegram 17 Kasım'da duyurdu: botlarda dijital ürün, abonelik ve AI erişimi artık sadece Stars ile satılabilir. "
    "Botunuz kartla, IBAN'la ya da Stripe'la ödeme alıyorsa geçiş gerekiyor. "
    "Ödeme, teslimat, iade ve /paysupport dahil hazır bir Stars altyapımız var; mevcut botunuza 3 iş gününde kuruyoruz. "
    "Botunuzun geçişe ihtiyacı olup olmadığını ücretsiz kontrol edebilirim, yazmanız yeterli."
)

STARS_CAMPAIGN_EN = (
    "Telegram now requires Stars for all digital goods, subscriptions and AI access sold in bots. "
    "If your bot takes card, Stripe or bank payments, it needs to migrate. "
    "We have a production-tested Stars stack (payments, delivery, refunds, /paysupport) and can add it to your existing bot in 3 business days. "
    "Happy to check for free whether your bot is affected — just DM me."
)

VEKIL_CAMPAIGN_TR = (
    "Müşterine senin adına cevap veren bir bot mu? Önce şunu sor: Ne söyledi, neyi senin onayın olmadan yapamaz?\n\n"
    "Vekil, Telegram Business hesabında müşterilerine senin adına cevap veren AI asistan. "
    "Büyük şirketlerin kurumsal araçlarla kurduğu güveni küçük işletmeye sade bir panelle getiriyoruz.\n\n"
    "Botun ne konuştuğunu gör, kritik işleri senin onayına bırak, istediğin an durdur.\n\n"
    "Vekil: Senin dükkânın, senin kuralların.\n"
    "👉 Erken erişim için yaz."
)

VEKIL_CAMPAIGN_EN = (
    "A bot replying to your customers on your behalf? First ask: What did it say, and what can't it do without your approval?\n\n"
    "Vekil is an AI assistant that replies to your customers on your Telegram Business account. "
    "We bring enterprise-grade trust and control to small businesses through a simple panel.\n\n"
    "See what your bot says, require your approval for critical actions, and pause it anytime.\n\n"
    "Vekil: Your shop, your rules.\n"
    "👉 Message for early access."
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS stars_campaign_outreach (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type TEXT NOT NULL,          -- 'group' or 'admin_dm'
    target_id INTEGER NOT NULL,         -- chat_id or telegram user_id
    target_username TEXT,
    target_name TEXT,
    source_group_id INTEGER,
    source_group_title TEXT,
    language TEXT NOT NULL,             -- 'tr' or 'en'
    message_text TEXT NOT NULL,
    status TEXT NOT NULL,               -- 'sent', 'failed', 'peer_flood', 'privacy_restricted', 'already_sent'
    error_message TEXT,
    sent_by_bot TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_stars_outreach_target ON stars_campaign_outreach(target_id, target_type);
CREATE INDEX IF NOT EXISTS idx_stars_outreach_status ON stars_campaign_outreach(status);
"""


def init_db(db_path: Path = DB_PATH) -> None:
    """Ensure outreach tracking table exists."""
    with sqlite3.connect(str(db_path), timeout=10.0) as conn:
        conn.executescript(SCHEMA)


def detect_language(title: str = "", username: str = "", sample_texts: Sequence[str] = ()) -> str:
    """
    Classify chat or admin profile into Turkish ('tr') or English ('en').
    Prioritizes explicit Turkish characters and keywords, defaulting to 'en'
    if clear English keywords/stopwords are detected without Turkish signals.
    """
    combined = f"{title or ''} {username or ''} " + " ".join(sample_texts or [])
    combined_lower = combined.lower()

    # 1. Turkish specific letters
    tr_chars = set("çğıöşüÇĞİÖŞÜ")
    if any(c in tr_chars for c in combined):
        return "tr"

    # 2. Turkish keywords and stems
    tr_keywords = [
        "sohbet", "muhabbet", "arayis", "arayış", "tanisma", "tanışma", "turk", "türk",
        "türkiye", "turkiye", "grup", "ilan", "paylasim", "paylaşım", "kizlar", "kızlar",
        "erkekler", "alem", "canli", "canlı", "yayin", "yayın", "bayan", "bayanlar",
        "istanbul", "izmir", "ankara", "kocaeli", "bursa", "antalya", "adana", "konya",
        "ifsa", "ifşa", "sevgili", "arkadas", "arkadaş", "bulusma", "buluşma", "gece",
        "kulup", "kulüp", "dunya", "dünya", "vip", "kanal", "botu", "destek", "satilik",
        "satılık", "fiyat", "ucretsiz", "ücretsiz", "pavyon", "gavat", "ask", "aşk"
    ]
    for kw in tr_keywords:
        if re.search(r'(?i)\b' + re.escape(kw) + r'\b', combined_lower):
            return "tr"

    # 3. English keywords
    en_keywords = [
        "chat", "group", "crypto", "trading", "official", "international", "english",
        "global", "bot", "developer", "community", "channel", "club", "world",
        "discussion", "announcements", "network", "defi", "nft", "token", "exchange",
        "software", "service", "payment", "stars", "migration", "hub", "society"
    ]
    for kw in en_keywords:
        if re.search(r'(?i)\b' + re.escape(kw) + r'\b', combined_lower):
            return "en"

    # 4. English stopwords
    english_stopwords = {
        "the", "and", "is", "to", "for", "in", "on", "of", "with", "you", "it",
        "this", "that", "are", "have", "we", "all", "our", "your", "free", "dm"
    }
    words = set(re.findall(r'[a-z]{2,}', combined_lower))
    if words.intersection(english_stopwords):
        return "en"

    # Default to 'tr' if Turkish context or no clear English words
    return "tr"


def get_campaign_message(lang: str, campaign_type: str = "stars") -> str:
    """Return the campaign pitch for the given language and campaign type."""
    if campaign_type == "vekil":
        return VEKIL_CAMPAIGN_TR if lang == "tr" else VEKIL_CAMPAIGN_EN
    return STARS_CAMPAIGN_TR if lang == "tr" else STARS_CAMPAIGN_EN


def is_already_contacted(
    target_id: int,
    target_type: str = "admin_dm",
    cooldown_hours: int = 48,
    db_path: Path = DB_PATH,
) -> bool:
    """Check if target (admin or group) has already been successfully contacted recently."""
    init_db(db_path)
    with sqlite3.connect(str(db_path), timeout=10.0) as conn:
        row = conn.execute(
            """
            SELECT 1 FROM stars_campaign_outreach 
            WHERE target_id = ? AND target_type = ? AND status = 'sent'
              AND datetime(created_at, ?) >= datetime('now')
            LIMIT 1
            """,
            (target_id, target_type, f"+{cooldown_hours} hours"),
        ).fetchone()
        return row is not None


def record_outreach(
    target_type: str,
    target_id: int,
    language: str,
    message_text: str,
    status: str,
    target_username: Optional[str] = None,
    target_name: Optional[str] = None,
    source_group_id: Optional[int] = None,
    source_group_title: Optional[str] = None,
    error_message: Optional[str] = None,
    sent_by_bot: Optional[str] = None,
    db_path: Path = DB_PATH,
) -> int:
    """Record an outreach attempt in the database."""
    init_db(db_path)
    with sqlite3.connect(str(db_path), timeout=10.0) as conn:
        cur = conn.execute(
            """
            INSERT INTO stars_campaign_outreach (
                target_type, target_id, target_username, target_name,
                source_group_id, source_group_title, language,
                message_text, status, error_message, sent_by_bot
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                target_type,
                target_id,
                target_username,
                target_name,
                source_group_id,
                source_group_title,
                language,
                message_text,
                status,
                error_message,
                sent_by_bot,
            ),
        )
        return cur.lastrowid


def get_outreach_stats(db_path: Path = DB_PATH) -> Dict[str, Any]:
    """Return summary statistics of the Stars outreach campaign."""
    init_db(db_path)
    with sqlite3.connect(str(db_path), timeout=10.0) as conn:
        conn.row_factory = sqlite3.Row
        total_sent = conn.execute(
            "SELECT COUNT(*) FROM stars_campaign_outreach WHERE status = 'sent'"
        ).fetchone()[0]
        group_broadcasts = conn.execute(
            "SELECT COUNT(*) FROM stars_campaign_outreach WHERE target_type = 'group' AND status = 'sent'"
        ).fetchone()[0]
        admin_dms = conn.execute(
            "SELECT COUNT(*) FROM stars_campaign_outreach WHERE target_type = 'admin_dm' AND status = 'sent'"
        ).fetchone()[0]
        tr_count = conn.execute(
            "SELECT COUNT(*) FROM stars_campaign_outreach WHERE language = 'tr' AND status = 'sent'"
        ).fetchone()[0]
        en_count = conn.execute(
            "SELECT COUNT(*) FROM stars_campaign_outreach WHERE language = 'en' AND status = 'sent'"
        ).fetchone()[0]
        failed_count = conn.execute(
            "SELECT COUNT(*) FROM stars_campaign_outreach WHERE status != 'sent'"
        ).fetchone()[0]

        return {
            "total_sent": total_sent,
            "group_broadcasts": group_broadcasts,
            "admin_dms": admin_dms,
            "language_distribution": {"tr": tr_count, "en": en_count},
            "failures": failed_count,
        }


async def harvest_group_admins(client: Any, chat_entity: Any) -> List[Dict[str, Any]]:
    """
    Retrieve ChannelParticipantsAdmins from a supergroup or channel.
    Filters out bots, deleted accounts, and the bot itself.
    Returns list of dicts with admin details.
    """
    from telethon.tl.types import ChannelParticipantsAdmins

    admins: List[Dict[str, Any]] = []
    try:
        participants = await client.get_participants(chat_entity, filter=ChannelParticipantsAdmins)
        me = await client.get_me()
        my_id = getattr(me, "id", None)

        for user in participants:
            if getattr(user, "bot", False):
                continue
            if getattr(user, "deleted", False):
                continue
            if getattr(user, "is_self", False) or user.id == my_id:
                continue

            first_name = getattr(user, "first_name", "") or ""
            last_name = getattr(user, "last_name", "") or ""
            full_name = f"{first_name} {last_name}".strip()
            username = getattr(user, "username", "") or ""

            admins.append({
                "id": user.id,
                "username": username,
                "name": full_name or username or f"User {user.id}",
                "entity": user,
            })
    except Exception as exc:
        logger.debug("Could not fetch admins for %s: %s", getattr(chat_entity, "title", chat_entity), exc)

    return admins


async def send_stars_admin_dm(
    client: Any,
    admin_info: Dict[str, Any],
    source_group_id: int,
    source_group_title: str,
    bot_key: str,
    lang: Optional[str] = None,
    db_path: Path = DB_PATH,
    campaign_type: str = "stars",
) -> Tuple[bool, str]:
    """
    Safely send the Stars migration pitch to an admin via DM.
    Handles deduplication, language selection, and Telegram exceptions cleanly.
    """
    from telethon.errors import (
        FloodWaitError,
        PeerFloodError,
        UserIsBlockedError,
        UserNotMutualContactError,
        UserPrivacyRestrictedError,
    )

    admin_id = admin_info["id"]
    admin_username = admin_info.get("username")
    admin_name = admin_info.get("name", "")

    if is_already_contacted(admin_id, target_type="admin_dm", db_path=db_path):
        return False, "already_sent"

    # Detect language if not explicitly provided
    if not lang:
        lang = detect_language(
            title=source_group_title,
            username=admin_username or "",
            sample_texts=[admin_name],
        )

    message_text = get_campaign_message(lang, campaign_type=campaign_type)

    try:
        target = admin_info.get("entity") or admin_id
        await client.send_message(target, message_text)
        record_outreach(
            target_type="admin_dm",
            target_id=admin_id,
            target_username=admin_username,
            target_name=admin_name,
            source_group_id=source_group_id,
            source_group_title=source_group_title,
            language=lang,
            message_text=message_text,
            status="sent",
            sent_by_bot=bot_key,
            db_path=db_path,
        )
        logger.info(
            "[%s] 📩 Admin DM gönderildi -> @%s (%s) [Grup: %s, Dil: %s]",
            bot_key,
            admin_username or admin_id,
            admin_name,
            source_group_title,
            lang.upper(),
        )
        return True, "sent"

    except PeerFloodError:
        record_outreach(
            target_type="admin_dm",
            target_id=admin_id,
            target_username=admin_username,
            target_name=admin_name,
            source_group_id=source_group_id,
            source_group_title=source_group_title,
            language=lang,
            message_text=message_text,
            status="peer_flood",
            error_message="Telegram PeerFloodError: rate limit reached",
            sent_by_bot=bot_key,
            db_path=db_path,
        )
        logger.warning("[%s] ⚠️ Telegram PeerFloodError: DM limiti aşıldı.", bot_key)
        return False, "peer_flood"

    except (UserPrivacyRestrictedError, UserNotMutualContactError, UserIsBlockedError) as e:
        record_outreach(
            target_type="admin_dm",
            target_id=admin_id,
            target_username=admin_username,
            target_name=admin_name,
            source_group_id=source_group_id,
            source_group_title=source_group_title,
            language=lang,
            message_text=message_text,
            status="privacy_restricted",
            error_message=str(e),
            sent_by_bot=bot_key,
            db_path=db_path,
        )
        logger.debug("[%s] Admin DM gizlilik engeli -> %s: %s", bot_key, admin_id, e)
        return False, "privacy_restricted"

    except FloodWaitError as fwe:
        logger.warning("[%s] ⏳ Telegram FloodWait: %ss bekleniyor...", bot_key, fwe.seconds)
        await asyncio.sleep(fwe.seconds)
        return False, f"flood_wait_{fwe.seconds}"

    except Exception as exc:
        record_outreach(
            target_type="admin_dm",
            target_id=admin_id,
            target_username=admin_username,
            target_name=admin_name,
            source_group_id=source_group_id,
            source_group_title=source_group_title,
            language=lang,
            message_text=message_text,
            status="failed",
            error_message=str(exc),
            sent_by_bot=bot_key,
            db_path=db_path,
        )
        logger.error("[%s] Admin DM başarısız -> %s: %s", bot_key, admin_id, exc)
        return False, f"error_{exc}"


async def send_stars_group_broadcast(
    client: Any,
    chat_id: int,
    chat_title: str,
    chat_username: str,
    bot_key: str,
    db_path: Path = DB_PATH,
    campaign_type: str = "stars",
) -> Tuple[bool, str, str]:
    """
    Send the Stars migration message to a group or channel.
    Detects language, records in outreach log, and handles Telegram errors.
    Returns (success, language, status).
    """
    from telethon.errors import (
        ChannelInvalidError,
        ChannelPrivateError,
        ChatAdminRequiredError,
        FloodWaitError,
        UserBannedInChannelError,
    )

    lang = detect_language(title=chat_title, username=chat_username)
    message_text = get_campaign_message(lang, campaign_type=campaign_type)

    try:
        await client.send_message(chat_id, message_text)
        record_outreach(
            target_type="group",
            target_id=chat_id,
            target_username=chat_username,
            target_name=chat_title,
            source_group_id=chat_id,
            source_group_title=chat_title,
            language=lang,
            message_text=message_text,
            status="sent",
            sent_by_bot=bot_key,
            db_path=db_path,
        )
        logger.info(
            "[%s] 📢 Grup Yayını Başarılı -> %s (%s) [Dil: %s]",
            bot_key,
            chat_title,
            chat_id,
            lang.upper(),
        )
        return True, lang, "sent"

    except FloodWaitError as fwe:
        logger.warning("[%s] ⏳ Telegram FloodWait (%s): %ss bekleniyor...", bot_key, chat_title, fwe.seconds)
        await asyncio.sleep(fwe.seconds)
        return False, lang, f"flood_wait_{fwe.seconds}"

    except (ChannelPrivateError, ChannelInvalidError, ChatAdminRequiredError, UserBannedInChannelError) as perm_err:
        record_outreach(
            target_type="group",
            target_id=chat_id,
            target_username=chat_username,
            target_name=chat_title,
            source_group_id=chat_id,
            source_group_title=chat_title,
            language=lang,
            message_text=message_text,
            status="permission_denied",
            error_message=str(perm_err),
            sent_by_bot=bot_key,
            db_path=db_path,
        )
        return False, lang, "permission_denied"

    except Exception as exc:
        record_outreach(
            target_type="group",
            target_id=chat_id,
            target_username=chat_username,
            target_name=chat_title,
            source_group_id=chat_id,
            source_group_title=chat_title,
            language=lang,
            message_text=message_text,
            status="failed",
            error_message=str(exc),
            sent_by_bot=bot_key,
            db_path=db_path,
        )
        return False, lang, f"error_{exc}"
