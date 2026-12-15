"""GavatCore acquisition campaign: persistent attribution, budgets and paid outcomes.

The existing Baron scheduler is the only sender. This module never contacts Telegram.
"""
from __future__ import annotations

import math
import re
import secrets
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from core.product_catalog import stars_label

ISTANBUL = ZoneInfo("Europe/Istanbul")
DEFAULT_DB = Path(__file__).resolve().parents[1] / "gavatcore_v2.db"
SCHEMA = """
CREATE TABLE IF NOT EXISTS growth_campaign (
 id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 0,
 daily_goal INTEGER NOT NULL DEFAULT 5, interval_minutes INTEGER NOT NULL DEFAULT 240,
 daily_group_cap INTEGER NOT NULL DEFAULT 1, start_hour INTEGER NOT NULL DEFAULT 0,
 end_hour INTEGER NOT NULL DEFAULT 24, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS growth_links (
 id INTEGER PRIMARY KEY, token TEXT UNIQUE NOT NULL, group_id INTEGER NOT NULL,
 creative TEXT NOT NULL, UNIQUE(group_id, creative)
);
CREATE TABLE IF NOT EXISTS growth_leads (
 telegram_id INTEGER PRIMARY KEY, link_id INTEGER NOT NULL REFERENCES growth_links(id),
 first_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS growth_deliveries (
 id INTEGER PRIMARY KEY, link_id INTEGER NOT NULL REFERENCES growth_links(id),
 status TEXT NOT NULL DEFAULT 'reserved', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 error TEXT
);
CREATE INDEX IF NOT EXISTS growth_deliveries_day ON growth_deliveries(created_at, link_id);
"""

# Stable identifiers keep historical results meaningful when copy is revised.
CREATIVES = {
    "trial_v1": f"GavatCore'u kendi hesabında dene: hazır DM menüsü, kendi persona promptun ve en fazla 3 seçili grupta yayın yönetimi. Uygun yeni müşteri userbot hesaplarında 7 gün ücretsiz; AI denemesi en fazla 200 çağrı ve metin bütçesiyle sınırlı.\n\nDevam etmek istersen bot lisansı {stars_label('bot_subscription')} / 30 gün. Otomatik tahsilat yok. Koşulları panelde incele:",
    "time_v1": f"Her gruba tek tek mesaj yazmakla uğraşma. GavatCore ile hazır mesajlarını, seçtiğin grupları ve gönderimlerini tek panelden yönet.\n\nBot lisansı: 30 gün {stars_label('bot_subscription')}. Paneli incele, hesabını bağla ve lisansını etkinleştir.",
    "menu_v1": f"DM’de aynı hizmet listesini tekrar tekrar mı yazıyorsun? GavatCore ilk yanıtını, hizmet menünü ve grup davetini senin için düzenler. Grup yayınlarını da aynı panelden yönetirsin.\n\n30 günlük bot lisansı {stars_label('bot_subscription')}. Özellikleri ve kurulumu incele:",
    "control_v1": f"Mesajların, grupların, kontrol sende. GavatCore’da yayın metinlerini hazırla, hedef grupları seç, gönderim sonuçlarını gör ve istediğinde duraklat.\n\nBot lisansı {stars_label('bot_subscription')} / 30 gün. Telegram içinden yönetim panelini aç:",
    "separate_v1": f"Ekibinle çalışırken hesaplar ve hazır mesajlar karışmasın. GavatCore müşteri alanlarını ayırır; ekip rollerini, botlarını ve lisanslarını tek panelde yönetmeni sağlar.\n\nBaşlangıç: {stars_label('bot_subscription')} / 30 gün bot lisansı. Kurulumu incele:",
    "ai_v1": f"Grup yayınından gelen DM’leri tek panelden yönet. GavatCore bot lisansı {stars_label('bot_subscription')} / 30 gün; Grok destekli AI yanıt eklentisi isteğe bağlı {stars_label('gpt_addon')} / 30 gün.\n\nÖnce paneli ve paketleri incele, ihtiyacın olanı seç:",
    "workflow_v1": f"Hazır mesajını yaz → gruplarını seç → yayını yönet. GavatCore ile gönderim sonuçlarını ve gelen DM ayarlarını Telegram içinden takip et.\n\n30 gün {stars_label('bot_subscription')}. Otomatik ücret tahsilatı yok. Kurulum ve lisans:",
    "creator_v1": f"Kendi grubunu yöneten şovcu veya yayıncı mısın? GavatCore MiniApp'te hazır duyurularını, seçili grup yayınlarını ve DM ilk yanıtını tek yerden yönet. Uygun yeni hesaplarda 7 günlük sınırlı deneme var.\n\nBot lisansı {stars_label('bot_subscription')} / 30 gün; otomatik yenileme yok. Koşulları incele:",
    "operator_v1": f"Birden fazla yayın hesabını ekiple yönetiyorsan mesajların ve müşteri alanlarının karışmaması önemli. GavatCore'da çalışma alanı, ekip rolleri, yayın şablonları ve lisanslar ayrı tutulur.\n\nUygun yeni hesapta 7 günlük denemeyi ve {stars_label('bot_subscription')} / 30 gün bot lisansını incele:",
}

# Copy-ready drafts for the owner's own channel, group, or opted-in audience.
# These are not sent automatically and do not use campaign attribution tokens.
ANNOUNCEMENTS = (
    {"id": "launch", "title": "Lansman duyurusu", "text":
     f"GavatCore paneli açıldı: hazır grup mesajlarını, seçili yayın gruplarını ve DM menünü tek yerden yönet. Uygun yeni hesaplarda 7 günlük sınırlı deneme var. Bot lisansı {stars_label('bot_subscription')} / 30 gün; otomatik yenileme yok. Kurulumu ve koşulları incele: https://t.me/GawatBabaBot?start=pricing"},
    {"id": "workflow", "title": "Kısa grup duyurusu", "text":
     f"Yayın metnini hazırla → gruplarını seç → sonuçlarını panelden izle. GavatCore bot lisansı {stars_label('bot_subscription')} / 30 gün. Uygun hesaplarda sınırlı denemeyi incele: https://t.me/GawatBabaBot?start=pricing"},
    {"id": "ai", "title": "AI eklentisi duyurusu", "text":
     f"Gelen DM'lerde Grok destekli yanıtları kendi persona ayarınla yönet. AI eklentisi {stars_label('gpt_addon')} / 30 gün ve bot lisansından ayrıdır; ChatGPT şu anda etkin değildir. Paketleri incele: https://t.me/GawatBabaBot?start=pricing"},
)


def day_bounds(now=None):
    local = (now or datetime.now(timezone.utc)).astimezone(ISTANBUL)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    fmt = lambda dt: dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    return local.date().isoformat(), fmt(start), fmt(start + timedelta(days=1))


class GrowthCampaign:
    def __init__(self, path=DEFAULT_DB):
        self.path = str(path)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def settings(self):
        if not Path(self.path).exists():
            return None
        with self.connect() as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='growth_campaign'").fetchone():
                return None
            row = db.execute("SELECT * FROM growth_campaign WHERE id=1").fetchone()
            return dict(row) if row else None

    def configure(self, *, enabled, daily_goal=5, interval_minutes=240,
                  daily_group_cap=1, start_hour=0, end_hour=24):
        if not (1 <= daily_goal <= 1000 and 30 <= interval_minutes <= 10080
                and 1 <= daily_group_cap <= 48 and 0 <= start_hour < end_hour <= 24):
            raise ValueError("Hedef, aralık, günlük limit veya saat aralığı geçersiz")
        with self.connect() as db:
            db.execute("""INSERT INTO growth_campaign
                (id,enabled,daily_goal,interval_minutes,daily_group_cap,start_hour,end_hour)
                VALUES(1,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                enabled=excluded.enabled,daily_goal=excluded.daily_goal,
                interval_minutes=excluded.interval_minutes,daily_group_cap=excluded.daily_group_cap,
                start_hour=excluded.start_hour,end_hour=excluded.end_hour,updated_at=CURRENT_TIMESTAMP""",
                (int(enabled), daily_goal, interval_minutes, daily_group_cap, start_hour, end_hour))
        return self.settings()

    def prepare(self, group_id, now=None, group_title=None, persona_text=None):
        """Reserve one delivery before network I/O; uncertain sends consume the daily budget."""
        if persona_text is not None and not persona_text.endswith("Kızlar DM"):
            raise ValueError("Baron hazır mesajı onaylı bitişle tamamlanmalı")
        local = (now or datetime.now(timezone.utc)).astimezone(ISTANBUL)
        _, begin, end = day_bounds(local)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            settings = db.execute("SELECT * FROM growth_campaign WHERE id=1").fetchone()
            if not settings or not settings["enabled"] or not settings["start_hour"] <= local.hour < settings["end_hour"]:
                return None
            count = db.execute("""SELECT COUNT(*) FROM growth_deliveries d
                JOIN growth_links l ON l.id=d.link_id WHERE l.group_id=?
                AND d.created_at>=? AND d.created_at<? AND d.status IN ('reserved','sent')""",
                (group_id, begin, end)).fetchone()[0]
            if count >= settings["daily_group_cap"]:
                return None
            cutoff = (local.astimezone(timezone.utc) - timedelta(minutes=settings["interval_minutes"])).strftime("%Y-%m-%d %H:%M:%S")
            if db.execute("""SELECT 1 FROM growth_deliveries d JOIN growth_links l ON l.id=d.link_id
                WHERE l.group_id=? AND d.status IN ('reserved','sent') AND d.created_at>?""", (group_id, cutoff)).fetchone():
                return None
            total = db.execute("""SELECT COUNT(*) FROM growth_deliveries d JOIN growth_links l
                ON l.id=d.link_id WHERE l.group_id=?""", (group_id,)).fetchone()[0]
            normalized_title = "".join(
                char for char in unicodedata.normalize("NFKD", (group_title or "").casefold().replace("ı", "i"))
                if not unicodedata.combining(char)
            )
            # A group explicitly about performers is a better match for the
            # creator offer than a random generic feature pitch.
            creative = ("creator_v1" if any(term in normalized_title for term in ("sovcu", "showcu", "yayinci"))
                        else list(CREATIVES)[(abs(group_id) + total) % len(CREATIVES)])
            if persona_text and total % 2 == 1:
                creative = "baron_persona"
            db.execute("INSERT OR IGNORE INTO growth_links(token,group_id,creative) VALUES(?,?,?)",
                       (secrets.token_urlsafe(12), group_id, creative))
            link = db.execute("SELECT * FROM growth_links WHERE group_id=? AND creative=?", (group_id, creative)).fetchone()
            created = local.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            delivery = db.execute("INSERT INTO growth_deliveries(link_id,created_at) VALUES(?,?)", (link["id"], created))
            text = (persona_text if creative == "baron_persona" else
                    CREATIVES[creative] + f"\nhttps://t.me/GawatBabaBot?start=gc_{link['token']}")
            return {"id": delivery.lastrowid, "text": text, "creative": creative}

    def finish(self, delivery_id, status, error=None):
        if status not in {"sent", "failed"}:
            raise ValueError("Invalid delivery status")
        with self.connect() as db:
            db.execute("UPDATE growth_deliveries SET status=?,error=? WHERE id=? AND status='reserved'",
                       (status, error, delivery_id))

    def capture_lead(self, telegram_id, parameter):
        """Only call with a Telegram-authenticated user; first source lasts seven days."""
        if not re.fullmatch(r"gc_[A-Za-z0-9_-]{16}", parameter or ""):
            return False
        with self.connect() as db:
            link = db.execute("SELECT id FROM growth_links WHERE token=?", (parameter[3:],)).fetchone()
            if not link:
                return False
            db.execute("""INSERT INTO growth_leads(telegram_id,link_id) VALUES(?,?)
                ON CONFLICT(telegram_id) DO UPDATE SET link_id=excluded.link_id,first_seen=CURRENT_TIMESTAMP
                WHERE growth_leads.first_seen < datetime('now','-7 days')""", (telegram_id, link["id"]))
            return True

    def report(self, now=None):
        date, begin, end = day_bounds(now)
        settings = self.settings()
        with self.connect() as db:
            # Attribute only the first paid bot license of a tenant to the acquisition goal.
            paid = [dict(row) for row in db.execute("""SELECT p.*, l.group_id,l.creative,
                NOT EXISTS(SELECT 1 FROM tenant_payments old WHERE old.tenant_id=p.tenant_id
                  AND old.status='paid' AND old.item_type='bot_subscription'
                  AND (old.paid_at<p.paid_at OR (old.paid_at=p.paid_at AND old.id<p.id))) AS first_sale
                FROM tenant_payments p JOIN growth_links l ON l.id=p.campaign_link_id
                WHERE p.status='paid' AND p.paid_at>=? AND p.paid_at<?""", (begin, end))]
            new_sales = [p for p in paid if p["item_type"] == "bot_subscription" and p["first_sale"]]
            leads = db.execute("SELECT COUNT(*) FROM growth_leads WHERE first_seen>=? AND first_seen<?", (begin, end)).fetchone()[0]
            intents = db.execute("""SELECT COUNT(*) FROM tenant_payments WHERE campaign_link_id IS NOT NULL
                AND created_at>=? AND created_at<?""", (begin, end)).fetchone()[0]
            deliveries = [dict(r) for r in db.execute("""SELECT l.group_id,l.creative,d.status,COUNT(*) AS total
                FROM growth_deliveries d JOIN growth_links l ON l.id=d.link_id
                WHERE d.created_at>=? AND d.created_at<? GROUP BY l.group_id,l.creative,d.status""", (begin, end))]
            sources = {}
            for row in deliveries:
                key = (row["group_id"], row["creative"])
                sources.setdefault(key, {"group_id": key[0], "creative": key[1], "sent": 0, "sales": 0, "stars": 0})
                if row["status"] == "sent":
                    sources[key]["sent"] += row["total"]
            for payment in paid:
                key = (payment["group_id"], payment["creative"])
                sources.setdefault(key, {"group_id": key[0], "creative": key[1], "sent": 0, "sales": 0, "stars": 0})
                sources[key]["sales"] += int(payment in new_sales)
                sources[key]["stars"] += payment["stars_amount"]
            for table, date_column, join_column, metric in (
                ("growth_leads", "first_seen", "link_id", "starts"),
                ("tenant_payments", "created_at", "campaign_link_id", "invoice_intents"),
            ):
                for row in db.execute(f"""SELECT l.group_id,l.creative,COUNT(*) total FROM {table} e
                    JOIN growth_links l ON l.id=e.{join_column} WHERE e.{date_column}>=?
                    AND e.{date_column}<? GROUP BY l.group_id,l.creative""", (begin, end)):
                    key = (row["group_id"], row["creative"])
                    sources.setdefault(key, {"group_id": key[0], "creative": key[1], "sent": 0, "sales": 0, "stars": 0})[metric] = row["total"]
            for source in sources.values():
                source.setdefault("starts", 0)
                source.setdefault("invoice_intents", 0)
            last = db.execute("SELECT MAX(created_at) FROM growth_deliveries WHERE status='sent'").fetchone()[0]
        goal = settings["daily_goal"] if settings else 5
        return {"settings": settings, "date": date, "timezone": "Europe/Istanbul",
                "daily_goal": goal, "new_customers": len(new_sales), "remaining": max(0, goal-len(new_sales)),
                "starts": leads, "invoice_intents": intents, "paid_orders": len(paid),
                "gross_stars": sum(p["stars_amount"] for p in paid), "last_sent_at": last,
                "sent": sum(r["total"] for r in deliveries if r["status"] == "sent"),
                "failed": sum(r["total"] for r in deliveries if r["status"] == "failed"),
                "uncertain": sum(r["total"] for r in deliveries if r["status"] == "reserved"),
                "sources": sorted(sources.values(), key=lambda r: (-r["sales"], -r["stars"], -r["sent"])),
                "creatives": [{"id": key, "text": value} for key,value in CREATIVES.items()],
                "announcements": [dict(item) for item in ANNOUNCEMENTS],
                "planning": [{"assumed_conversion_percent": p, "required_starts": math.ceil(goal/(p/100))} for p in (2,5,10)]}
