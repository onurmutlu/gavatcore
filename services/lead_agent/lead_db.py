"""Showgirl Lead Agent & Sales Automation Database.

Stores detected leads, outreach logs, customizable pitch templates, and agent settings.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("gavatcore.lead_agent.db")

DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "showgirl_leads.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_user_id INTEGER UNIQUE,
    username TEXT,
    first_name TEXT,
    group_id INTEGER,
    group_title TEXT,
    detected_category TEXT NOT NULL DEFAULT 'GENERAL', -- CAM_SHOW, ARCHIVE_MEDIA, VIP_GROUP, CUSTOM_REQUEST
    confidence_score INTEGER NOT NULL DEFAULT 50,      -- 0-100
    detected_message TEXT,
    status TEXT NOT NULL DEFAULT 'discovered',          -- discovered, qualified, contacted, replied, interested, converted, rejected, blacklisted
    notes TEXT,
    last_contact_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_leads_username ON leads(username);
CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);
CREATE INDEX IF NOT EXISTS idx_leads_confidence ON leads(confidence_score);

CREATE TABLE IF NOT EXISTS outreach_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    channel TEXT NOT NULL DEFAULT 'telegram_dm',
    message_text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'sent', -- sent, failed, delivered, replied
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS pitch_templates (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL, -- CAM_SHOW, ARCHIVE_MEDIA, VIP_GROUP, GENERAL
    subject TEXT,
    body TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS agent_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    description TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

DEFAULT_TEMPLATES = [
    {
        "id": "tpl_archive_seller",
        "name": "Arşiv & Video Satıcısı Şablonu",
        "category": "ARCHIVE_MEDIA",
        "subject": "Otomatik Arşiv Teslimatı ve Stars Satış Botu",
        "body": "Selam {name} canım 💕 Grupta arşiv/video ilanını gördüm.\n\nSürekli IBAN istemek, sahte dekontlarla uğraşmak ve boş yapan yüzlerce kişiyle yazışmak yerine; müşterilerinin Telegram Stars ile tek tıkla ödeme yapıp içeriklerini otomatik teslim aldığı kendi satış botunu kurmak ister misin? 🤖✨\n\nSen uyurken bile botun satış yapar, parayı toplar, videoları teslim eder. 5 dakikada kurup anahtar teslim kullanabiliyorsun. İncelemek istersen örnek botu ve paneli atayım mı? 💎",
    },
    {
        "id": "tpl_cam_show",
        "name": "Görüntülü Şovcu Şablonu",
        "category": "CAM_SHOW",
        "subject": "Görüntülü Şov Randevu & Ön Ödeme Botu",
        "body": "Merhaba {name} tatlım, grupta ilanına denk geldim 🌸\n\nShow öncesi 'önce aç sonra atayım' diyen beleşçilerle veya sahte dekont atanlarla uğraşmaktan bıkmadın mı? Kendi adına çalışan şık bir sekreter botun olsa; seans ücretini Stars/otomatik tahsil edip randevunu oluştursa işin %90 kolaylaşmaz mıydı? 📲👑\n\nBoş yapanlar elenir, sadece gerçek müşteriler sana ulaşır. Detayları ve demo botu görmek ister misin?",
    },
    {
        "id": "tpl_vip_group",
        "name": "VIP Grup & Kanal Yöneticisi Şablonu",
        "category": "VIP_GROUP",
        "subject": "Otomatik VIP Kanal Abonelik Sistemi",
        "body": "Selamlar {name} ✨ VIP grup ilanını inceledim.\n\nAbonelik süresi bitenleri tek tek takip edip gruptan atmakla veya her ay IBAN göndermekle uğraşma. GavatCore botu ile VIP kanalına girmek isteyenler ödemeyi bota yapar, bot otomatik gruba alır ve süresi bitince otomatik çıkarır. 🚀\n\nTamamen otomatik gelir sistemi! Denemek ister misin?",
    },
    {
        "id": "tpl_general",
        "name": "Genel Creator & Model Şablonu",
        "category": "GENERAL",
        "subject": "Kendi Satış Botun ile %100 Otomatik Satış",
        "body": "Selam {name} 💫 Telegram'da içerik ve hizmet satışı yaptığını gördüm.\n\nTüm satış sürecini otomatikleştiren, IBAN kontrolü ve manuel teslimat derdini bitiren GavatCore Satış Botunu duydun mu? Kendi markanla çalışan botun ile müşterilerin anında alışveriş yapsın. 5 dakikada hazır! Detayları paylaşmamı ister misin? 🌟",
    },
]

DEFAULT_SETTINGS = {
    "auto_dm_enabled": "false",
    "daily_dm_limit": "25",
    "cooldown_seconds": "180",
    "min_confidence_score": "60",
    "sales_bot_link": "https://t.me/gawatbababot/",
    "pitch_tone": "friendly_professional",
}


class LeadDatabase:
    """Manages SQLite storage for showgirl leads and sales outreach."""

    def __init__(self, db_path: Optional[Union[Path, str]] = None) -> None:
        self.db_path = Path(db_path if db_path is not None else DEFAULT_DB_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.executescript(SCHEMA)

            # Insert default templates if not exist
            for tpl in DEFAULT_TEMPLATES:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO pitch_templates (id, name, category, subject, body, is_active)
                    VALUES (?, ?, ?, ?, ?, 1)
                    """,
                    (tpl["id"], tpl["name"], tpl["category"], tpl["subject"], tpl["body"]),
                )

            # Insert default settings if not exist
            for key, val in DEFAULT_SETTINGS.items():
                conn.execute(
                    """
                    INSERT OR IGNORE INTO agent_settings (key, value)
                    VALUES (?, ?)
                    """,
                    (key, val),
                )

    def upsert_lead(
        self,
        telegram_user_id: Optional[int],
        username: Optional[str],
        first_name: Optional[str],
        group_id: Optional[int],
        group_title: Optional[str],
        detected_category: str,
        confidence_score: int,
        detected_message: str,
        notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Insert or update lead with latest message and score."""
        with self._conn() as conn:
            # Check existing by telegram_user_id or username
            existing = None
            if telegram_user_id:
                existing = conn.execute(
                    "SELECT * FROM leads WHERE telegram_user_id = ?", (telegram_user_id,)
                ).fetchone()
            elif username:
                clean_user = username.lstrip("@").lower()
                existing = conn.execute(
                    "SELECT * FROM leads WHERE LOWER(REPLACE(username, '@', '')) = ?",
                    (clean_user,),
                ).fetchone()

            now = datetime.now(timezone.utc).isoformat()

            if existing:
                lead_id = existing["id"]
                # Keep the highest confidence score
                new_score = max(existing["confidence_score"], confidence_score)
                conn.execute(
                    """
                    UPDATE leads
                    SET username = COALESCE(?, username),
                        first_name = COALESCE(?, first_name),
                        group_id = COALESCE(?, group_id),
                        group_title = COALESCE(?, group_title),
                        detected_category = ?,
                        confidence_score = ?,
                        detected_message = ?,
                        notes = COALESCE(?, notes),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        username,
                        first_name,
                        group_id,
                        group_title,
                        detected_category,
                        new_score,
                        detected_message,
                        notes,
                        now,
                        lead_id,
                    ),
                )
            else:
                cursor = conn.execute(
                    """
                    INSERT INTO leads (
                        telegram_user_id, username, first_name, group_id, group_title,
                        detected_category, confidence_score, detected_message, status, notes,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'discovered', ?, ?, ?)
                    """,
                    (
                        telegram_user_id,
                        username,
                        first_name,
                        group_id,
                        group_title,
                        detected_category,
                        confidence_score,
                        detected_message,
                        notes,
                        now,
                        now,
                    ),
                )
                lead_id = cursor.lastrowid

            row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
            return dict(row)

    def get_leads(
        self,
        status: Optional[str] = None,
        category: Optional[str] = None,
        min_score: int = 0,
        search: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        query = "SELECT * FROM leads WHERE confidence_score >= ?"
        params: List[Any] = [min_score]

        if status and status != "all":
            query += " AND status = ?"
            params.append(status)

        if category and category != "all":
            query += " AND detected_category = ?"
            params.append(category)

        if search:
            query += " AND (username LIKE ? OR first_name LIKE ? OR group_title LIKE ? OR detected_message LIKE ?)"
            s = f"%{search}%"
            params.extend([s, s, s, s])

        query += " ORDER BY updated_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        with self._conn() as conn:
            rows = conn.execute(query, params).fetchall()
            return [dict(r) for r in rows]

    def get_lead(self, lead_id: int) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
            return dict(row) if row else None

    def update_lead_status(
        self, lead_id: int, status: str, notes: Optional[str] = None
    ) -> bool:
        now = datetime.now(timezone.utc).isoformat()
        with self._conn() as conn:
            if notes is not None:
                cursor = conn.execute(
                    "UPDATE leads SET status = ?, notes = ?, updated_at = ? WHERE id = ?",
                    (status, notes, now, lead_id),
                )
            else:
                cursor = conn.execute(
                    "UPDATE leads SET status = ?, updated_at = ? WHERE id = ?",
                    (status, now, lead_id),
                )
            return cursor.rowcount > 0

    def record_outreach(
        self, lead_id: int, message_text: str, channel: str = "telegram_dm", status: str = "sent"
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._conn() as conn:
            cursor = conn.execute(
                """
                INSERT INTO outreach_logs (lead_id, channel, message_text, status, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (lead_id, channel, message_text, status, now),
            )
            # Update lead last_contact_at and status if it was discovered/qualified
            conn.execute(
                """
                UPDATE leads
                SET status = CASE WHEN status IN ('discovered', 'qualified') THEN 'contacted' ELSE status END,
                    last_contact_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (now, now, lead_id),
            )
            return cursor.lastrowid

    def get_outreach_logs(self, lead_id: Optional[int] = None, limit: int = 50) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            if lead_id:
                rows = conn.execute(
                    "SELECT * FROM outreach_logs WHERE lead_id = ? ORDER BY id DESC LIMIT ?",
                    (lead_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT o.*, l.username, l.first_name, l.detected_category
                    FROM outreach_logs o
                    JOIN leads l ON o.lead_id = l.id
                    ORDER BY o.id DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    def get_templates(self) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM pitch_templates ORDER BY id ASC").fetchall()
            return [dict(r) for r in rows]

    def update_template(self, template_id: str, body: str, subject: Optional[str] = None) -> bool:
        now = datetime.now(timezone.utc).isoformat()
        with self._conn() as conn:
            cursor = conn.execute(
                """
                UPDATE pitch_templates
                SET body = ?, subject = COALESCE(?, subject), updated_at = ?
                WHERE id = ?
                """,
                (body, subject, now, template_id),
            )
            return cursor.rowcount > 0

    def get_settings(self) -> Dict[str, str]:
        with self._conn() as conn:
            rows = conn.execute("SELECT key, value FROM agent_settings").fetchall()
            return {r["key"]: r["value"] for r in rows}

    def update_setting(self, key: str, value: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO agent_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, now),
            )

    def get_statistics(self) -> Dict[str, Any]:
        with self._conn() as conn:
            total_leads = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
            discovered = conn.execute("SELECT COUNT(*) FROM leads WHERE status = 'discovered'").fetchone()[0]
            contacted = conn.execute("SELECT COUNT(*) FROM leads WHERE status = 'contacted'").fetchone()[0]
            replied = conn.execute("SELECT COUNT(*) FROM leads WHERE status = 'replied'").fetchone()[0]
            interested = conn.execute("SELECT COUNT(*) FROM leads WHERE status = 'interested'").fetchone()[0]
            converted = conn.execute("SELECT COUNT(*) FROM leads WHERE status = 'converted'").fetchone()[0]
            blacklisted = conn.execute("SELECT COUNT(*) FROM leads WHERE status = 'blacklisted'").fetchone()[0]

            # Category distribution
            cat_rows = conn.execute(
                "SELECT detected_category, COUNT(*) as cnt FROM leads GROUP BY detected_category"
            ).fetchall()
            categories = {r["detected_category"]: r["cnt"] for r in cat_rows}

            # Today contacted count
            today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            today_contacted = conn.execute(
                "SELECT COUNT(*) FROM outreach_logs WHERE created_at LIKE ?",
                (f"{today_utc}%",),
            ).fetchone()[0]

            settings = self.get_settings()
            daily_limit = int(settings.get("daily_dm_limit", "25"))

            return {
                "total_leads": total_leads,
                "discovered": discovered,
                "contacted": contacted,
                "replied": replied,
                "interested": interested,
                "converted": converted,
                "blacklisted": blacklisted,
                "conversion_rate_pct": round((converted / max(1, contacted)) * 100, 1),
                "reply_rate_pct": round(((replied + interested + converted) / max(1, contacted)) * 100, 1),
                "today_contacted": today_contacted,
                "daily_limit": daily_limit,
                "remaining_quota": max(0, daily_limit - today_contacted),
                "categories": categories,
            }
