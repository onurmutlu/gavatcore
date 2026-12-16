"""Explicitly configured Baron campaigns and persistent Stars orders."""
import asyncio
import json
import logging
import os
import random
import sqlite3
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Union, cast

from core.data_paths import BOT_DB_PATH, CAMPAIGN_DB_PATH, DATA_DIR
from services.telegram.asil_baron.panel_state import (
    read_panel_settings,
    save_group_catalog,
)
from core.growth_campaign import GrowthCampaign
from services.billing.stars_ledger import StarsLedger

CONFIG = Path(__file__).resolve().parents[2] / "config/baron_campaign.json"
DB = CAMPAIGN_DB_PATH
log = logging.getLogger(__name__)
MAX_UPDATE_FAILURES = 3
PERSONA = DATA_DIR / "personas/baron.json"
BOT_DB = BOT_DB_PATH

def get_next_broadcast_interval(configured_interval: int = 480) -> int:
    """Respect the configured interval for both per-group and global scheduling."""
    return max(60, int(configured_interval))


def is_arayis_candidate(title: Optional[str], username: Optional[str] = "") -> bool:
    raw = f"{title} {username or ''}".casefold().replace("ı", "i")
    normalized = "".join(
        char for char in unicodedata.normalize("NFKD", raw)
        if not unicodedata.combining(char)
    )
    return any(term in normalized for term in ("arayis", "tanisma", "eslesme", "sohbet", "dating"))


def selected_writable_arayis_groups() -> set[int]:
    """Fail closed unless the linked panel account still selects a writable candidate."""
    phone = os.getenv("GAVATCORE_SYSTEM_PHONE", "")
    if not phone or not BOT_DB.exists():
        return set()
    try:
        with sqlite3.connect(f"file:{BOT_DB}?mode=ro", uri=True) as connection:
            rows = connection.execute(
                """SELECT g.telegram_group_id, g.group_title, g.group_username
                   FROM tenant_bot_groups g JOIN tenant_bots b ON b.id = g.bot_id
                   WHERE b.phone = ? AND b.is_active = 1 AND b.session_string IS NOT NULL
                     AND g.is_active = 1 AND g.can_send_messages = 1""",
                (phone,),
            ).fetchall()
        return {
            int(group_id) for group_id, title, username in rows
            if is_arayis_candidate(title, username)
        }
    except sqlite3.Error:
        log.exception("Baron seçili grup listesi okunamadı")
        return set()


def approved_persona_messages() -> List[str]:
    """Use Baron's own bank, keeping the requested sign-off."""
    try:
        messages = json.loads(PERSONA.read_text(encoding="utf-8")).get("engaging_messages", [])
    except (OSError, ValueError, TypeError):
        log.warning("Baron hazır mesajları okunamadı; yalnızca satış metinleri kullanılacak")
        return []
    if not isinstance(messages, list):
        return []
    return list(dict.fromkeys(
        item.strip().removesuffix("Bayanlar DM") + "Kızlar DM"
        if item.strip().endswith("Bayanlar DM") else item.strip()
        for item in messages
        if isinstance(item, str) and item.strip().endswith(("Bayanlar DM", "Kızlar DM"))
    ))


def disable_unwritable_group(chat: int) -> None:
    """Stop a known-forbidden destination for the dedicated account only."""
    phone = os.getenv("GAVATCORE_SYSTEM_PHONE", "")
    if not phone:
        return
    with sqlite3.connect(BOT_DB) as connection:
        connection.execute("""UPDATE tenant_bot_groups SET is_active=0, can_send_messages=0
            WHERE telegram_group_id=? AND bot_id IN (SELECT id FROM tenant_bots WHERE phone=?)""",
            (chat, phone))


def is_dedicated_account_paused() -> bool:
    """Fail closed when the dedicated account state cannot be verified."""
    phone = os.getenv("GAVATCORE_SYSTEM_PHONE", "")
    try:
        if not phone:
            raise sqlite3.OperationalError("Dedicated account is not configured")
        with sqlite3.connect(f"file:{BOT_DB}?mode=ro", uri=True) as connection:
            row = connection.execute(
                """SELECT b.automation_paused FROM tenant_bots b JOIN tenants t ON t.id=b.tenant_id
                   WHERE b.phone=? AND t.role='super_admin' AND b.is_active=1 LIMIT 1""",
                (phone,),
            ).fetchone()
        return row is None or bool(row[0])
    except sqlite3.Error:
        log.exception("Baron duraklatma durumu okunamadı; yayın kapatıldı")
        return True


def effective_broadcast(config: Dict[str, Any]) -> Dict[str, Any]:
    """Apply live panel settings without expanding beyond confirmed campaign groups."""
    campaign = dict(config["broadcast"])
    if is_dedicated_account_paused():
        campaign["enabled"] = False
        campaign["groups"] = []
        return campaign
    settings = read_panel_settings()
    if settings is None or "announcements_enabled" not in settings:
        campaign["enabled"] = False
        campaign["groups"] = []
        return campaign
    approved = {group["id"]: group for group in campaign["groups"] if group.get("permission_confirmed") is True}
    try:
        selected = {int(value) for value in settings.get("group_ids", [])}
        interval = max(360, int(settings.get("interval_seconds", 480)))
    except (TypeError, ValueError):
        selected = set()
        interval = 480
    campaign["enabled"] = bool(settings["announcements_enabled"] and selected)
    selected &= selected_writable_arayis_groups()
    campaign["groups"] = [group for group_id, group in approved.items() if group_id in selected]
    campaign["enabled"] = bool(campaign["enabled"] and campaign["groups"])
    campaign["interval_seconds"] = interval
    campaign["use_persona_messages"] = True
    try:
        growth = GrowthCampaign(BOT_DB).settings()
    except sqlite3.Error:
        log.exception("Satış kampanyası ayarları okunamadı; gönderim duraklatıldı")
        campaign["growth_campaign"] = True
        campaign["enabled"] = False
        return campaign
    if growth is not None:
        campaign["growth_campaign"] = True
        campaign["enabled"] = bool(campaign["enabled"] and growth["enabled"])
        campaign["interval_seconds"] = max(interval, growth["interval_minutes"] * 60)
        campaign["persona_messages"] = approved_persona_messages()
        return campaign
    try:
        messages = json.loads(PERSONA.read_text(encoding="utf-8")).get("engaging_messages", [])
        if isinstance(messages, list):
            approved_messages = [
                item.strip() for item in messages
                if isinstance(item, str) and item.strip().endswith("Kızlar DM")
            ]
            if approved_messages:
                campaign["messages"] = list(dict.fromkeys(approved_messages))
    except (OSError, ValueError, TypeError):
        log.warning("Baron persona mesajları okunamadı; kampanya metinleri kullanılacak")
    return campaign


def select_message(messages: Sequence[str], chat: Union[int, str], cursor: int) -> str:
    """Stable shuffled cycle: all messages are used before a repeat in each group."""
    if len(messages) == 2:
        return messages[cursor % 2]
    cycle = cursor // len(messages)
    order = list(range(len(messages)))
    random.Random(f"{chat}:{cycle}").shuffle(order)
    if cycle and len(order) > 1:
        previous = list(range(len(messages)))
        random.Random(f"{chat}:{cycle - 1}").shuffle(previous)
        if order[0] == previous[-1]:
            order[0], order[1] = order[1], order[0]
    return messages[order[cursor % len(messages)]]


def persona_for_group(campaign: Dict[str, Any], chat: int, cursor: int) -> Optional[str]:
    messages = campaign.get("persona_messages") or []
    return select_message(messages, chat, cursor) if messages else None


async def refresh_group_catalog(client: Any) -> None:
    """Publish every joined conversation group for the MiniApp; never auto-select."""
    from telethon.utils import get_peer_id

    groups = []
    async for dialog in client.iter_dialogs():
        if not getattr(dialog, "is_group", False):
            continue
        entity = dialog.entity
        try:
            group_id = int(get_peer_id(entity))
        except (TypeError, ValueError, AttributeError):
            group_id = int(dialog.id)
        banned = getattr(entity, "banned_rights", None)
        default_banned = getattr(entity, "default_banned_rights", None)
        is_admin = bool(getattr(entity, "creator", False) or getattr(entity, "admin_rights", None))
        groups.append({
            "id": group_id,
            "title": getattr(dialog, "name", None) or "İsimsiz grup",
            "username": getattr(entity, "username", None) or "",
            "is_admin": is_admin,
            "can_send_messages": not bool(
                getattr(banned, "send_messages", False)
                or (getattr(default_banned, "send_messages", False) and not is_admin)
            ),
        })
    save_group_catalog(groups)


def load_config(path: Union[str, Path] = CONFIG) -> Dict[str, Any]:
    config: Dict[str, Any] = json.loads(Path(path).read_text(encoding="utf-8"))
    profile_about = config.get("profile_about", "")
    if not isinstance(profile_about, str) or not 1 <= len(profile_about) <= 70:
        raise ValueError("Telegram profil açıklaması 1–70 karakter olmalı")
    if config.get("adaptive", {}).get("enabled"):
        from services.telegram.baron_adaptive import validate_settings
        validate_settings(config["adaptive"])
    campaign = config["broadcast"]
    if campaign["interval_seconds"] < 360:
        raise ValueError("Grup paylaşım aralığı en az 360 saniye olmalı")
    if not 0 <= campaign.get("initial_delay_seconds", 30) <= 3600:
        raise ValueError("İlk gönderim gecikmesi 0–3600 saniye olmalı")
    if campaign.get("send_gap_seconds", 90) < 60:
        raise ValueError("Gruplar arası gönderim aralığı en az 60 saniye olmalı")
    if campaign["enabled"] and (not campaign["groups"] or not campaign["messages"]):
        raise ValueError("İzinli grup listesi ve mesaj seti gerekli")
    for group in campaign["groups"]:
        if group.get("permission_confirmed") is not True:
            raise ValueError("Her grup için paylaşım izni doğrulanmalı")
        if not isinstance(group.get("id"), int) or group["id"] >= 0:
            raise ValueError("Grup ID negatif bir Telegram chat ID olmalı")
    for message in campaign["messages"]:
        if not isinstance(message, str) or not message.strip() or len(message) > 4096:
            raise ValueError("Grup mesajı 1–4096 karakter olmalı")
    for key, product in config["products"].items():
        if not key or not isinstance(product["stars"], int) or product["stars"] < 1:
            raise ValueError("Geçerli ürün ID ve Stars fiyatı gerekli")
        if not 1 <= len(product["title"]) <= 32 or not 1 <= len(product["description"]) <= 255:
            raise ValueError("Ürün başlığı veya açıklaması geçersiz")
        if not 1 <= len(product["content"]) <= 4096:
            raise ValueError("Teslim edilecek metin veya bağlantı gerekli (1–4096 karakter)")
        if "license_days" in product:
            days = product["license_days"]
            if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 3650:
                raise ValueError("license_days 1–3650 arası tam sayı olmalı")
    if config["sales_enabled"] and (not config["products"] or not config["support"]):
        raise ValueError("Satış için ürün ve destek iletişimi gerekli")
    return config


class Store:
    def __init__(self, path: Union[str, Path] = DB) -> None:
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS schedule(chat INTEGER PRIMARY KEY, next_at REAL, cursor INTEGER);
            CREATE TABLE IF NOT EXISTS orders(
                id TEXT PRIMARY KEY, user INTEGER, stars INTEGER, content TEXT,
                created REAL, charge TEXT UNIQUE, delivered INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY, value INTEGER);
            CREATE TABLE IF NOT EXISTS dm_history(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('user','assistant')),
                content TEXT NOT NULL,
                created REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS broadcast_deliveries(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                chat INTEGER NOT NULL,
                message TEXT,
                status TEXT NOT NULL CHECK(status IN ('sent','failed','skipped')),
                error TEXT,
                created REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS creator_leads(
                user_id TEXT PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                stage TEXT NOT NULL DEFAULT 'discovered',
                signals TEXT,
                notes TEXT,
                first_seen REAL NOT NULL,
                last_contacted REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS payment_issues(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                charge TEXT NOT NULL DEFAULT '',
                user INTEGER,
                stars INTEGER,
                reason TEXT NOT NULL,
                refunded INTEGER NOT NULL DEFAULT 0,
                created REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS delivery_state(
                order_id TEXT PRIMARY KEY, attempts INTEGER NOT NULL DEFAULT 0, last_attempt REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS license_grants(
                order_id TEXT PRIMARY KEY, user INTEGER NOT NULL, days INTEGER NOT NULL, granted_at REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS payment_issues_charge ON payment_issues(charge);
            CREATE INDEX IF NOT EXISTS broadcast_deliveries_created
                ON broadcast_deliveries(created DESC);
            CREATE INDEX IF NOT EXISTS dm_history_user_id ON dm_history(user,id);
            CREATE INDEX IF NOT EXISTS creator_leads_stage ON creator_leads(stage);
        """)
        self.ledger = StarsLedger(self.db)
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(orders)")}
        if "license_days" not in columns:  # price and term are fixed when the invoice is created
            with self.db:
                self.db.execute("ALTER TABLE orders ADD COLUMN license_days INTEGER")


    def record_creator_lead(
        self,
        user_id: Union[str, int],
        username: Optional[str] = None,
        first_name: Optional[str] = None,
        signals: Optional[str] = None,
        stage: str = "discovered",
        notes: Optional[str] = None,
    ) -> None:
        now = time.time()
        with self.db:
            self.db.execute(
                """INSERT INTO creator_leads(user_id, username, first_name, stage, signals, notes, first_seen, last_contacted)
                   VALUES(?,?,?,?,?,?,?,?)
                   ON CONFLICT(user_id) DO UPDATE SET
                   username=COALESCE(excluded.username, creator_leads.username),
                   first_name=COALESCE(excluded.first_name, creator_leads.first_name),
                   signals=COALESCE(excluded.signals, creator_leads.signals),
                   last_contacted=excluded.last_contacted""",
                (str(user_id), username, first_name, stage, signals, notes, now, now),
            )

    def get_creator_lead(self, user_id: Union[str, int]) -> Optional[Dict[str, Any]]:
        row = self.db.execute("SELECT * FROM creator_leads WHERE user_id=?", (str(user_id),)).fetchone()
        return dict(row) if row else None

    def update_creator_lead_stage(
        self,
        user_id: Union[str, int],
        stage: str,
        notes: Optional[str] = None,
    ) -> None:
        with self.db:
            if notes:
                self.db.execute(
                    "UPDATE creator_leads SET stage=?, notes=?, last_contacted=? WHERE user_id=?",
                    (stage, notes, time.time(), str(user_id)),
                )
            else:
                self.db.execute(
                    "UPDATE creator_leads SET stage=?, last_contacted=? WHERE user_id=?",
                    (stage, time.time(), str(user_id)),
                )

    def list_creator_leads(self, stage: Optional[str] = None) -> List[Dict[str, Any]]:
        if stage:
            rows = self.db.execute(
                "SELECT * FROM creator_leads WHERE stage=? ORDER BY last_contacted DESC",
                (stage,),
            ).fetchall()
        else:
            rows = self.db.execute(
                "SELECT * FROM creator_leads ORDER BY last_contacted DESC",
            ).fetchall()
        return [dict(row) for row in rows]


    def record_delivery(
        self,
        run_id: Union[str, int],
        chat: Union[str, int],
        message: Optional[str],
        status: str,
        error: Optional[Any] = None,
    ) -> None:
        with self.db:
            self.db.execute(
                """INSERT INTO broadcast_deliveries(run_id,chat,message,status,error,created)
                   VALUES(?,?,?,?,?,?)""",
                (str(run_id), int(chat), (message or "")[:4096], status,
                 (str(error) if error else None), time.time()),
            )

    def delivery_stats(self) -> Dict[str, Any]:
        totals = self.db.execute(
            """SELECT COUNT(*) total, SUM(status='sent') sent,
                      SUM(status='failed') failed, MAX(created) last_attempt_at
               FROM broadcast_deliveries"""
        ).fetchone()
        recent = self.db.execute(
            """SELECT run_id,chat,status,error,created FROM broadcast_deliveries
               ORDER BY id DESC LIMIT 20"""
        ).fetchall()
        return {
            "total": int(totals["total"] or 0),
            "sent": int(totals["sent"] or 0),
            "failed": int(totals["failed"] or 0),
            "last_attempt_at": totals["last_attempt_at"],
            "recent": [dict(row) for row in recent],
        }

    def order(self, user: Union[str, int], product: Dict[str, Any], campaign_id: str = "", product_id: Optional[str] = None) -> str:
        order_id = self.ledger.create_order(user, product, campaign_id=campaign_id, product_id=product_id)
        if product.get("license_days") is not None:
            with self.db:
                self.db.execute("UPDATE orders SET license_days=? WHERE id=?", (product["license_days"], order_id))
        return order_id

    def record_issue(self, charge: str, user: Optional[int], reason: str, stars: Optional[int] = None) -> None:
        """Operator queue (launchers/baron_stars_refund.py --issues); one row per charge and reason."""
        with self.db:
            exists = self.db.execute(
                "SELECT 1 FROM payment_issues WHERE charge=? AND reason=?", (charge, reason)).fetchone()
            if not exists:
                self.db.execute(
                    "INSERT INTO payment_issues(charge,user,stars,reason,created) VALUES(?,?,?,?,?)",
                    (charge, user, stars, reason, time.time()))


    def validate(
        self,
        payment: Dict[str, Any],
        user: Union[str, int],
        checkout: bool = False,
    ) -> Optional[sqlite3.Row]:
        row = self.db.execute("SELECT * FROM orders WHERE id=?", (payment.get("invoice_payload"),)).fetchone()
        if not row:
            return None
        row_user = row["user"] if ("user" in row.keys() and row["user"] is not None) else row["user_id"]
        row_stars = row["stars"] if ("stars" in row.keys() and row["stars"] is not None) else row["price_xtr"]
        row_created = row["created"] if ("created" in row.keys() and row["created"] is not None) else row["created_at"]
        row_charge = row["charge"] if "charge" in row.keys() else None

        if int(row_user) != int(user) or payment.get("currency") != "XTR" or int(payment.get("total_amount", 0)) != int(row_stars):
            return None
        if checkout and (row_charge or time.time() - float(row_created) > 3600):
            return None
        return cast(sqlite3.Row, row)

    def dm_context(
        self,
        user: Union[str, int],
        limit: int = 24,
    ) -> List[Dict[str, Any]]:
        rows = self.db.execute(
            "SELECT role,content FROM dm_history WHERE user=? ORDER BY id DESC LIMIT ?",
            (str(user), limit),
        ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def add_dm(
        self,
        user: Union[str, int],
        role: str,
        content: str,
        retention_days: int = 30,
        max_messages: int = 40,
    ) -> None:
        if role not in ("user", "assistant"):
            raise ValueError("DM rolü user veya assistant olmalı")
        with self.db:
            self.db.execute(
                "INSERT INTO dm_history(user,role,content,created) VALUES(?,?,?,?)",
                (str(user), role, content[:4000], time.time()),
            )
            self.db.execute(
                "DELETE FROM dm_history WHERE created<?",
                (time.time() - retention_days * 86400,),
            )
            self.db.execute(
                "DELETE FROM dm_history WHERE user=? AND id NOT IN "
                "(SELECT id FROM dm_history WHERE user=? ORDER BY id DESC LIMIT ?)",
                (str(user), str(user), max_messages),
            )


async def send_manual_broadcast(
    client: Any,
    config: Dict[str, Any],
    store: Store,
    request_id: Union[str, int],
) -> None:
    """Send one fail-closed test pass to the currently selected approved groups."""
    from telethon.errors import FloodWaitError, ChatWriteForbiddenError, UserBannedInChannelError
    campaign = effective_broadcast(config)
    # A manual test may run while recurring announcements are off, but targets
    # still come exclusively from the approved, selected and writable set.
    settings = read_panel_settings() or {}
    if not settings.get("group_ids"):
        return
    if not campaign["groups"]:
        return
    gap = max(60, int(campaign.get("send_gap_seconds", 90)))
    for index, group in enumerate(campaign["groups"]):
        chat = int(group["id"])
        row = store.db.execute("SELECT cursor FROM schedule WHERE chat=?", (chat,)).fetchone()
        cursor = int(row["cursor"] if row else 0)
        text = select_message(campaign["messages"], chat, cursor)
        promotion = None
        try:
            entity = await client.get_entity(chat)
            if not (getattr(entity, "megagroup", False) or entity.__class__.__name__ == "Chat"):
                raise ValueError("Hedef bir grup değil")
            latest = effective_broadcast(config)
            if chat not in {item["id"] for item in latest["groups"]}:
                store.record_delivery(request_id, chat, text, "skipped", "Grup artık seçili değil")
                continue
            if latest.get("growth_campaign"):
                promotion = GrowthCampaign(BOT_DB).prepare(
                    chat, group_title=group.get("title"),
                    persona_text=persona_for_group(latest, chat, cursor),
                )
                if promotion is None:
                    store.record_delivery(request_id, chat, None, "skipped", "Satış kampanyası duraklatıldı veya saat/aralık/limit uygun değil")
                    continue
                text = promotion["text"]
            await client.send_message(entity, text)
            if promotion:
                GrowthCampaign(BOT_DB).finish(promotion["id"], "sent")
            store.record_delivery(request_id, chat, text, "sent")
            with store.db:
                store.db.execute(
                    """INSERT INTO schedule(chat,next_at,cursor) VALUES(?,?,?)
                       ON CONFLICT(chat) DO UPDATE SET cursor=excluded.cursor,
                       next_at=MAX(schedule.next_at,excluded.next_at)""",
                    (chat, time.time() + campaign["interval_seconds"], cursor + 1),
                )
        except FloodWaitError as exc:
            if promotion:
                GrowthCampaign(BOT_DB).finish(promotion["id"], "failed", "FloodWait")
            store.record_delivery(request_id, chat, text, "failed", f"FloodWait {int(exc.seconds)} saniye")
            with store.db:
                store.db.execute("INSERT OR REPLACE INTO state VALUES('campaign_next_send',?)",
                                 (int(time.time() + exc.seconds),))
            break
        except (ChatWriteForbiddenError, UserBannedInChannelError) as exc:
            if promotion:
                GrowthCampaign(BOT_DB).finish(promotion["id"], "failed", type(exc).__name__)
            disable_unwritable_group(chat)
            store.record_delivery(request_id, chat, text, "failed", type(exc).__name__)
        except Exception as exc:
            # Leave ambiguous network outcomes reserved; never retry immediately.
            store.record_delivery(request_id, chat, text, "failed", type(exc).__name__)
        if index < len(campaign["groups"]) - 1:
            await asyncio.sleep(gap)


async def broadcast(
    client: Any,
    config: Dict[str, Any],
    store: Store,
    dry_run: bool = False,
    engine: Optional[Any] = None,
    generate: Optional[Any] = None,
) -> None:
    from telethon.errors import FloodWaitError, ChatWriteForbiddenError, UserBannedInChannelError
    if dry_run:
        return
    last_catalog_refresh = 0.0
    while True:
        campaign = effective_broadcast(config)
        if time.monotonic() - last_catalog_refresh >= 900:
            try:
                await refresh_group_catalog(client)
            except Exception as exc:
                log.warning("Baron grup kataloğu güncellenemedi: %s", type(exc).__name__)
            last_catalog_refresh = time.monotonic()
        now = time.time()
        with store.db:
            store.db.execute("INSERT OR REPLACE INTO state VALUES('campaign_heartbeat',?)", (int(now),))
            store.db.execute("INSERT OR REPLACE INTO state VALUES('campaign_panel_version',1)")
        request = store.db.execute(
            "SELECT value FROM state WHERE key='manual_broadcast_request'"
        ).fetchone()
        processed = store.db.execute(
            "SELECT value FROM state WHERE key='manual_broadcast_processed'"
        ).fetchone()
        if request and (not processed or int(request["value"]) > int(processed["value"])):
            request_id = int(request["value"])
            # Reserve before network I/O so a restart never duplicates the test run.
            with store.db:
                store.db.execute(
                    "INSERT OR REPLACE INTO state VALUES('manual_broadcast_processed',?)",
                    (request_id,),
                )
            await send_manual_broadcast(client, config, store, request_id)
        if not campaign["enabled"] or not campaign["groups"]:
            await asyncio.sleep(30)
            continue
        initial_delay = campaign.get("initial_delay_seconds", 30)
        send_gap = campaign.get("send_gap_seconds", 90)
        global_row = store.db.execute(
            "SELECT value FROM state WHERE key='campaign_next_send'"
        ).fetchone()
        if global_row and global_row["value"] > now:
            await asyncio.sleep(min(30, global_row["value"] - now))
            continue
        sent_this_pass = False
        scheduled_at = {row["chat"]: row["next_at"] for row in store.db.execute("SELECT chat,next_at FROM schedule")}
        # Serve oldest due destinations first; a long group list must not starve
        # its tail when the global gap is longer than one group's repeat cycle.
        ordered_groups = sorted(campaign["groups"], key=lambda item: scheduled_at.get(item["id"], now))
        for index, group in enumerate(ordered_groups):
            current = effective_broadcast(config)
            if not current["enabled"] or group["id"] not in {item["id"] for item in current["groups"]}:
                continue
            chat = group["id"]
            row = store.db.execute("SELECT * FROM schedule WHERE chat=?", (chat,)).fetchone()
            now = time.time()
            if row is None:
                # Stagger a new campaign so startup cannot blast every group at once.
                stagger_gap = get_next_broadcast_interval(send_gap)
                with store.db:
                    store.db.execute(
                        "INSERT INTO schedule VALUES(?,?,?)",
                        (chat, now + initial_delay + index * stagger_gap, 0),
                    )
                continue
            if row and row["next_at"] > now:
                continue
            cursor = row["cursor"] if row else 0
            # Reserve before sending: a restart or uncertain network result must not spam.
            next_chat_interval = get_next_broadcast_interval(campaign.get("interval_seconds", 480))
            with store.db:
                store.db.execute("INSERT OR REPLACE INTO schedule VALUES(?,?,?)",
                                 (chat, now + next_chat_interval, cursor))
            promotion = None
            try:
                entity = await client.get_entity(chat)
                if not (getattr(entity, "megagroup", False) or entity.__class__.__name__ == "Chat"):
                    raise ValueError("Hedef bir grup değil")
                latest = effective_broadcast(config)
                if not latest["enabled"] or chat not in {item["id"] for item in latest["groups"]}:
                    continue
                if latest.get("growth_campaign"):
                    promotion = GrowthCampaign(BOT_DB).prepare(
                        chat, group_title=group.get("title"),
                        persona_text=persona_for_group(latest, chat, cursor),
                    )
                    if promotion is None:
                        # Recheck window/budget without delaying the first eligible post for hours.
                        with store.db:
                            store.db.execute("UPDATE schedule SET next_at=? WHERE chat=?", (time.time()+60, chat))
                        continue
                    await client.send_message(entity, promotion["text"])
                    GrowthCampaign(BOT_DB).finish(promotion["id"], "sent")
                    store.record_delivery(f"auto-{int(now)}", chat, promotion["text"], "sent")
                elif config.get("adaptive", {}).get("enabled") and not campaign.get("use_persona_messages"):
                    from services.telegram.baron_adaptive import recent_context
                    if engine is None or generate is None:
                        raise ValueError("Adaptif motor veya GPT üreticisi eksik")
                    context = await recent_context(client, entity, config["adaptive"])
                    selection = await engine.choose(chat, context, generate)
                    if selection is None:
                        log.info("Baron paylaşımı atlandı: bağlam/üretim uygun değil, chat=%s", chat)
                        continue
                    sent = await client.send_message(entity, selection.text)
                    engine.record_sent(chat, sent.id, selection)
                else:
                    text = (
                        select_message(campaign["messages"], chat, cursor)
                        if campaign.get("use_persona_messages")
                        else campaign["messages"][cursor % len(campaign["messages"])]
                    )
                    await client.send_message(entity, text)
                    store.record_delivery(f"auto-{int(now)}", chat, text, "sent")
                next_send_gap = get_next_broadcast_interval(send_gap)
                with store.db:
                    store.db.execute("UPDATE schedule SET cursor=? WHERE chat=?", (cursor + 1, chat))
                    store.db.execute(
                        "INSERT OR REPLACE INTO state VALUES('campaign_next_send',?)",
                        (int(time.time() + next_send_gap),),
                    )
                sent_this_pass = True
            except FloodWaitError as exc:
                if promotion:
                    GrowthCampaign(BOT_DB).finish(promotion["id"], "failed", "FloodWait")
                store.record_delivery(f"auto-{int(now)}", chat, "", "failed", f"FloodWait {int(exc.seconds)} saniye")
                with store.db:
                    store.db.execute("UPDATE schedule SET next_at=MAX(next_at,?)", (time.time() + exc.seconds,))
                    store.db.execute("INSERT OR REPLACE INTO state VALUES('campaign_next_send',?)",
                                     (int(time.time() + exc.seconds),))
                await asyncio.sleep(exc.seconds)
            except (ChatWriteForbiddenError, UserBannedInChannelError) as exc:
                if promotion:
                    GrowthCampaign(BOT_DB).finish(promotion["id"], "failed", type(exc).__name__)
                disable_unwritable_group(chat)
                store.record_delivery(f"auto-{int(now)}", chat, "", "failed", type(exc).__name__)
            except Exception as exc:
                store.record_delivery(f"auto-{int(now)}", chat, "", "failed", type(exc).__name__)
                log.warning("Baron grup gönderimi başarısız: chat=%s error=%s", chat, type(exc).__name__)
            if sent_this_pass:
                break
        await asyncio.sleep(30)


def campaign_report(config: Dict[str, Any], store: Store) -> Dict[str, Any]:
    campaign = config["broadcast"]
    source_rows = store.db.execute(
        "SELECT source, COUNT(*) count, COALESCE(SUM(replies),0) replies, "
        "COALESCE(SUM(negative),0) negative FROM adaptive_posts GROUP BY source"
    ).fetchall()
    schedules = store.db.execute(
        "SELECT COUNT(*) total, SUM(CASE WHEN cursor>0 THEN 1 ELSE 0 END) touched, "
        "MIN(next_at) next_at FROM schedule"
    ).fetchone()
    recent = store.db.execute(
        "SELECT chat,message,source,template_id,topic,sent,replies,negative "
        "FROM adaptive_posts ORDER BY sent DESC LIMIT 10"
    ).fetchall()
    heartbeat_row = store.db.execute(
        "SELECT value FROM state WHERE key='campaign_heartbeat'"
    ).fetchone()
    heartbeat = heartbeat_row["value"] if heartbeat_row else None
    dm_row = store.db.execute(
        "SELECT COUNT(*) messages, COUNT(DISTINCT user) users FROM dm_history"
    ).fetchone()
    return {
        "enabled": campaign["enabled"],
        "active": bool(campaign["enabled"] and heartbeat and time.time() - heartbeat < 90),
        "last_heartbeat_at": heartbeat,
        "configured_groups": len(campaign["groups"]),
        "interval_seconds": campaign["interval_seconds"],
        "send_gap_seconds": campaign.get("send_gap_seconds", 90),
        "scheduled_groups": schedules["total"] or 0,
        "groups_with_successful_posts": schedules["touched"] or 0,
        "next_scheduled_at": schedules["next_at"],
        "sources": {row["source"]: {"posts": row["count"], "replies": row["replies"], "negative": row["negative"]} for row in source_rows},
        "dm_memory": {"users": dm_row["users"], "messages": dm_row["messages"]},
        "recent_posts": [dict(row) for row in recent],
    }


class StarsShop:
    DELIVERY_RETRY_SECONDS = 300
    MAX_DELIVERY_ATTEMPTS = 5

    def __init__(self, api: Callable[..., Any], config: Dict[str, Any], store: Store,
                 licenses: Optional[Any] = None) -> None:
        self.api, self.config, self.store, self.licenses = api, config, store, licenses
        if licenses is None and any("license_days" in p for p in config["products"].values()):
            raise ValueError("license_days olan ürünler için lisans yöneticisi gerekli")

    # -- fulfilment -------------------------------------------------------------------------
    def _note_failure(self, order_id: str, now: float) -> int:
        """Counts a failed fulfilment attempt; hands the order to the operator at the limit."""
        with self.store.db:
            self.store.db.execute(
                "INSERT INTO delivery_state(order_id,attempts,last_attempt) VALUES(?,1,?) "
                "ON CONFLICT(order_id) DO UPDATE SET attempts=attempts+1, last_attempt=excluded.last_attempt",
                (order_id, now))
        attempts = self.store.db.execute(
            "SELECT attempts FROM delivery_state WHERE order_id=?", (order_id,)).fetchone()[0]
        if attempts >= self.MAX_DELIVERY_ATTEMPTS:
            order = self.store.db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            self.store.record_issue(order["charge"] or "", order["user"], "delivery_failed", order["stars"])
        return attempts

    async def fulfill(self, order_id: str, now: Optional[float] = None) -> bool:
        """Grants the license (once) and delivers the content (once). Never raises."""
        now = time.time() if now is None else now
        db = self.store.db
        row = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not row or not row["charge"] or row["status"] == "refunded":
            return False
        try:
            days = row["license_days"]
            if days is not None and not db.execute(
                    "SELECT 1 FROM license_grants WHERE order_id=?", (order_id,)).fetchone():
                self.licenses.extend_license(row["user"], days)
                with db:
                    db.execute("INSERT OR IGNORE INTO license_grants VALUES(?,?,?,?)",
                               (order_id, row["user"], days, now))
            await self.deliver(row)
        except Exception as exc:
            # Never log the exception text: Bot API errors can carry request URLs with the token.
            log.error("Sipariş tamamlanamadı (%s): %s", order_id, type(exc).__name__)
            self._note_failure(order_id, now)
            return False
        with db:
            db.execute("DELETE FROM delivery_state WHERE order_id=?", (order_id,))
        return True

    async def redeliver(self, now: Optional[float] = None) -> None:
        """Retries paid orders whose license or delivery failed earlier, with a delay and a limit."""
        now = time.time() if now is None else now
        rows = self.store.db.execute(
            "SELECT o.id FROM orders o LEFT JOIN delivery_state d ON d.order_id=o.id "
            "WHERE o.charge IS NOT NULL AND o.status!='refunded' "
            "AND (o.delivered=0 OR (o.license_days IS NOT NULL AND NOT EXISTS "
            "(SELECT 1 FROM license_grants g WHERE g.order_id=o.id))) "
            "AND (d.order_id IS NULL OR (d.attempts<? AND ?-d.last_attempt>=?))",
            (self.MAX_DELIVERY_ATTEMPTS, now, self.DELIVERY_RETRY_SECONDS)).fetchall()
        for row in rows:
            await self.fulfill(row["id"], now)

    async def deliver(self, row: Union[sqlite3.Row, Dict[str, Any]]) -> None:
        if row["delivered"]:
            return
        await self.api("sendMessage", chat_id=row["user"], text=row["content"], protect_content=True)
        self.store.ledger.mark_delivered(row["id"])

    # -- refunds ----------------------------------------------------------------------------
    def _revoke_license(self, user_id: int, product_id: str, order_id: str) -> None:
        grant = self.store.db.execute("SELECT 1 FROM license_grants WHERE order_id=?", (order_id,)).fetchone()
        if not grant or self.licenses is None:
            return  # nothing was ever granted for this order
        try:
            self.licenses.deactivate_license(user_id)
        except Exception as exc:
            self.store.record_issue(self._charge_of(order_id), user_id, "license_revoke_failed")
            raise exc

    def _charge_of(self, order_id: str) -> str:
        row = self.store.db.execute("SELECT charge FROM orders WHERE id=?", (order_id,)).fetchone()
        return (row["charge"] if row else "") or ""

    async def refund(self, charge_id: str, reason: str = "customer_request") -> bool:
        """True when Telegram refunded the Stars now, False if it was refunded before.
        Raises ValueError for a charge this shop has never seen."""
        db = self.store.db
        if db.execute("SELECT 1 FROM payments WHERE telegram_payment_charge_id=?", (charge_id,)).fetchone():
            result = await self.store.ledger.process_refund(
                charge_id, reason=reason, api_caller=self.api, on_license_revoke=self._revoke_license)
            return result.get("status") == "refunded"
        issue = db.execute("SELECT user, refunded FROM payment_issues WHERE charge=? AND charge!='' "
                           "ORDER BY id LIMIT 1", (charge_id,)).fetchone()
        if not issue or issue["user"] is None:
            raise ValueError(f"Bilinmeyen ödeme: {charge_id}")
        if db.execute("SELECT 1 FROM payment_issues WHERE charge=? AND refunded=1", (charge_id,)).fetchone():
            return False
        await self.api("refundStarPayment", user_id=int(issue["user"]), telegram_payment_charge_id=charge_id)
        with db:
            db.execute("UPDATE payment_issues SET refunded=1 WHERE charge=?", (charge_id,))
        return True

    # -- updates ----------------------------------------------------------------------------
    async def handle_payment(self, payment: Dict[str, Any], user: int) -> None:
        charge = payment.get("telegram_payment_charge_id") or ""
        stars = payment.get("total_amount")
        db = self.store.db
        row = self.store.validate(payment, user)
        if not row:
            self.store.record_issue(charge, user, "no_matching_order", stars)
            return
        if row["charge"] and row["charge"] != charge:
            self.store.record_issue(charge, user, "order_has_other_charge", stars)
            return
        other = db.execute("SELECT order_id FROM payments WHERE telegram_payment_charge_id=?", (charge,)).fetchone()
        if other and other["order_id"] != row["id"]:
            self.store.record_issue(charge, user, "charge_used_by_other_order", stars)
            return
        applied = self.store.ledger.apply_successful_payment(payment, user, duration_days=row["license_days"])
        order_id = applied.get("order_id") or row["id"]
        await self.fulfill(order_id)

    async def update(self, update: Dict[str, Any]) -> None:
        query = update.get("pre_checkout_query")
        if query:
            valid = self.config["sales_enabled"] and self.store.validate(query, query["from"]["id"], checkout=True)
            await self.api("answerPreCheckoutQuery", pre_checkout_query_id=query["id"], ok=bool(valid),
                           **({} if valid else {"error_message": "Sipariş geçersiz veya süresi doldu. /shop ile yeniden dene."}))
            return
        message = update.get("message", {})
        if message.get("chat", {}).get("type") != "private" or message.get("from", {}).get("is_bot"):
            return
        user = message["from"]["id"]
        payment = message.get("successful_payment")
        if payment:
            await self.handle_payment(payment, user)
            return

        text = message.get("text", "")
        command, _, argument = text.partition(" ")
        command = command.split("@")[0]

        if command == "/start":
            self.store.ledger.track_event("bot_started", user_id=user)
        elif command in ("/shop", "/katalog", "/magaza"):
            self.store.ledger.track_event("offer_viewed", user_id=user)

        if command == "/paysupport":
            reply = self.config["support"] or "Satış henüz açık değil."
        elif command == "/orders":
            rows = self.store.db.execute("SELECT * FROM orders WHERE user=? AND charge IS NOT NULL", (user,)).fetchall()
            for row in rows:
                await self.fulfill(row["id"])
            reply = "Ödenmiş siparişlerin kontrol edildi." if rows else "Ödenmiş siparişin bulunmuyor."
        elif command == "/buy" and self.config["sales_enabled"]:
            arg = argument.strip()
            product = self.config["products"].get(arg)
            if product:
                payload = self.store.order(user, product, campaign_id="shop", product_id=arg)
                await self.api("sendInvoice", chat_id=user, title=product["title"],
                               description=product["description"], payload=payload, currency="XTR",
                               prices=[{"label": product["title"], "amount": product["stars"]}],
                               start_parameter="shop")
                return
            reply = "Ürün bulunamadı. /shop ile kataloğa bakabilirsin."

        else:
            self.store.ledger.track_event("offer_viewed", user_id=user)
            reply = f"{self.config.get('shop_title', 'Baron içerik mağazası')}. Destek: /paysupport · Siparişler: /orders\n"
            reply += "\n".join(f"{p['title']} — {p['stars']} ⭐ · /buy {key}" for key, p in self.config["products"].items()) if self.config["sales_enabled"] else "Satış henüz açık değil."
        await self.api("sendMessage", chat_id=user, text=reply)


async def process_update(shop: StarsShop, update: Dict[str, Any], failures: Dict[Any, int]) -> None:
    """Runs one update. Raises (so the poller retries) until MAX_UPDATE_FAILURES, then records the
    update for the operator and returns, so one poison update cannot block every later payment."""
    key = update.get("update_id")
    try:
        await shop.update(update)
    except Exception as exc:
        failures[key] = failures.get(key, 0) + 1
        if failures[key] < MAX_UPDATE_FAILURES:
            raise
        failures.pop(key, None)
        message = update.get("message") or {}
        payment = message.get("successful_payment") or {}
        shop.store.record_issue(payment.get("telegram_payment_charge_id") or "",
                                (message.get("from") or {}).get("id"),
                                f"update_failed:{type(exc).__name__}", payment.get("total_amount"))
        log.error("Güncelleme atlandı (%s): %s", key, type(exc).__name__)
        return
    failures.pop(key, None)
