#!/usr/bin/env python3
"""
🏢 GAVATCore Multi-Tenant Database Models & Data Access Layer
Manages tenants, userbot sessions, group memberships, broadcast templates, DM configs, and Telegram Stars payments.
"""

import aiosqlite
import json
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Any, Union, Callable
from dataclasses import dataclass, asdict

from core.data_paths import TENANT_DB_PATH

logger = logging.getLogger(__name__)

DB_PATH = TENANT_DB_PATH
MAX_ADMIN_CREDIT_GRANT = 10_000_000

@dataclass
class Tenant:
    id: Optional[int]
    telegram_id: int
    username: Optional[str]
    first_name: Optional[str]
    last_name: Optional[str]
    photo_url: Optional[str]
    role: str
    created_at: str

@dataclass
class TenantBot:
    id: Optional[int]
    tenant_id: int
    phone: str
    bot_name: str
    telegram_user_id: Optional[int]
    session_string: Optional[str]
    is_active: bool
    bot_sub_expires_at: Optional[str]
    gpt_addon_expires_at: Optional[str]
    created_at: str
    account_id: Optional[int] = None

@dataclass
class TenantAccount:
    id: Optional[int]
    tenant_id: int
    owner_telegram_id: int
    account_name: str
    dm_carrier: str  # 'userbot' or 'business'
    is_active: bool
    created_at: str
    updated_at: str

@dataclass
class TenantBusinessConnection:
    id: Optional[int]
    account_id: int
    bot_telegram_id: int
    connection_id: str
    user_telegram_id: int
    dc_id: int
    can_reply: bool
    is_active: bool
    generation: int
    raw_rights_json: str
    created_at: str
    updated_at: str

@dataclass
class AccountLicense:
    account_id: int
    tenant_id: int
    bot_sub_expires_at: Optional[str]
    gpt_addon_expires_at: Optional[str]
    updated_at: str

@dataclass
class CreatorMedia:
    id: Optional[int]
    tenant_id: int
    account_id: int
    creator_name: str
    media_type: str
    title: str
    description: str
    storage_path: str
    status: str
    created_at: str
    updated_at: str

@dataclass
class CreatorOffer:
    id: Optional[int]
    media_id: int
    version: int
    stars_price: int
    seller_name: str
    revenue_channel_id: int
    revenue_channel_title: str
    is_active: bool
    created_at: str

@dataclass
class CreatorSale:
    id: Optional[int]
    offer_id: int
    publication_id: Optional[int]
    seller_name: str
    buyer_telegram_id: Optional[int]
    stars_amount: int
    telegram_transaction_id: str
    is_refund: bool
    raw_event_json: str
    recorded_at: str

class TenantDatabase:
    """Async Database Manager for Multi-Tenant MiniApp"""

    def __init__(self, db_path: str = DB_PATH) -> None:
        self.db_path = db_path

    async def initialize(self) -> None:
        """Create necessary tables and indexes for multi-tenant system"""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row

            # 1. Tenants (MiniApp Users)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenants (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telegram_id INTEGER UNIQUE NOT NULL,
                    username TEXT,
                    first_name TEXT,
                    last_name TEXT,
                    photo_url TEXT,
                    role TEXT DEFAULT 'user',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            columns = {row[1] for row in await (await db.execute("PRAGMA table_info(tenants)")).fetchall()}
            if "photo_url" not in columns:
                await db.execute("ALTER TABLE tenants ADD COLUMN photo_url TEXT")

            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_members (
                    tenant_id INTEGER NOT NULL,
                    telegram_id INTEGER NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('owner', 'admin', 'editor', 'viewer')),
                    joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (tenant_id, telegram_id),
                    FOREIGN KEY (tenant_id) REFERENCES tenants(id)
                )
            """)
            await db.execute("""
                INSERT OR IGNORE INTO tenant_members (tenant_id, telegram_id, role)
                SELECT id, telegram_id, 'owner' FROM tenants
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_invitations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id INTEGER NOT NULL,
                    telegram_id INTEGER NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('admin', 'editor', 'viewer')),
                    invited_by INTEGER NOT NULL,
                    expires_at TIMESTAMP NOT NULL,
                    accepted_at TIMESTAMP,
                    revoked_at TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (tenant_id) REFERENCES tenants(id)
                )
            """)

            # 2. Tenant Bots (Userbot accounts connected by tenants)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_bots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id INTEGER NOT NULL,
                    phone TEXT NOT NULL,
                    bot_name TEXT NOT NULL,
                    telegram_user_id INTEGER,
                    session_string TEXT,
                    is_active BOOLEAN DEFAULT 1,
                    automation_enabled BOOLEAN DEFAULT 0,
                    automation_paused BOOLEAN NOT NULL DEFAULT 0,
                    bot_sub_expires_at TIMESTAMP,
                    gpt_addon_expires_at TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (tenant_id) REFERENCES tenants(id),
                    UNIQUE(tenant_id, phone)
                )
            """)
            bot_columns = {row[1] for row in await (await db.execute("PRAGMA table_info(tenant_bots)")).fetchall()}
            if "automation_enabled" not in bot_columns:
                await db.execute("ALTER TABLE tenant_bots ADD COLUMN automation_enabled BOOLEAN DEFAULT 0")
            if "automation_paused" not in bot_columns:
                await db.execute("ALTER TABLE tenant_bots ADD COLUMN automation_paused BOOLEAN NOT NULL DEFAULT 0")
            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_bot_workers (
                    bot_id INTEGER PRIMARY KEY,
                    state TEXT NOT NULL DEFAULT 'stopped',
                    pid INTEGER,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_error TEXT,
                    FOREIGN KEY (bot_id) REFERENCES tenant_bots(id)
                )
            """)

            # 3. Bot Joined Groups (Discovered automatically via Telegram API)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_bot_groups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bot_id INTEGER NOT NULL,
                    telegram_group_id INTEGER NOT NULL,
                    group_title TEXT NOT NULL,
                    group_username TEXT,
                    is_active BOOLEAN DEFAULT 0,
                    can_send_messages BOOLEAN DEFAULT 1,
                    member_count INTEGER DEFAULT 0,
                    last_sent_at TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (bot_id) REFERENCES tenant_bots(id),
                    UNIQUE(bot_id, telegram_group_id)
                )
            """)

            # 4. Bot Message Templates for Groups
            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_bot_templates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bot_id INTEGER NOT NULL,
                    tenant_id INTEGER NOT NULL,
                    owner_telegram_id INTEGER NOT NULL,
                    template_text TEXT NOT NULL,
                    interval_minutes INTEGER DEFAULT 30,
                    is_active BOOLEAN DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (bot_id) REFERENCES tenant_bots(id)
                )
            """)
            template_columns = {row[1] for row in await (await db.execute(
                "PRAGMA table_info(tenant_bot_templates)"
            )).fetchall()}
            if "tenant_id" not in template_columns:
                await db.execute("ALTER TABLE tenant_bot_templates ADD COLUMN tenant_id INTEGER")
            if "owner_telegram_id" not in template_columns:
                await db.execute("ALTER TABLE tenant_bot_templates ADD COLUMN owner_telegram_id INTEGER")
            await db.execute("""UPDATE tenant_bot_templates
                SET tenant_id = (SELECT tenant_id FROM tenant_bots WHERE id = bot_id)
                WHERE tenant_id IS NULL""")
            await db.execute("""UPDATE tenant_bot_templates
                SET owner_telegram_id = (SELECT telegram_id FROM tenants WHERE id = tenant_id)
                WHERE owner_telegram_id IS NULL""")
            await db.execute("""CREATE INDEX IF NOT EXISTS idx_tenant_templates_scope
                ON tenant_bot_templates (tenant_id, owner_telegram_id, bot_id)""")

            # 5. Bot DM Settings & Character Engine
            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_bot_dm_settings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bot_id INTEGER UNIQUE NOT NULL,
                    is_enabled BOOLEAN DEFAULT 1,
                    welcome_message TEXT DEFAULT 'Merhaba! Nasıl yardımcı olabilirim?',
                    rules_json TEXT DEFAULT '[]',
                    character_id TEXT DEFAULT 'custom',
                    custom_prompt TEXT DEFAULT '',
                    gpt_enabled BOOLEAN DEFAULT 0,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (bot_id) REFERENCES tenant_bots(id)
                )
            """)
            dm_columns = {row[1] for row in await (await db.execute(
                "PRAGMA table_info(tenant_bot_dm_settings)"
            )).fetchall()}
            dm_migrations = {
                "first_reply_enabled": "BOOLEAN DEFAULT 0",
                "first_reply_text": "TEXT DEFAULT ''",
                "services_json": "TEXT DEFAULT '[]'",
                "invite_text": "TEXT DEFAULT ''",
                "invite_url": "TEXT DEFAULT ''",
            }
            for column, definition in dm_migrations.items():
                if column not in dm_columns:
                    await db.execute(
                        f"ALTER TABLE tenant_bot_dm_settings ADD COLUMN {column} {definition}"
                    )

            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_dm_first_replies (
                    bot_id INTEGER NOT NULL,
                    chat_id INTEGER NOT NULL,
                    sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (bot_id, chat_id),
                    FOREIGN KEY (bot_id) REFERENCES tenant_bots(id)
                )
            """)

            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_dm_preferences (
                    bot_id INTEGER NOT NULL,
                    chat_id INTEGER NOT NULL,
                    enabled BOOLEAN NOT NULL DEFAULT 1,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (bot_id, chat_id),
                    FOREIGN KEY (bot_id) REFERENCES tenant_bots(id)
                )
            """)

            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_broadcast_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id INTEGER NOT NULL,
                    bot_id INTEGER NOT NULL,
                    owner_telegram_id INTEGER NOT NULL,
                    template_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued'
                        CHECK(status IN ('queued', 'running', 'completed', 'cancelled', 'failed')),
                    total_targets INTEGER NOT NULL DEFAULT 0,
                    sent_count INTEGER NOT NULL DEFAULT 0,
                    failed_count INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    started_at TIMESTAMP,
                    completed_at TIMESTAMP,
                    last_error TEXT,
                    FOREIGN KEY (tenant_id) REFERENCES tenants(id),
                    FOREIGN KEY (bot_id) REFERENCES tenant_bots(id),
                    FOREIGN KEY (template_id) REFERENCES tenant_bot_templates(id)
                )
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_broadcast_deliveries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id INTEGER NOT NULL,
                    group_id INTEGER NOT NULL,
                    telegram_group_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending'
                        CHECK(status IN ('pending', 'sent', 'failed', 'skipped')),
                    telegram_message_id INTEGER,
                    error TEXT,
                    attempted_at TIMESTAMP,
                    UNIQUE(job_id, group_id),
                    FOREIGN KEY (job_id) REFERENCES tenant_broadcast_jobs(id),
                    FOREIGN KEY (group_id) REFERENCES tenant_bot_groups(id)
                )
            """)
            await db.execute("""CREATE INDEX IF NOT EXISTS idx_broadcast_jobs_bot_status
                ON tenant_broadcast_jobs (bot_id, status, id)""")

            # 6. Telegram Stars Payments & Invoices
            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_payments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id INTEGER NOT NULL,
                    bot_id INTEGER,
                    item_type TEXT NOT NULL, -- 'intro_week', 'bot_subscription' or 'gpt_addon'
                    stars_amount INTEGER NOT NULL,
                    telegram_payment_charge_id TEXT,
                    provider_payment_charge_id TEXT,
                    invoice_payload TEXT,
                    status TEXT DEFAULT 'pending', -- 'pending', 'paid', 'failed'
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    paid_at TIMESTAMP,
                    FOREIGN KEY (tenant_id) REFERENCES tenants(id)
                )
            """)
            payment_columns = {row[1] for row in await (await db.execute("PRAGMA table_info(tenant_payments)")).fetchall()}
            if "payer_telegram_id" not in payment_columns:
                await db.execute("ALTER TABLE tenant_payments ADD COLUMN payer_telegram_id INTEGER")
            if "campaign_link_id" not in payment_columns:
                await db.execute("ALTER TABLE tenant_payments ADD COLUMN campaign_link_id INTEGER")
            payment_migrations = {
                "bot_previous_expires_at": "TEXT",
                "bot_new_expires_at": "TEXT",
                "account_previous_expires_at": "TEXT",
                "account_new_expires_at": "TEXT",
                "trial_previous_expires_at": "TEXT",
                "trial_new_expires_at": "TEXT",
                "refunded_at": "TIMESTAMP",
                "refund_reason": "TEXT",
            }
            for column, definition in payment_migrations.items():
                if column not in payment_columns:
                    await db.execute(
                        f"ALTER TABLE tenant_payments ADD COLUMN {column} {definition}"
                    )
            await db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_tenant_payments_charge
                ON tenant_payments (telegram_payment_charge_id)
                WHERE telegram_payment_charge_id IS NOT NULL""")
            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_payment_refunds (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    payment_id INTEGER NOT NULL UNIQUE REFERENCES tenant_payments(id),
                    telegram_payment_charge_id TEXT NOT NULL UNIQUE,
                    payer_telegram_id INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'requested'
                        CHECK(status IN ('requested', 'refunded', 'failed')),
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    requested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    refunded_at TIMESTAMP
                )
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS payment_support_tickets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telegram_user_id INTEGER NOT NULL,
                    message TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open'
                        CHECK(status IN ('open', 'sending', 'replied')),
                    response TEXT,
                    response_request_id TEXT UNIQUE,
                    responded_by INTEGER,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    responded_at TIMESTAMP
                )
            """)
            await db.execute("""CREATE INDEX IF NOT EXISTS idx_payment_support_user_time
                ON payment_support_tickets (telegram_user_id, created_at)""")
            from core.growth_campaign import SCHEMA as GROWTH_SCHEMA
            await db.executescript(GROWTH_SCHEMA)
            from core.trial_access import SCHEMA as TRIAL_SCHEMA
            await db.executescript(TRIAL_SCHEMA)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_credit_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
                    delta INTEGER NOT NULL CHECK(delta != 0),
                    source TEXT NOT NULL CHECK(source IN ('admin_grant', 'license_redemption')),
                    actor_telegram_id INTEGER NOT NULL,
                    bot_id INTEGER,
                    item_type TEXT,
                    note TEXT NOT NULL,
                    request_id TEXT NOT NULL UNIQUE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_license_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
                    bot_id INTEGER NOT NULL REFERENCES tenant_bots(id),
                    item_type TEXT NOT NULL CHECK(item_type IN ('bot_subscription', 'gpt_addon')),
                    source TEXT NOT NULL CHECK(source IN ('admin', 'credit')),
                    old_expires_at TEXT,
                    new_expires_at TEXT NOT NULL,
                    actor_telegram_id INTEGER NOT NULL,
                    note TEXT NOT NULL,
                    request_id TEXT NOT NULL UNIQUE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
                    actor_telegram_id INTEGER,
                    actor_role TEXT,
                    category TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target_type TEXT,
                    target_id TEXT,
                    outcome TEXT NOT NULL DEFAULT 'success',
                    summary TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    request_id TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.execute("""CREATE INDEX IF NOT EXISTS idx_tenant_audit_created
                ON tenant_audit_events (tenant_id, created_at DESC, id DESC)""")
            await db.execute("""CREATE INDEX IF NOT EXISTS idx_tenant_audit_category
                ON tenant_audit_events (tenant_id, category, created_at DESC)""")
            await db.execute("""CREATE TRIGGER IF NOT EXISTS tenant_audit_no_update
                BEFORE UPDATE ON tenant_audit_events
                BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END""")
            await db.execute("""CREATE TRIGGER IF NOT EXISTS tenant_audit_no_delete
                BEFORE DELETE ON tenant_audit_events
                BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END""")
            # Preserve useful history that predates the unified audit trail. Each
            # import is idempotent and deliberately excludes invoice payloads,
            # charge identifiers, message bodies, and other secrets.
            await db.execute("""INSERT INTO tenant_audit_events
                (tenant_id, actor_telegram_id, category, action, target_type, target_id,
                 outcome, summary, metadata_json, request_id, created_at)
                SELECT l.tenant_id, l.actor_telegram_id, 'billing', 'credit.granted',
                       'tenant', CAST(l.tenant_id AS TEXT), 'success',
                       CAST(l.delta AS TEXT) || ' platform kredisi eklendi', '{}',
                       l.request_id, l.created_at
                FROM tenant_credit_ledger l
                WHERE l.source = 'admin_grant' AND NOT EXISTS (
                    SELECT 1 FROM tenant_audit_events a
                    WHERE a.tenant_id=l.tenant_id AND a.action='credit.granted'
                      AND a.request_id=l.request_id
                )""")
            await db.execute("""INSERT INTO tenant_audit_events
                (tenant_id, actor_telegram_id, category, action, target_type, target_id,
                 outcome, summary, metadata_json, request_id, created_at)
                SELECT e.tenant_id, e.actor_telegram_id, 'billing', 'license.extended',
                       'bot', CAST(e.bot_id AS TEXT), 'success',
                       e.item_type || ' lisansı uzatıldı', '{}', e.request_id, e.created_at
                FROM tenant_license_events e WHERE NOT EXISTS (
                    SELECT 1 FROM tenant_audit_events a
                    WHERE a.tenant_id=e.tenant_id AND a.action='license.extended'
                      AND a.request_id=e.request_id
                )""")
            await db.execute("""INSERT INTO tenant_audit_events
                (tenant_id, actor_telegram_id, category, action, target_type, target_id,
                 outcome, summary, metadata_json, request_id, created_at)
                SELECT p.tenant_id, p.payer_telegram_id, 'billing', 'stars_invoice.created',
                       'payment', CAST(p.id AS TEXT),
                       CASE WHEN p.status='paid' THEN 'success' ELSE 'pending' END,
                       CAST(p.stars_amount AS TEXT) || ' Stars tutarında fatura oluşturuldu',
                       '{}', 'payment:' || CAST(p.id AS TEXT), p.created_at
                FROM tenant_payments p WHERE NOT EXISTS (
                    SELECT 1 FROM tenant_audit_events a
                    WHERE a.tenant_id=p.tenant_id AND a.action='stars_invoice.created'
                      AND a.target_type='payment' AND a.target_id=CAST(p.id AS TEXT)
                )""")
            await db.execute("""INSERT INTO tenant_audit_events
                (tenant_id, actor_telegram_id, category, action, target_type, target_id,
                 outcome, summary, metadata_json, request_id, created_at)
                SELECT p.tenant_id, p.payer_telegram_id, 'billing', 'stars_payment.paid',
                       'payment', CAST(p.id AS TEXT), 'success',
                       CAST(p.stars_amount AS TEXT) || ' Stars ödemesi alındı',
                       '{}', 'payment-paid:' || CAST(p.id AS TEXT), COALESCE(p.paid_at,p.created_at)
                FROM tenant_payments p WHERE p.status='paid' AND NOT EXISTS (
                    SELECT 1 FROM tenant_audit_events a
                    WHERE a.tenant_id=p.tenant_id AND a.action='stars_payment.paid'
                      AND a.target_type='payment' AND a.target_id=CAST(p.id AS TEXT)
                )""")
            await db.execute("""INSERT INTO tenant_audit_events
                (tenant_id, actor_telegram_id, category, action, target_type, target_id,
                 outcome, summary, metadata_json, request_id, created_at)
                SELECT j.tenant_id, j.owner_telegram_id, 'broadcast', 'broadcast.queued',
                       'broadcast_job', CAST(j.id AS TEXT),
                       CASE WHEN j.status='failed' THEN 'failed' ELSE 'success' END,
                       'Toplu yayın #' || CAST(j.id AS TEXT) || ' kuyruğa alındı',
                       '{}', 'broadcast:' || CAST(j.id AS TEXT), j.created_at
                FROM tenant_broadcast_jobs j WHERE NOT EXISTS (
                    SELECT 1 FROM tenant_audit_events a
                    WHERE a.tenant_id=j.tenant_id AND a.action='broadcast.queued'
                      AND a.target_type='broadcast_job' AND a.target_id=CAST(j.id AS TEXT)
                )""")
            await db.execute("""INSERT INTO tenant_audit_events
                (tenant_id, actor_telegram_id, category, action, target_type, target_id,
                 outcome, summary, metadata_json, request_id, created_at)
                SELECT j.tenant_id, j.owner_telegram_id, 'broadcast',
                       'broadcast.' || j.status, 'broadcast_job', CAST(j.id AS TEXT),
                       CASE WHEN j.status='completed' THEN 'success' ELSE 'failed' END,
                       'Toplu yayın #' || CAST(j.id AS TEXT) || ': ' ||
                       CAST(j.sent_count AS TEXT) || ' başarılı, ' ||
                       CAST(j.failed_count AS TEXT) || ' başarısız', '{}',
                       'broadcast-result:' || CAST(j.id AS TEXT), COALESCE(j.completed_at,j.created_at)
                FROM tenant_broadcast_jobs j
                WHERE j.status IN ('completed','failed','cancelled') AND NOT EXISTS (
                    SELECT 1 FROM tenant_audit_events a
                    WHERE a.tenant_id=j.tenant_id AND a.action='broadcast.' || j.status
                      AND a.target_type='broadcast_job' AND a.target_id=CAST(j.id AS TEXT)
                )""")

            # 7. Telegram Business & Creator Media Infrastructure
            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
                    owner_telegram_id INTEGER NOT NULL,
                    account_name TEXT NOT NULL,
                    dm_carrier TEXT NOT NULL DEFAULT 'userbot' CHECK(dm_carrier IN ('userbot', 'business')),
                    is_active BOOLEAN NOT NULL DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(tenant_id, owner_telegram_id)
                )
            """)

            bot_cols = {row[1] for row in await (await db.execute("PRAGMA table_info(tenant_bots)")).fetchall()}
            if "telegram_user_id" not in bot_cols:
                await db.execute("ALTER TABLE tenant_bots ADD COLUMN telegram_user_id INTEGER")
            if "bot_sub_expires_at" not in bot_cols:
                await db.execute("ALTER TABLE tenant_bots ADD COLUMN bot_sub_expires_at TIMESTAMP")
            if "gpt_addon_expires_at" not in bot_cols:
                await db.execute("ALTER TABLE tenant_bots ADD COLUMN gpt_addon_expires_at TIMESTAMP")
            if "account_id" not in bot_cols:
                await db.execute("ALTER TABLE tenant_bots ADD COLUMN account_id INTEGER REFERENCES tenant_accounts(id)")

            payment_cols = {row[1] for row in await (await db.execute("PRAGMA table_info(tenant_payments)")).fetchall()}
            if "account_id" not in payment_cols:
                await db.execute("ALTER TABLE tenant_payments ADD COLUMN account_id INTEGER REFERENCES tenant_accounts(id)")

            # Idempotent backfill of tenant_accounts from tenant_bots
            await db.execute("""
                INSERT OR IGNORE INTO tenant_accounts (tenant_id, owner_telegram_id, account_name, dm_carrier)
                SELECT b.tenant_id, COALESCE(b.telegram_user_id, t.telegram_id), b.bot_name, 'userbot'
                FROM tenant_bots b
                JOIN tenants t ON t.id = b.tenant_id
            """)
            await db.execute("""
                UPDATE tenant_bots
                SET account_id = (
                    SELECT a.id FROM tenant_accounts a
                    WHERE a.tenant_id = tenant_bots.tenant_id
                      AND a.owner_telegram_id = COALESCE(tenant_bots.telegram_user_id, (SELECT telegram_id FROM tenants WHERE id = tenant_bots.tenant_id))
                    LIMIT 1
                )
                WHERE account_id IS NULL
            """)

            await db.execute("""
                CREATE TABLE IF NOT EXISTS tenant_business_connections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id INTEGER NOT NULL REFERENCES tenant_accounts(id),
                    bot_telegram_id INTEGER NOT NULL,
                    connection_id TEXT NOT NULL UNIQUE,
                    user_telegram_id INTEGER NOT NULL,
                    dc_id INTEGER DEFAULT 0,
                    can_reply BOOLEAN NOT NULL DEFAULT 0,
                    is_active BOOLEAN NOT NULL DEFAULT 1,
                    generation INTEGER NOT NULL DEFAULT 1,
                    raw_rights_json TEXT DEFAULT '{}',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.execute("""CREATE INDEX IF NOT EXISTS idx_business_conn_user
                ON tenant_business_connections (user_telegram_id, is_active)""")

            await db.execute("""
                CREATE TABLE IF NOT EXISTS account_licenses (
                    account_id INTEGER PRIMARY KEY REFERENCES tenant_accounts(id),
                    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
                    bot_sub_expires_at TIMESTAMP,
                    gpt_addon_expires_at TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            # Idempotent sync from tenant_bots into account_licenses
            await db.execute("""
                INSERT OR IGNORE INTO account_licenses (account_id, tenant_id, bot_sub_expires_at, gpt_addon_expires_at)
                SELECT b.account_id, b.tenant_id, MAX(b.bot_sub_expires_at), MAX(b.gpt_addon_expires_at)
                FROM tenant_bots b
                WHERE b.account_id IS NOT NULL
                GROUP BY b.account_id, b.tenant_id
            """)

            await db.execute("""
                CREATE TABLE IF NOT EXISTS business_update_inbox (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    update_id TEXT NOT NULL UNIQUE,
                    connection_id TEXT NOT NULL,
                    update_type TEXT NOT NULL,
                    chat_id INTEGER,
                    message_id INTEGER,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'processed', 'ignored', 'failed')),
                    received_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    processed_at TIMESTAMP
                )
            """)

            await db.execute("""
                CREATE TABLE IF NOT EXISTS account_dm_threads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
                    account_id INTEGER NOT NULL REFERENCES tenant_accounts(id),
                    connection_id TEXT NOT NULL,
                    chat_id INTEGER NOT NULL,
                    peer_name TEXT DEFAULT '',
                    is_paused BOOLEAN NOT NULL DEFAULT 0,
                    human_takeover BOOLEAN NOT NULL DEFAULT 0,
                    first_reply_sent BOOLEAN NOT NULL DEFAULT 0,
                    last_message_text TEXT DEFAULT '',
                    last_message_at TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(account_id, connection_id, chat_id)
                )
            """)
            thread_columns = {row[1] for row in await (await db.execute("PRAGMA table_info(account_dm_threads)")).fetchall()}
            if "adult_verified" not in thread_columns:
                await db.execute("ALTER TABLE account_dm_threads ADD COLUMN adult_verified BOOLEAN NOT NULL DEFAULT 0")
            if "adult_opt_in" not in thread_columns:
                await db.execute("ALTER TABLE account_dm_threads ADD COLUMN adult_opt_in BOOLEAN NOT NULL DEFAULT 0")
            await db.execute("""
                CREATE TABLE IF NOT EXISTS account_dm_settings (
                    account_id INTEGER PRIMARY KEY REFERENCES tenant_accounts(id),
                    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
                    is_enabled BOOLEAN NOT NULL DEFAULT 0,
                    gpt_enabled BOOLEAN NOT NULL DEFAULT 0,
                    first_reply_enabled BOOLEAN NOT NULL DEFAULT 0,
                    first_reply_text TEXT NOT NULL DEFAULT '',
                    welcome_message TEXT NOT NULL DEFAULT '',
                    services_json TEXT NOT NULL DEFAULT '[]',
                    invite_text TEXT NOT NULL DEFAULT '',
                    invite_url TEXT NOT NULL DEFAULT '',
                    persona_prompt TEXT NOT NULL DEFAULT '',
                    tone TEXT NOT NULL DEFAULT 'warm',
                    adult_mode_enabled BOOLEAN NOT NULL DEFAULT 0,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            await db.execute("""
                CREATE TABLE IF NOT EXISTS account_dm_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
                    account_id INTEGER NOT NULL REFERENCES tenant_accounts(id),
                    connection_id TEXT NOT NULL,
                    chat_id INTEGER NOT NULL,
                    generation INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'waiting' CHECK(status IN ('waiting', 'ready', 'sending', 'completed', 'cancelled', 'failed')),
                    accumulated_texts_json TEXT NOT NULL DEFAULT '[]',
                    last_incoming_message_id INTEGER,
                    due_at TIMESTAMP NOT NULL,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    error TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.execute("""CREATE INDEX IF NOT EXISTS idx_account_dm_jobs_due
                ON account_dm_jobs (status, due_at)""")

            await db.execute("""
                CREATE TABLE IF NOT EXISTS creator_media (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
                    account_id INTEGER NOT NULL REFERENCES tenant_accounts(id),
                    creator_name TEXT NOT NULL,
                    media_type TEXT NOT NULL CHECK(media_type IN ('photo', 'video', 'bundle')),
                    title TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    storage_path TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft', 'published', 'archived')),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            await db.execute("""
                CREATE TABLE IF NOT EXISTS creator_offers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    media_id INTEGER NOT NULL REFERENCES creator_media(id),
                    version INTEGER NOT NULL DEFAULT 1,
                    stars_price INTEGER NOT NULL CHECK(stars_price > 0),
                    seller_name TEXT NOT NULL,
                    revenue_channel_id INTEGER NOT NULL,
                    revenue_channel_title TEXT DEFAULT '',
                    is_active BOOLEAN NOT NULL DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            offer_columns = {row[1] for row in await (await db.execute("PRAGMA table_info(creator_offers)")).fetchall()}
            if "delivery_mode" not in offer_columns:
                await db.execute("ALTER TABLE creator_offers ADD COLUMN delivery_mode TEXT NOT NULL DEFAULT 'channel'")

            await db.execute("""
                CREATE TABLE IF NOT EXISTS paid_media_publications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    offer_id INTEGER NOT NULL REFERENCES creator_offers(id),
                    channel_id INTEGER NOT NULL,
                    telegram_message_id INTEGER,
                    request_id TEXT NOT NULL UNIQUE,
                    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'published', 'failed')),
                    error TEXT,
                    published_at TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            await db.execute("""
                CREATE TABLE IF NOT EXISTS creator_sales_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    offer_id INTEGER NOT NULL REFERENCES creator_offers(id),
                    publication_id INTEGER REFERENCES paid_media_publications(id),
                    seller_name TEXT NOT NULL,
                    buyer_telegram_id INTEGER,
                    stars_amount INTEGER NOT NULL,
                    telegram_transaction_id TEXT NOT NULL UNIQUE,
                    is_refund BOOLEAN NOT NULL DEFAULT 0,
                    raw_event_json TEXT DEFAULT '{}',
                    recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.execute("""CREATE INDEX IF NOT EXISTS idx_creator_sales_seller
                ON creator_sales_ledger (seller_name, recorded_at DESC)""")
            await db.execute("""
                CREATE TABLE IF NOT EXISTS seller_bot_sync (
                    account_id INTEGER PRIMARY KEY REFERENCES tenant_accounts(id),
                    bot_telegram_id INTEGER NOT NULL,
                    next_offset INTEGER NOT NULL DEFAULT 0,
                    history_complete BOOLEAN NOT NULL DEFAULT 0,
                    last_synced_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            sync_columns = {row[1] for row in await (await db.execute("PRAGMA table_info(seller_bot_sync)")).fetchall()}
            if "next_offset" not in sync_columns:
                await db.execute("ALTER TABLE seller_bot_sync ADD COLUMN next_offset INTEGER NOT NULL DEFAULT 0")
            if "history_complete" not in sync_columns:
                await db.execute("ALTER TABLE seller_bot_sync ADD COLUMN history_complete BOOLEAN NOT NULL DEFAULT 0")

            await db.execute("""
                CREATE TABLE IF NOT EXISTS conversation_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id INTEGER NOT NULL DEFAULT 1 REFERENCES tenants(id),
                    bot_key TEXT NOT NULL,
                    chat_type TEXT NOT NULL, -- 'dm' or 'group'
                    chat_id INTEGER,
                    chat_title TEXT,
                    user_id INTEGER,
                    user_name TEXT,
                    username TEXT,
                    message_text TEXT,
                    reply_text TEXT,
                    ai_engine TEXT,
                    status TEXT DEFAULT 'replied',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.execute("""CREATE INDEX IF NOT EXISTS idx_conv_logs_tenant_time
                ON conversation_logs (tenant_id, created_at DESC)""")
            await db.execute("""CREATE INDEX IF NOT EXISTS idx_conv_logs_bot
                ON conversation_logs (bot_key, created_at DESC)""")

            # Tenant-isolated public Telegram Stars storefront. This schema is additive;
            # existing creator/media tables and sales ledgers are intentionally untouched.
            await db.execute("""
                CREATE TABLE IF NOT EXISTS creator_stores (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
                    account_id INTEGER NOT NULL UNIQUE REFERENCES tenant_accounts(id),
                    slug TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    support_contact TEXT NOT NULL DEFAULT '',
                    refund_policy TEXT NOT NULL DEFAULT '',
                    terms_policy TEXT NOT NULL DEFAULT '',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(id, account_id)
                )
            """)
            store_columns = {row[1] for row in await (await db.execute("PRAGMA table_info(creator_stores)")).fetchall()}
            for column in ("support_contact", "refund_policy", "terms_policy"):
                if column not in store_columns:
                    await db.execute(f"ALTER TABLE creator_stores ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")

            await db.execute("""
                CREATE TABLE IF NOT EXISTS creator_store_products (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    store_id INTEGER NOT NULL REFERENCES creator_stores(id),
                    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
                    account_id INTEGER NOT NULL REFERENCES tenant_accounts(id),
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    product_type TEXT NOT NULL CHECK(product_type IN ('digital', 'vip')),
                    stars_price INTEGER NOT NULL CHECK(stars_price BETWEEN 1 AND 25000),
                    delivery_text TEXT NOT NULL DEFAULT '',
                    delivery_file_paths TEXT NOT NULL DEFAULT '[]',
                    vip_channel_id INTEGER,
                    vip_duration_days INTEGER,
                    stock_quantity INTEGER CHECK(stock_quantity IS NULL OR stock_quantity >= 0),
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    CHECK((product_type = 'digital' AND vip_channel_id IS NULL AND vip_duration_days IS NULL)
                       OR (product_type = 'vip' AND vip_channel_id IS NOT NULL AND vip_duration_days = 30))
                )
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS creator_shop_orders (
                    id TEXT PRIMARY KEY,
                    store_id INTEGER NOT NULL REFERENCES creator_stores(id),
                    product_id INTEGER NOT NULL REFERENCES creator_store_products(id),
                    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
                    account_id INTEGER NOT NULL REFERENCES tenant_accounts(id),
                    buyer_telegram_id INTEGER,
                    stars_amount INTEGER NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'XTR' CHECK(currency = 'XTR'),
                    invoice_payload TEXT NOT NULL UNIQUE,
                    access_token_hash TEXT NOT NULL,
                    product_type TEXT NOT NULL DEFAULT 'digital',
                    product_title TEXT NOT NULL DEFAULT '',
                    product_description TEXT NOT NULL DEFAULT '',
                    delivery_text TEXT NOT NULL DEFAULT '',
                    delivery_file_paths TEXT NOT NULL DEFAULT '[]',
                    vip_channel_id INTEGER,
                    vip_duration_days INTEGER,
                    stock_limited INTEGER NOT NULL DEFAULT 0,
                    stock_reserved INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending'
                        CHECK(status IN ('pending','paid','delivering','delivered','delivery_failed','refund_processing','refund_failed','refunded','expired')),
                    delivery_status TEXT NOT NULL DEFAULT 'pending'
                        CHECK(delivery_status IN ('pending','sending','delivered','failed','not_required')),
                    telegram_payment_charge_id TEXT UNIQUE,
                    provider_payment_charge_id TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    paid_at TEXT,
                    invoice_failed_at TEXT,
                    delivery_error TEXT,
                    refunded_at TEXT,
                    refund_reason TEXT,
                    FOREIGN KEY(store_id, account_id) REFERENCES creator_stores(id, account_id)
                )
            """)
            shop_order_columns = {row[1] for row in await (await db.execute("PRAGMA table_info(creator_shop_orders)")).fetchall()}
            shop_order_migrations = {
                "product_type": "TEXT NOT NULL DEFAULT 'digital'",
                "product_title": "TEXT NOT NULL DEFAULT ''",
                "product_description": "TEXT NOT NULL DEFAULT ''",
                "delivery_text": "TEXT NOT NULL DEFAULT ''",
                "delivery_file_paths": "TEXT NOT NULL DEFAULT '[]'",
                "vip_channel_id": "INTEGER",
                "vip_duration_days": "INTEGER",
                "stock_limited": "INTEGER NOT NULL DEFAULT 0",
                "stock_reserved": "INTEGER NOT NULL DEFAULT 0",
            }
            for column, definition in shop_order_migrations.items():
                if column not in shop_order_columns:
                    await db.execute(f"ALTER TABLE creator_shop_orders ADD COLUMN {column} {definition}")
            product_columns = {
                row[1] for row in await (await db.execute("PRAGMA table_info(creator_store_products)")).fetchall()
            }
            if "stock_quantity" not in product_columns:
                await db.execute("ALTER TABLE creator_store_products ADD COLUMN stock_quantity INTEGER")

            await db.execute("""
                CREATE TABLE IF NOT EXISTS creator_shop_entitlements (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
                    account_id INTEGER NOT NULL REFERENCES tenant_accounts(id),
                    product_id INTEGER NOT NULL REFERENCES creator_store_products(id),
                    buyer_telegram_id INTEGER NOT NULL,
                    order_id TEXT NOT NULL UNIQUE REFERENCES creator_shop_orders(id),
                    channel_id INTEGER NOT NULL,
                    membership_expires_at TEXT NOT NULL,
                    invite_link TEXT,
                    revoke_status TEXT NOT NULL DEFAULT 'active'
                        CHECK(revoke_status IN ('active','ban_pending','unban_pending','revoked')),
                    last_revoke_error TEXT,
                    renewal_reminder_status TEXT NOT NULL DEFAULT 'pending'
                        CHECK(renewal_reminder_status IN ('pending','sending','sent','failed')),
                    renewal_reminder_attempted_at TEXT,
                    renewal_reminder_sent_at TEXT,
                    renewal_reminder_order_id TEXT,
                    renewal_invoice_link TEXT,
                    renewal_reminder_error TEXT,
                    revoked_at TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            entitlement_columns = {
                row[1] for row in await (await db.execute("PRAGMA table_info(creator_shop_entitlements)")).fetchall()
            }
            entitlement_migrations = {
                "renewal_reminder_status": "TEXT NOT NULL DEFAULT 'pending'",
                "renewal_reminder_attempted_at": "TEXT",
                "renewal_reminder_sent_at": "TEXT",
                "renewal_reminder_order_id": "TEXT",
                "renewal_invoice_link": "TEXT",
                "renewal_reminder_error": "TEXT",
            }
            for column, definition in entitlement_migrations.items():
                if column not in entitlement_columns:
                    await db.execute(f"ALTER TABLE creator_shop_entitlements ADD COLUMN {column} {definition}")
            await db.execute("CREATE INDEX IF NOT EXISTS idx_store_slug_active ON creator_stores(slug, is_active)")
            await db.execute("CREATE INDEX IF NOT EXISTS idx_store_products_account ON creator_store_products(account_id, is_active)")
            await db.execute("CREATE INDEX IF NOT EXISTS idx_store_orders_account ON creator_shop_orders(account_id, created_at DESC)")
            await db.execute("CREATE INDEX IF NOT EXISTS idx_store_entitlement_expiry ON creator_shop_entitlements(revoke_status, membership_expires_at)")

            await db.commit()
            logger.info("✅ Multi-tenant tables initialized successfully.")

    @staticmethod
    async def _insert_audit_event(
        connection: aiosqlite.Connection,
        tenant_id: int,
        category: str,
        action: str,
        summary: str,
        actor_telegram_id: Optional[int] = None,
        actor_role: Optional[str] = None,
        target_type: Optional[str] = None,
        target_id: Optional[Any] = None,
        outcome: str = "success",
        metadata: Optional[Dict[str, Any]] = None,
        request_id: Optional[str] = None,
    ) -> None:
        """Append a tenant-scoped audit event without storing secrets or message bodies."""
        safe_metadata = json.dumps(metadata or {}, ensure_ascii=False, default=str)
        if len(safe_metadata) > 16000:
            safe_metadata = json.dumps({"truncated": True}, ensure_ascii=False)
        await connection.execute(
            """INSERT INTO tenant_audit_events
               (tenant_id, actor_telegram_id, actor_role, category, action,
                target_type, target_id, outcome, summary, metadata_json, request_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                int(tenant_id), actor_telegram_id, (actor_role or "")[:32] or None,
                category[:64], action[:120], (target_type or "")[:64] or None,
                str(target_id)[:160] if target_id is not None else None,
                outcome[:32], summary[:500], safe_metadata, (request_id or "")[:120] or None,
            ),
        )

    async def record_audit_event(
        self,
        tenant_id: int,
        category: str,
        action: str,
        summary: str,
        actor_telegram_id: Optional[int] = None,
        actor_role: Optional[str] = None,
        target_type: Optional[str] = None,
        target_id: Optional[Any] = None,
        outcome: str = "success",
        metadata: Optional[Dict[str, Any]] = None,
        request_id: Optional[str] = None,
    ) -> None:
        async with aiosqlite.connect(self.db_path) as connection:
            await self._insert_audit_event(
                connection, tenant_id, category, action, summary,
                actor_telegram_id, actor_role, target_type, target_id,
                outcome, metadata, request_id,
            )
            await connection.commit()

    async def list_audit_events(
        self,
        tenant_id: int,
        limit: int = 50,
        offset: int = 0,
        category: Optional[str] = None,
        outcome: Optional[str] = None,
        actor_telegram_id: Optional[int] = None,
        search: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> Dict[str, Any]:
        conditions = ["tenant_id = ?"]
        params: List[Any] = [int(tenant_id)]
        if category:
            conditions.append("category = ?")
            params.append(category)
        if outcome:
            conditions.append("outcome = ?")
            params.append(outcome)
        if actor_telegram_id:
            conditions.append("actor_telegram_id = ?")
            params.append(int(actor_telegram_id))
        if date_from:
            conditions.append("datetime(created_at) >= datetime(?)")
            params.append(date_from)
        if date_to:
            conditions.append("datetime(created_at) <= datetime(?)")
            params.append(date_to)
        if search:
            conditions.append(
                "(action LIKE ? OR summary LIKE ? OR target_type LIKE ? OR target_id LIKE ?)"
            )
            needle = f"%{search[:120]}%"
            params.extend([needle, needle, needle, needle])
        where = " AND ".join(conditions)
        safe_limit = max(1, min(int(limit), 200))
        safe_offset = max(0, int(offset))
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            total = await (await connection.execute(
                f"SELECT COUNT(*) FROM tenant_audit_events WHERE {where}", params
            )).fetchone()
            rows = await (await connection.execute(
                f"""SELECT * FROM tenant_audit_events WHERE {where}
                    ORDER BY id DESC LIMIT ? OFFSET ?""",
                [*params, safe_limit, safe_offset],
            )).fetchall()
            categories = await (await connection.execute(
                """SELECT category, COUNT(*) AS count FROM tenant_audit_events
                   WHERE tenant_id = ? GROUP BY category ORDER BY category""",
                (tenant_id,),
            )).fetchall()
        events = []
        for row in rows:
            event = dict(row)
            try:
                event["metadata"] = json.loads(event.pop("metadata_json") or "{}")
            except (TypeError, ValueError):
                event["metadata"] = {}
                event.pop("metadata_json", None)
            events.append(event)
        return {
            "events": events,
            "total": int(total[0] if total else 0),
            "limit": safe_limit,
            "offset": safe_offset,
            "categories": [dict(row) for row in categories],
        }

    # ---------------- TENANT OPERATIONS ---------------- #

    async def get_or_create_tenant(
        self,
        telegram_id: int,
        username: Optional[str] = None,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        photo_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Fetch existing tenant or create a new tenant record"""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM tenants WHERE telegram_id = ?",
                (telegram_id,)
            )
            row = await cursor.fetchone()
            if row:
                # Update profile info if changed
                await db.execute(
                    """
                    UPDATE tenants 
                    SET username = COALESCE(?, username),
                        first_name = COALESCE(?, first_name),
                        last_name = COALESCE(?, last_name),
                        photo_url = COALESCE(?, photo_url)
                    WHERE telegram_id = ?
                    """,
                    (username, first_name, last_name, photo_url, telegram_id)
                )
                await db.commit()
                cursor = await db.execute("SELECT * FROM tenants WHERE telegram_id = ?", (telegram_id,))
                updated_row = await cursor.fetchone()
                return dict(updated_row) if updated_row else {}

            # Insert new tenant
            await db.execute(
                """
                INSERT INTO tenants (telegram_id, username, first_name, last_name, photo_url, role)
                VALUES (?, ?, ?, ?, ?, 'user')
                """,
                (telegram_id, username, first_name, last_name, photo_url)
            )
            await db.commit()

            cursor = await db.execute(
                "SELECT * FROM tenants WHERE telegram_id = ?",
                (telegram_id,)
            )
            new_row = await cursor.fetchone()
            if new_row:
                await db.execute(
                    "INSERT OR IGNORE INTO tenant_members (tenant_id, telegram_id, role) VALUES (?, ?, 'owner')",
                    (new_row["id"], telegram_id),
                )
                await db.commit()
            return dict(new_row) if new_row else {}

    async def get_membership(self, tenant_id: int, telegram_id: int) -> Optional[str]:
        async with aiosqlite.connect(self.db_path) as db:
            row = await (await db.execute(
                "SELECT role FROM tenant_members WHERE tenant_id = ? AND telegram_id = ?",
                (tenant_id, telegram_id),
            )).fetchone()
            return str(row[0]) if row else None

    async def list_memberships(self, telegram_id: int) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (await db.execute(
                """SELECT m.tenant_id, m.role, t.telegram_id AS owner_telegram_id, t.first_name AS tenant_name
                   FROM tenant_members m JOIN tenants t ON t.id = m.tenant_id
                   WHERE m.telegram_id = ? ORDER BY CASE m.role WHEN 'owner' THEN 0 ELSE 1 END, m.tenant_id""",
                (telegram_id,),
            )).fetchall()
            return [dict(row) for row in rows]

    async def list_team(self, tenant_id: int) -> Dict[str, List[Dict[str, Any]]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            members = await (await db.execute(
                """SELECT m.telegram_id, m.role, m.joined_at, t.first_name, t.username
                   FROM tenant_members m LEFT JOIN tenants t ON t.telegram_id = m.telegram_id
                   WHERE m.tenant_id = ? ORDER BY CASE m.role WHEN 'owner' THEN 0 ELSE 1 END, m.joined_at""",
                (tenant_id,),
            )).fetchall()
            invites = await (await db.execute(
                """SELECT id, telegram_id, role, expires_at FROM tenant_invitations
                   WHERE tenant_id = ? AND accepted_at IS NULL AND revoked_at IS NULL
                     AND expires_at > CURRENT_TIMESTAMP ORDER BY id DESC""",
                (tenant_id,),
            )).fetchall()
            return {"members": [dict(row) for row in members], "invitations": [dict(row) for row in invites]}

    async def create_invitation(self, tenant_id: int, telegram_id: int, role: str, invited_by: int) -> int:
        async with aiosqlite.connect(self.db_path) as db:
            existing = await (await db.execute(
                "SELECT 1 FROM tenant_members WHERE tenant_id = ? AND telegram_id = ?",
                (tenant_id, telegram_id),
            )).fetchone()
            if existing:
                raise ValueError("Bu kullanıcı zaten ekip üyesi")
            await db.execute(
                """UPDATE tenant_invitations SET revoked_at = CURRENT_TIMESTAMP
                   WHERE tenant_id = ? AND telegram_id = ? AND accepted_at IS NULL AND revoked_at IS NULL""",
                (tenant_id, telegram_id),
            )
            cursor = await db.execute(
                """INSERT INTO tenant_invitations (tenant_id, telegram_id, role, invited_by, expires_at)
                   VALUES (?, ?, ?, ?, datetime('now', '+7 days'))""",
                (tenant_id, telegram_id, role, invited_by),
            )
            await db.commit()
            if cursor.lastrowid is None:
                raise RuntimeError("Failed to insert tenant invitation: lastrowid is None")
            return cursor.lastrowid

    async def pending_invitations(self, telegram_id: int) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (await db.execute(
                """SELECT i.id, i.tenant_id, i.role, i.expires_at, t.first_name AS tenant_name
                   FROM tenant_invitations i JOIN tenants t ON t.id = i.tenant_id
                   WHERE i.telegram_id = ? AND i.accepted_at IS NULL AND i.revoked_at IS NULL
                     AND i.expires_at > CURRENT_TIMESTAMP ORDER BY i.id DESC""",
                (telegram_id,),
            )).fetchall()
            return [dict(row) for row in rows]

    async def accept_invitation(self, invitation_id: int, telegram_id: int) -> Optional[int]:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("BEGIN IMMEDIATE")
            row = await (await db.execute(
                """SELECT tenant_id, role FROM tenant_invitations WHERE id = ? AND telegram_id = ?
                   AND accepted_at IS NULL AND revoked_at IS NULL AND expires_at > CURRENT_TIMESTAMP""",
                (invitation_id, telegram_id),
            )).fetchone()
            if not row:
                return None
            await db.execute(
                "INSERT OR IGNORE INTO tenant_members (tenant_id, telegram_id, role) VALUES (?, ?, ?)",
                (row[0], telegram_id, row[1]),
            )
            await db.execute("UPDATE tenant_invitations SET accepted_at = CURRENT_TIMESTAMP WHERE id = ?", (invitation_id,))
            await db.commit()
            return int(row[0])

    async def revoke_invitation(self, tenant_id: int, invitation_id: int) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE tenant_invitations SET revoked_at = CURRENT_TIMESTAMP WHERE tenant_id = ? AND id = ? AND accepted_at IS NULL",
                (tenant_id, invitation_id),
            )
            await db.commit()

    async def remove_member(self, tenant_id: int, telegram_id: int) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "DELETE FROM tenant_members WHERE tenant_id = ? AND telegram_id = ? AND role != 'owner'",
                (tenant_id, telegram_id),
            )
            await db.commit()

    async def get_tenant_profile(self, tenant_id: int, telegram_id: int) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT id, telegram_id, username, first_name, last_name, photo_url, role FROM tenants WHERE id = ? AND telegram_id = ?",
                (tenant_id, telegram_id),
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def get_workspace_profile(self, tenant_id: int) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (await db.execute(
                "SELECT id, telegram_id, username, first_name, last_name, photo_url, role FROM tenants WHERE id = ?",
                (tenant_id,),
            )).fetchone()
            return dict(row) if row else None

    async def get_user_profile(self, telegram_id: int) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (await db.execute(
                "SELECT telegram_id, username, first_name, last_name, photo_url FROM tenants WHERE telegram_id = ?",
                (telegram_id,),
            )).fetchone()
            return dict(row) if row else None

    async def is_super_admin(self, telegram_id: int, tenant_id: Optional[int] = None) -> bool:
        """Check the current database role, not a potentially stale JWT claim."""
        async with aiosqlite.connect(self.db_path) as db:
            query = "SELECT 1 FROM tenants WHERE telegram_id = ? AND role = 'super_admin'"
            params: tuple = (telegram_id,)
            if tenant_id is not None:
                query += " AND id = ?"
                params = (telegram_id, tenant_id)
            cursor = await db.execute(query, params)
            return await cursor.fetchone() is not None

    # ---------------- BOT OPERATIONS ---------------- #

    async def get_tenant_bots(self, tenant_id: int) -> List[Dict[str, Any]]:
        """List all userbots owned by a tenant with license flags"""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT b.*, w.state AS worker_state, w.updated_at AS worker_updated_at,
                    (SELECT COUNT(*) FROM tenant_bot_groups g WHERE g.bot_id = b.id) as group_count,
                    (SELECT COUNT(*) FROM tenant_bot_groups g WHERE g.bot_id = b.id AND g.is_active = 1) as active_group_count,
                    (SELECT COUNT(*) FROM tenant_bot_groups g WHERE g.bot_id = b.id AND g.is_active = 1 AND g.can_send_messages = 1) as writable_group_count
                FROM tenant_bots b
                LEFT JOIN tenant_bot_workers w ON w.bot_id = b.id
                WHERE b.tenant_id = ?
                ORDER BY b.id DESC
                """,
                (tenant_id,)
            )
            rows = await cursor.fetchall()
            bots = []
            now_iso = datetime.utcnow().isoformat()
            for row in rows:
                item = dict(row)
                # Check subscription status
                bot_sub = item.get("bot_sub_expires_at")
                gpt_sub = item.get("gpt_addon_expires_at")
                item["is_bot_licensed"] = bool(bot_sub and bot_sub > now_iso)
                item["is_gpt_licensed"] = bool(gpt_sub and gpt_sub > now_iso)
                # Hide raw session string for security
                item["has_session"] = bool(item.get("session_string"))
                item.pop("session_string", None)
                bots.append(item)
            return bots

    async def set_bot_automation(self, bot_id: int, tenant_id: int, enabled: bool) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                "UPDATE tenant_bots SET automation_enabled = ? WHERE id = ? AND tenant_id = ?",
                (1 if enabled else 0, bot_id, tenant_id),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def set_bot_paused(self, bot_id: int, tenant_id: int, paused: bool) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                "UPDATE tenant_bots SET automation_paused = ? WHERE id = ? AND tenant_id = ?",
                (int(paused), bot_id, tenant_id),
            )
            if paused and cursor.rowcount:
                await db.execute(
                    "UPDATE tenant_broadcast_jobs SET status = 'queued' WHERE bot_id = ? AND tenant_id = ? AND status = 'running'",
                    (bot_id, tenant_id),
                )
            await db.commit()
            return cursor.rowcount > 0

    async def requeue_broadcast_job(self, job_id: int, bot_id: int) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE tenant_broadcast_jobs SET status = 'queued' WHERE id = ? AND bot_id = ? AND status = 'running'",
                (job_id, bot_id),
            )
            await db.commit()

    async def get_dashboard_summary(self, tenant_id: int) -> Dict[str, Any]:
        """Tenant-scoped operational counts; delivery metrics cover the previous 24 hours."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            counts = await (await db.execute(
                """SELECT COUNT(*) AS bots,
                          SUM(CASE WHEN session_string IS NOT NULL AND telegram_user_id IS NOT NULL THEN 1 ELSE 0 END) AS connected,
                          SUM(CASE WHEN datetime(bot_sub_expires_at) > CURRENT_TIMESTAMP THEN 1 ELSE 0 END) AS licensed,
                          SUM(CASE WHEN automation_paused = 1 THEN 1 ELSE 0 END) AS paused
                   FROM tenant_bots WHERE tenant_id = ?""", (tenant_id,),
            )).fetchone()
            groups = await (await db.execute(
                """SELECT COUNT(*) FROM tenant_bot_groups g JOIN tenant_bots b ON b.id = g.bot_id
                   WHERE b.tenant_id = ? AND g.is_active = 1 AND g.can_send_messages = 1""",
                (tenant_id,),
            )).fetchone()
            deliveries = await (await db.execute(
                """SELECT SUM(CASE WHEN d.status = 'sent' THEN 1 ELSE 0 END) AS sent,
                          SUM(CASE WHEN d.status = 'failed' THEN 1 ELSE 0 END) AS failed
                   FROM tenant_broadcast_deliveries d
                   JOIN tenant_broadcast_jobs j ON j.id = d.job_id
                   WHERE j.tenant_id = ? AND d.attempted_at >= datetime('now', '-1 day')""",
                (tenant_id,),
            )).fetchone()
            jobs = await (await db.execute(
                """SELECT j.id, j.status, j.sent_count, j.failed_count, j.total_targets,
                          j.created_at, b.bot_name
                   FROM tenant_broadcast_jobs j JOIN tenant_bots b ON b.id = j.bot_id
                   WHERE j.tenant_id = ? AND b.tenant_id = ? ORDER BY j.id DESC LIMIT 5""",
                (tenant_id, tenant_id),
            )).fetchall()
        return {
            "metrics": {
                "bots": int(counts["bots"] or 0) if counts else 0,
                "connected": int(counts["connected"] or 0) if counts else 0,
                "licensed": int(counts["licensed"] or 0) if counts else 0,
                "paused": int(counts["paused"] or 0) if counts else 0,
                "selected_groups": int(groups[0] or 0) if groups else 0,
                "sent_24h": int(deliveries["sent"] or 0) if deliveries else 0,
                "failed_24h": int(deliveries["failed"] or 0) if deliveries else 0,
            },
            "recent_broadcasts": [dict(row) for row in jobs],
            "as_of_utc": datetime.utcnow().isoformat() + "Z",
        }

    async def get_worker_status(self, bot_id: int) -> Dict[str, Any]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (await db.execute(
                "SELECT state, pid, updated_at, last_error FROM tenant_bot_workers WHERE bot_id = ?",
                (bot_id,),
            )).fetchone()
            return dict(row) if row else {"state": "stopped", "pid": None, "updated_at": None, "last_error": None}

    async def is_dedicated_account(self, telegram_user_id: int, phone: str) -> bool:
        if not phone:
            return False
        async with aiosqlite.connect(self.db_path) as db:
            row = await (await db.execute(
                """SELECT 1 FROM tenant_bots b JOIN tenants t ON t.id = b.tenant_id
                   WHERE t.role = 'super_admin' AND b.phone = ? AND b.telegram_user_id = ? LIMIT 1""",
                (phone, telegram_user_id),
            )).fetchone()
            return row is not None

    async def get_bot_by_id(self, bot_id: int, tenant_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """Fetch bot details, checking tenant ownership if tenant_id is provided"""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            if tenant_id:
                cursor = await db.execute(
                    "SELECT * FROM tenant_bots WHERE id = ? AND tenant_id = ?",
                    (bot_id, tenant_id)
                )
            else:
                cursor = await db.execute(
                    "SELECT * FROM tenant_bots WHERE id = ?",
                    (bot_id,)
                )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def delete_bot(self, bot_id: int, tenant_id: int) -> bool:
        """Permanently remove a bot and clean up all associated records."""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                "SELECT id, phone, bot_name, telegram_user_id FROM tenant_bots WHERE id = ? AND tenant_id = ?",
                (bot_id, tenant_id),
            )
            bot = await cursor.fetchone()
            if not bot:
                return False

            # Clean up child/dependent tables
            await db.execute("DELETE FROM tenant_bot_workers WHERE bot_id = ?", (bot_id,))
            await db.execute("DELETE FROM tenant_bot_groups WHERE bot_id = ?", (bot_id,))
            await db.execute("""
                DELETE FROM tenant_broadcast_deliveries WHERE job_id IN (
                    SELECT id FROM tenant_broadcast_jobs WHERE bot_id = ?
                )
            """, (bot_id,))
            await db.execute("DELETE FROM tenant_broadcast_jobs WHERE bot_id = ?", (bot_id,))
            await db.execute("DELETE FROM tenant_bot_templates WHERE bot_id = ?", (bot_id,))
            await db.execute("DELETE FROM tenant_bot_dm_settings WHERE bot_id = ?", (bot_id,))
            await db.execute("DELETE FROM tenant_dm_first_replies WHERE bot_id = ?", (bot_id,))
            await db.execute("DELETE FROM tenant_dm_preferences WHERE bot_id = ?", (bot_id,))
            await db.execute("DELETE FROM tenant_license_events WHERE bot_id = ?", (bot_id,))

            # Delete bot row
            await db.execute("DELETE FROM tenant_bots WHERE id = ? AND tenant_id = ?", (bot_id, tenant_id))
            await db.commit()
            return True

    async def save_or_update_bot(
        self,
        tenant_id: int,
        phone: str,
        bot_name: str,
        session_string: Optional[str] = None,
        telegram_user_id: Optional[int] = None,
        trial_days: int = 3,
        created_by_telegram_id: Optional[int] = None,
    ) -> int:
        """Create or update tenant userbot with session string and trial period"""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            conflict = await (await db.execute(
                """SELECT 1 FROM tenant_bots WHERE tenant_id != ? AND session_string IS NOT NULL
                   AND (phone = ? OR (telegram_user_id IS NOT NULL AND telegram_user_id = ?)) LIMIT 1""",
                (tenant_id, phone, telegram_user_id),
            )).fetchone()
            if conflict:
                raise ValueError("Bu Telegram hesabı başka bir çalışma alanına bağlı")
            cursor = await db.execute(
                "SELECT id, bot_sub_expires_at FROM tenant_bots WHERE tenant_id = ? AND phone = ?",
                (tenant_id, phone)
            )
            row = await cursor.fetchone()
            if created_by_telegram_id is None:
                owner = await (await db.execute(
                    "SELECT telegram_id FROM tenants WHERE id = ?", (tenant_id,)
                )).fetchone()
                if not owner:
                    raise ValueError("Çalışma alanı bulunamadı")
                created_by_telegram_id = int(owner[0])
            now = datetime.utcnow()
            trial_sub = (now + timedelta(days=trial_days)).isoformat()

            if row:
                bot_id = int(row["id"])
                await db.execute(
                    """
                    UPDATE tenant_bots
                    SET bot_name = ?, session_string = ?, telegram_user_id = ?,
                        is_active = 1, bot_sub_expires_at = COALESCE(bot_sub_expires_at, ?)
                    WHERE id = ?
                    """,
                    (bot_name, session_string, telegram_user_id, trial_sub, bot_id)
                )
            else:
                cursor = await db.execute(
                    """
                    INSERT INTO tenant_bots 
                    (tenant_id, phone, bot_name, telegram_user_id, session_string, is_active, bot_sub_expires_at)
                    VALUES (?, ?, ?, ?, ?, 1, ?)
                    """,
                    (tenant_id, phone, bot_name, telegram_user_id, session_string, trial_sub)
                )
                if cursor.lastrowid is None:
                    raise RuntimeError("Failed to insert tenant bot: lastrowid is None")
                bot_id = cursor.lastrowid

                # Ensure default DM settings row exists
                await db.execute(
                    """
                    INSERT OR IGNORE INTO tenant_bot_dm_settings (bot_id, welcome_message, character_id)
                    VALUES (?, 'Selam! Nasıl yardımcı olabilirim?', 'custom')
                    """,
                    (bot_id,)
                )

                # Ensure default group template exists
                await db.execute(
                    """
                    INSERT INTO tenant_bot_templates (bot_id, tenant_id, owner_telegram_id, template_text, interval_minutes)
                    VALUES (?, ?, ?, '{Selamlar|Merhaba|İyi günler} arkadaşlar! Detaylar için DM yazabilirsiniz.', 30)
                    """,
                    (bot_id, tenant_id, created_by_telegram_id)
                )

            # A pending bot row can be created before its Telegram session is reauthorized.
            await db.execute(
                """INSERT OR IGNORE INTO tenant_bot_dm_settings (bot_id)
                   VALUES (?)""",
                (bot_id,),
            )
            await db.execute(
                """INSERT INTO tenant_bot_templates (bot_id, tenant_id, owner_telegram_id, template_text, interval_minutes)
                   SELECT ?, ?, ?, '{Selamlar|Merhaba|İyi günler} arkadaşlar! Detaylar için DM yazabilirsiniz.', 30
                   WHERE NOT EXISTS (SELECT 1 FROM tenant_bot_templates WHERE bot_id = ?)""",
                (bot_id, tenant_id, created_by_telegram_id, bot_id),
            )

            await db.commit()
            return bot_id

    # ---------------- GROUP OPERATIONS ---------------- #

    async def sync_bot_groups(self, bot_id: int, groups: List[Dict[str, Any]]) -> None:
        """Sync discovered Telegram groups for a bot"""
        async with aiosqlite.connect(self.db_path) as db:
            for g in groups:
                await db.execute(
                    """
                    INSERT INTO tenant_bot_groups 
                    (bot_id, telegram_group_id, group_title, group_username, member_count, can_send_messages)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(bot_id, telegram_group_id) DO UPDATE SET
                        group_title = excluded.group_title,
                        group_username = excluded.group_username,
                        member_count = excluded.member_count,
                        can_send_messages = excluded.can_send_messages,
                        is_active = CASE
                            WHEN excluded.can_send_messages = 0 THEN 0
                            ELSE tenant_bot_groups.is_active
                        END
                    """,
                    (
                        bot_id,
                        g["telegram_group_id"],
                        g["group_title"],
                        g.get("group_username"),
                        g.get("member_count", 0),
                        1 if g.get("can_send_messages", True) else 0
                    )
                )
            await db.commit()

    async def get_bot_groups(self, bot_id: int) -> List[Dict[str, Any]]:
        """Get all groups for a bot"""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM tenant_bot_groups WHERE bot_id = ? ORDER BY group_title ASC",
                (bot_id,)
            )
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

    async def toggle_bot_group(self, bot_id: int, group_id: int, is_active: bool) -> None:
        """Toggle active messaging status for a group"""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute('BEGIN IMMEDIATE')
            from core.trial_access import trial_limits_groups, GROUPS
            if is_active and await trial_limits_groups(db, bot_id):
                count = await (await db.execute(
                    'SELECT COUNT(*) FROM tenant_bot_groups WHERE bot_id=? AND is_active=1 AND id!=?',
                    (bot_id, group_id))).fetchone()
                if count and count[0] >= GROUPS:
                    raise ValueError('Denemede en fazla 3 grup seçilebilir; önce bir grubu kapatın')
            await db.execute(
                """UPDATE tenant_bot_groups SET is_active = ?
                   WHERE bot_id = ? AND id = ? AND (? = 0 OR can_send_messages = 1)""",
                (1 if is_active else 0, bot_id, group_id, 1 if is_active else 0)
            )
            await db.commit()

    async def create_broadcast_job(
        self,
        bot_id: int,
        tenant_id: int,
        owner_telegram_id: int,
        template_id: int,
    ) -> int:
        """Queue one delivery to every explicitly selected, writable group."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            bot = await (await db.execute(
                """SELECT automation_enabled, is_active, bot_sub_expires_at
                   FROM tenant_bots WHERE id = ? AND tenant_id = ?""",
                (bot_id, tenant_id),
            )).fetchone()
            if not bot:
                raise ValueError("Bot bulunamadı")
            if not bot["automation_enabled"]:
                raise ValueError("Önce bot otomasyonunu açın")
            if not bot["is_active"] or not bot["bot_sub_expires_at"] or str(bot["bot_sub_expires_at"]) <= datetime.utcnow().isoformat():
                raise ValueError("Aktif bot lisansı gerekli")
            template = await (await db.execute(
                """SELECT id FROM tenant_bot_templates
                   WHERE id = ? AND bot_id = ? AND tenant_id = ? AND owner_telegram_id = ?""",
                (template_id, bot_id, tenant_id, owner_telegram_id),
            )).fetchone()
            if not template:
                raise ValueError("Yayın taslağı bulunamadı")
            active = await (await db.execute(
                """SELECT COUNT(*) FROM tenant_broadcast_jobs
                   WHERE bot_id = ? AND status IN ('queued', 'running')""",
                (bot_id,),
            )).fetchone()
            if active and int(active[0]) > 0:
                raise ValueError("Bu bot için zaten bekleyen bir yayın var")
            groups = list(await (await db.execute(
                """SELECT id, telegram_group_id FROM tenant_bot_groups
                   WHERE bot_id = ? AND is_active = 1 AND can_send_messages = 1
                   ORDER BY id LIMIT 100""",
                (bot_id,),
            )).fetchall())
            if not groups:
                raise ValueError("Yayın için seçili ve yazılabilir grup yok")
            from core.trial_access import trial_limits_groups, GROUPS
            if await trial_limits_groups(db, bot_id) and len(groups) > GROUPS:
                raise ValueError('Denemede en fazla 3 grup seçilebilir')
            cursor = await db.execute(
                """INSERT INTO tenant_broadcast_jobs
                   (tenant_id, bot_id, owner_telegram_id, template_id, total_targets)
                   VALUES (?, ?, ?, ?, ?)""",
                (tenant_id, bot_id, owner_telegram_id, template_id, len(groups)),
            )
            if cursor.lastrowid is None:
                raise RuntimeError("Failed to insert tenant broadcast job: lastrowid is None")
            job_id = cursor.lastrowid
            await db.executemany(
                """INSERT INTO tenant_broadcast_deliveries
                   (job_id, group_id, telegram_group_id) VALUES (?, ?, ?)""",
                [(job_id, int(group["id"]), int(group["telegram_group_id"])) for group in groups],
            )
            await self._insert_audit_event(
                db, tenant_id, "broadcast", "broadcast.queued",
                f"Toplu yayın #{job_id} {len(groups)} grup için kuyruğa alındı",
                actor_telegram_id=owner_telegram_id, target_type="broadcast_job",
                target_id=job_id, metadata={"bot_id": bot_id, "template_id": template_id,
                                            "target_count": len(groups)},
            )
            await db.commit()
            return job_id

    async def list_broadcast_jobs(self, bot_id: int, tenant_id: int, limit: int = 20) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (await db.execute(
                """SELECT j.*, t.template_text
                   FROM tenant_broadcast_jobs j
                   JOIN tenant_bots b ON b.id = j.bot_id AND b.tenant_id = j.tenant_id
                   JOIN tenant_bot_templates t ON t.id = j.template_id
                   WHERE j.bot_id = ? AND j.tenant_id = ?
                   ORDER BY j.id DESC LIMIT ?""",
                (bot_id, tenant_id, max(1, min(limit, 100))),
            )).fetchall()
            return [dict(row) for row in rows]

    async def claim_next_broadcast_job(self, bot_id: int) -> Optional[Dict[str, Any]]:
        """Atomically claim a queued job for this bot's single worker."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("BEGIN IMMEDIATE")
            row = await (await db.execute(
                """SELECT j.*, t.template_text FROM tenant_broadcast_jobs j
                   JOIN tenant_bot_templates t ON t.id = j.template_id
                   WHERE j.bot_id = ? AND j.status = 'queued' ORDER BY j.id LIMIT 1""",
                (bot_id,),
            )).fetchone()
            if not row:
                await db.rollback()
                return None
            await db.execute(
                "UPDATE tenant_broadcast_jobs SET status = 'running', started_at = CURRENT_TIMESTAMP WHERE id = ?",
                (int(row["id"]),),
            )
            await db.commit()
            return dict(row)

    async def get_pending_broadcast_deliveries(self, job_id: int) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (await db.execute(
                """SELECT d.*, g.is_active, g.can_send_messages FROM tenant_broadcast_deliveries d
                   JOIN tenant_bot_groups g ON g.id = d.group_id
                   WHERE d.job_id = ? AND d.status = 'pending'
                   ORDER BY d.id""",
                (job_id,),
            )).fetchall()
            return [dict(row) for row in rows]

    async def record_broadcast_delivery(
        self,
        job_id: int,
        delivery_id: int,
        status: str,
        telegram_message_id: Optional[int] = None,
        error: Optional[str] = None,
    ) -> None:
        if status not in ("sent", "failed", "skipped"):
            raise ValueError("Geçersiz teslim durumu")
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """UPDATE tenant_broadcast_deliveries
                   SET status = ?, telegram_message_id = ?, error = ?, attempted_at = CURRENT_TIMESTAMP
                   WHERE id = ? AND job_id = ? AND status = 'pending'""",
                (status, telegram_message_id, (error or "")[:500] or None, delivery_id, job_id),
            )
            counts = await (await db.execute(
                """SELECT SUM(status = 'sent'), SUM(status IN ('failed', 'skipped')),
                          SUM(status = 'pending')
                   FROM tenant_broadcast_deliveries WHERE job_id = ?""",
                (job_id,),
            )).fetchone()
            sent, failed, pending = (int(value or 0) for value in counts) if counts else (0, 0, 0)
            paused = await (await db.execute(
                """SELECT b.automation_paused FROM tenant_broadcast_jobs j
                   JOIN tenant_bots b ON b.id = j.bot_id WHERE j.id = ?""", (job_id,),
            )).fetchone()
            state = ("queued" if paused and paused[0] else "running") if pending else ("completed" if sent else "failed")
            await db.execute(
                """UPDATE tenant_broadcast_jobs SET status = ?, sent_count = ?, failed_count = ?,
                   completed_at = CASE WHEN ? = 0 THEN CURRENT_TIMESTAMP ELSE completed_at END,
                   last_error = CASE WHEN ? IS NULL THEN last_error ELSE ? END
                   WHERE id = ?""",
                (state, sent, failed, pending, error, (error or "")[:500], job_id),
            )
            if pending == 0:
                job = await (await db.execute(
                    "SELECT tenant_id, bot_id, owner_telegram_id FROM tenant_broadcast_jobs WHERE id = ?",
                    (job_id,),
                )).fetchone()
                if job:
                    await self._insert_audit_event(
                        db, int(job[0]), "broadcast", f"broadcast.{state}",
                        f"Toplu yayın #{job_id} tamamlandı: {sent} başarılı, {failed} başarısız",
                        actor_telegram_id=int(job[2]), target_type="broadcast_job",
                        target_id=job_id, outcome="success" if state == "completed" else "failed",
                        metadata={"bot_id": int(job[1]), "sent_count": sent,
                                  "failed_count": failed},
                    )
            await db.commit()

    # ---------------- TEMPLATE & DM OPERATIONS ---------------- #

    async def get_bot_templates(self, bot_id: int, tenant_id: int,
                                owner_telegram_id: int) -> List[Dict[str, Any]]:
        """Get only this member's templates for a bot in their workspace."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """SELECT t.* FROM tenant_bot_templates t
                   JOIN tenant_bots b ON b.id = t.bot_id AND b.tenant_id = t.tenant_id
                   WHERE t.bot_id = ? AND t.tenant_id = ? AND t.owner_telegram_id = ?
                   ORDER BY t.id DESC""",
                (bot_id, tenant_id, owner_telegram_id)
            )
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

    async def save_bot_template(
        self,
        bot_id: int,
        tenant_id: int,
        owner_telegram_id: int,
        template_text: str,
        interval_minutes: int,
        template_id: Optional[int] = None
    ) -> int:
        """Save or update group message template"""
        async with aiosqlite.connect(self.db_path) as db:
            bot = await (await db.execute(
                "SELECT 1 FROM tenant_bots WHERE id = ? AND tenant_id = ?",
                (bot_id, tenant_id)
            )).fetchone()
            if not bot:
                raise ValueError("Bot bulunamadı")
            if template_id:
                cursor = await db.execute(
                    """
                    UPDATE tenant_bot_templates 
                    SET template_text = ?, interval_minutes = ?
                    WHERE id = ? AND bot_id = ? AND tenant_id = ? AND owner_telegram_id = ?
                    """,
                    (template_text, interval_minutes, template_id, bot_id, tenant_id, owner_telegram_id)
                )
                if cursor.rowcount == 0:
                    raise ValueError("Şablon bulunamadı")
                await db.commit()
                return template_id
            else:
                cursor = await db.execute(
                    """
                    INSERT INTO tenant_bot_templates
                        (bot_id, tenant_id, owner_telegram_id, template_text, interval_minutes)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (bot_id, tenant_id, owner_telegram_id, template_text, interval_minutes)
                )
                await db.commit()
                if cursor.lastrowid is None:
                    raise RuntimeError("Failed to insert tenant bot template: lastrowid is None")
                return cursor.lastrowid

    async def delete_bot_template(self, bot_id: int, tenant_id: int,
                                  owner_telegram_id: int, template_id: int) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                """DELETE FROM tenant_bot_templates
                   WHERE id = ? AND bot_id = ? AND tenant_id = ? AND owner_telegram_id = ?""",
                (template_id, bot_id, tenant_id, owner_telegram_id),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def get_bot_dm_settings(self, bot_id: int) -> Dict[str, Any]:
        """Get DM auto-reply settings"""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM tenant_bot_dm_settings WHERE bot_id = ?",
                (bot_id,)
            )
            row = await cursor.fetchone()
            if not row:
                return {
                    "bot_id": bot_id,
                    "is_enabled": True,
                    "welcome_message": "Selam! Nasıl yardımcı olabilirim?",
                    "rules_json": "[]",
                    "character_id": "custom",
                    "custom_prompt": "",
                    "gpt_enabled": False,
                    "first_reply_enabled": False,
                    "first_reply_text": "",
                    "services_json": "[]",
                    "invite_text": "",
                    "invite_url": "",
                }
            res = dict(row)
            try:
                res["rules"] = json.loads(res.get("rules_json") or "[]")
            except Exception:
                res["rules"] = []
            try:
                res["services"] = json.loads(res.get("services_json") or "[]")
            except Exception:
                res["services"] = []
            return res

    async def has_sent_first_reply(self, bot_id: int, chat_id: int) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            row = await (await db.execute(
                "SELECT 1 FROM tenant_dm_first_replies WHERE bot_id = ? AND chat_id = ?",
                (bot_id, chat_id),
            )).fetchone()
            return row is not None

    async def mark_first_reply_sent(self, bot_id: int, chat_id: int) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT OR IGNORE INTO tenant_dm_first_replies (bot_id, chat_id) VALUES (?, ?)",
                (bot_id, chat_id),
            )
            await db.commit()

    async def get_dm_preference(self, bot_id: int, chat_id: int) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            row = await (await db.execute(
                "SELECT enabled FROM tenant_dm_preferences WHERE bot_id = ? AND chat_id = ?",
                (bot_id, chat_id),
            )).fetchone()
            return bool(row[0]) if row else True

    async def set_dm_preference(self, bot_id: int, chat_id: int, enabled: bool) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """INSERT INTO tenant_dm_preferences (bot_id, chat_id, enabled, updated_at)
                   VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(bot_id, chat_id) DO UPDATE SET
                     enabled = excluded.enabled, updated_at = CURRENT_TIMESTAMP""",
                (bot_id, chat_id, 1 if enabled else 0),
            )
            await db.commit()

    async def update_bot_dm_settings(
        self,
        bot_id: int,
        is_enabled: bool,
        welcome_message: str,
        rules_json: str,
        character_id: str,
        custom_prompt: str,
        gpt_enabled: bool,
        first_reply_enabled: bool = False,
        first_reply_text: str = "",
        services_json: str = "[]",
        invite_text: str = "",
        invite_url: str = "",
    ) -> None:
        """Update DM auto-responder settings"""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO tenant_bot_dm_settings 
                (bot_id, is_enabled, welcome_message, rules_json, character_id, custom_prompt, gpt_enabled,
                 first_reply_enabled, first_reply_text, services_json, invite_text, invite_url, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(bot_id) DO UPDATE SET
                    is_enabled = excluded.is_enabled,
                    welcome_message = excluded.welcome_message,
                    rules_json = excluded.rules_json,
                    character_id = excluded.character_id,
                    custom_prompt = excluded.custom_prompt,
                    gpt_enabled = excluded.gpt_enabled,
                    first_reply_enabled = excluded.first_reply_enabled,
                    first_reply_text = excluded.first_reply_text,
                    services_json = excluded.services_json,
                    invite_text = excluded.invite_text,
                    invite_url = excluded.invite_url,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (bot_id, 1 if is_enabled else 0, welcome_message, rules_json, character_id,
                 custom_prompt, 1 if gpt_enabled else 0, 1 if first_reply_enabled else 0,
                 first_reply_text, services_json, invite_text, invite_url)
            )
            await db.commit()

    # ---------------- TELEGRAM STARS & BILLING ---------------- #

    async def billing_summary(self, tenant_id: int) -> Dict[str, Any]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            balance = await (await db.execute(
                "SELECT COALESCE(SUM(delta), 0) FROM tenant_credit_ledger WHERE tenant_id = ?", (tenant_id,)
            )).fetchone()
            bots = await (await db.execute(
                "SELECT id, bot_name, is_active, bot_sub_expires_at, gpt_addon_expires_at "
                "FROM tenant_bots WHERE tenant_id = ? ORDER BY id", (tenant_id,)
            )).fetchall()
            accounts = await (await db.execute(
                """SELECT a.id, a.account_name, a.dm_carrier, a.is_active,
                          l.bot_sub_expires_at, l.gpt_addon_expires_at
                   FROM tenant_accounts a
                   LEFT JOIN account_licenses l ON l.account_id = a.id
                   WHERE a.tenant_id = ? ORDER BY a.id""",
                (tenant_id,),
            )).fetchall()
            ledger = await (await db.execute(
                "SELECT id, delta, source, bot_id, item_type, note, created_at "
                "FROM tenant_credit_ledger WHERE tenant_id = ? ORDER BY id DESC LIMIT 50", (tenant_id,)
            )).fetchall()
            events = await (await db.execute(
                "SELECT id, bot_id, item_type, source, old_expires_at, new_expires_at, note, created_at "
                "FROM tenant_license_events WHERE tenant_id = ? ORDER BY id DESC LIMIT 50", (tenant_id,)
            )).fetchall()
            stars = await (await db.execute(
                """SELECT id, bot_id, account_id, item_type, stars_amount, status,
                          paid_at, refunded_at, refund_reason, created_at
                   FROM tenant_payments WHERE tenant_id=?
                   ORDER BY id DESC LIMIT 50""",
                (tenant_id,),
            )).fetchall()
            stars_totals = await (await db.execute(
                """SELECT
                     COALESCE(SUM(CASE WHEN status IN ('paid','refunded') THEN stars_amount ELSE 0 END),0) gross_xtr,
                     COALESCE(SUM(CASE WHEN status='refunded' THEN stars_amount ELSE 0 END),0) refunded_xtr,
                     SUM(CASE WHEN status='paid' THEN 1 ELSE 0 END) paid_count,
                     SUM(CASE WHEN status='refunded' THEN 1 ELSE 0 END) refund_count
                   FROM tenant_payments WHERE tenant_id=?""",
                (tenant_id,),
            )).fetchone()
            gross_xtr = int(stars_totals["gross_xtr"] or 0) if stars_totals else 0
            refunded_xtr = int(stars_totals["refunded_xtr"] or 0) if stars_totals else 0
            paid_count = int(stars_totals["paid_count"] or 0) if stars_totals else 0
            refund_count = int(stars_totals["refund_count"] or 0) if stars_totals else 0
            return {"balance": balance[0] if balance else 0, "bots": [dict(row) for row in bots],
                    "accounts": [dict(row) for row in accounts],
                    "ledger": [dict(row) for row in ledger], "license_events": [dict(row) for row in events],
                    "stars_payments": [dict(row) for row in stars],
                    "stars_financials": {
                        "gross_xtr": gross_xtr,
                        "refunded_xtr": refunded_xtr,
                        "net_xtr": gross_xtr - refunded_xtr,
                        "paid_count": paid_count,
                        "refund_count": refund_count,
                    }}

    async def subscriber_list(self) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (await db.execute("""
                SELECT t.id AS tenant_id, t.telegram_id, t.username, t.first_name,
                       t.last_name, t.created_at, COUNT(b.id) AS bot_count,
                       SUM(CASE WHEN datetime(b.bot_sub_expires_at) > datetime('now') THEN 1 ELSE 0 END) AS active_licenses,
                       COALESCE((SELECT SUM(l.delta) FROM tenant_credit_ledger l WHERE l.tenant_id=t.id), 0) AS credit_balance,
                       (SELECT MAX(p.paid_at) FROM tenant_payments p WHERE p.tenant_id=t.id AND p.status='paid') AS last_paid_at
                FROM tenants t LEFT JOIN tenant_bots b ON b.tenant_id=t.id
                GROUP BY t.id ORDER BY t.id DESC
            """)).fetchall()
            return [dict(row) for row in rows]

    async def grant_credits(self, tenant_id: int, amount: int, actor: int, note: str,
                            request_id: str) -> Dict[str, Any]:
        if not 1 <= amount <= MAX_ADMIN_CREDIT_GRANT or not note.strip() or not request_id:
            raise ValueError("Geçersiz kredi işlemi")
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("BEGIN IMMEDIATE")
            exists = await (await db.execute("SELECT 1 FROM tenants WHERE id=?", (tenant_id,))).fetchone()
            if not exists:
                raise ValueError("Abone bulunamadı")
            existing = await (await db.execute(
                "SELECT tenant_id, delta FROM tenant_credit_ledger WHERE request_id=?", (request_id,)
            )).fetchone()
            if existing:
                if existing[0] != tenant_id or existing[1] != amount:
                    raise ValueError("İşlem kimliği başka bir işlemde kullanıldı")
                balance = await (await db.execute(
                    "SELECT COALESCE(SUM(delta),0) FROM tenant_credit_ledger WHERE tenant_id=?", (tenant_id,)
                )).fetchone()
                return {"applied": False, "balance": balance[0] if balance else 0}
            await db.execute("""INSERT INTO tenant_credit_ledger
                (tenant_id, delta, source, actor_telegram_id, note, request_id)
                VALUES (?, ?, 'admin_grant', ?, ?, ?)""",
                (tenant_id, amount, actor, note.strip(), request_id))
            await self._insert_audit_event(
                db, tenant_id, "billing", "credit.granted",
                f"{amount} platform kredisi eklendi",
                actor_telegram_id=actor, actor_role="super_admin",
                target_type="tenant", target_id=tenant_id,
                metadata={"amount": amount, "note": note.strip()}, request_id=request_id,
            )
            balance = await (await db.execute(
                "SELECT SUM(delta) FROM tenant_credit_ledger WHERE tenant_id=?", (tenant_id,)
            )).fetchone()
            await db.commit()
            return {"applied": True, "balance": (balance[0] or 0) if balance else 0}

    async def extend_license(self, tenant_id: int, bot_id: int, item_type: str,
                             actor: int, note: str, request_id: str,
                             source: str, credit_cost: int = 0, days: int = 30) -> Dict[str, Any]:
        if item_type not in ("bot_subscription", "gpt_addon") or source not in ("admin", "credit"):
            raise ValueError("Geçersiz lisans tipi")
        if not 1 <= days <= 365 or not note.strip() or not request_id:
            raise ValueError("Geçersiz lisans işlemi")
        if source == "credit" and credit_cost <= 0:
            raise ValueError("Kredi bedeli gerekli")
        column = "bot_sub_expires_at" if item_type == "bot_subscription" else "gpt_addon_expires_at"
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("BEGIN IMMEDIATE")
            prior = await (await db.execute(
                "SELECT * FROM tenant_license_events WHERE request_id=?", (request_id,)
            )).fetchone()
            if prior:
                if (prior["tenant_id"] != tenant_id or prior["bot_id"] != bot_id
                    or prior["item_type"] != item_type or prior["source"] != source):
                    raise ValueError("İşlem kimliği başka bir işlemde kullanıldı")
                return {"applied": False, "expires_at": prior["new_expires_at"]}
            bot = await (await db.execute(
                f"SELECT {column} FROM tenant_bots WHERE id=? AND tenant_id=?", (bot_id, tenant_id)
            )).fetchone()
            if not bot:
                raise ValueError("Bot bulunamadı")
            if source == "credit":
                balance = await (await db.execute(
                    "SELECT COALESCE(SUM(delta),0) FROM tenant_credit_ledger WHERE tenant_id=?", (tenant_id,)
                )).fetchone()
                if (balance[0] if balance else 0) < credit_cost:
                    raise ValueError("Yetersiz kredi")
            old = bot[0]
            now = datetime.utcnow()
            base = max(now, datetime.fromisoformat(old)) if old else now
            expires = (base + timedelta(days=days)).isoformat()
            await db.execute(f"UPDATE tenant_bots SET {column}=? WHERE id=?", (expires, bot_id))
            if item_type == "bot_subscription":
                await db.execute("UPDATE tenant_bots SET is_active=1 WHERE id=?", (bot_id,))
            else:
                await db.execute("UPDATE tenant_bot_dm_settings SET gpt_enabled=1 WHERE bot_id=?", (bot_id,))
            await db.execute("""INSERT INTO tenant_license_events
                (tenant_id, bot_id, item_type, source, old_expires_at, new_expires_at,
                 actor_telegram_id, note, request_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (tenant_id, bot_id, item_type, source, old, expires, actor, note.strip(), request_id))
            if source == "credit":
                await db.execute("""INSERT INTO tenant_credit_ledger
                    (tenant_id, delta, source, actor_telegram_id, bot_id, item_type, note, request_id)
                    VALUES (?, ?, 'license_redemption', ?, ?, ?, ?, ?)""",
                    (tenant_id, -credit_cost, actor, bot_id, item_type, note.strip(), request_id))
            await self._insert_audit_event(
                db, tenant_id, "billing", "license.extended",
                f"{item_type} lisansı {days} gün uzatıldı",
                actor_telegram_id=actor, target_type="bot", target_id=bot_id,
                metadata={"item_type": item_type, "source": source, "days": days,
                          "old_expires_at": old, "new_expires_at": expires,
                          "credit_cost": credit_cost if source == "credit" else 0,
                          "note": note.strip()}, request_id=request_id,
            )
            await db.commit()
            return {"applied": True, "expires_at": expires}

    async def record_payment_intent(
        self,
        tenant_id: int,
        bot_id: Optional[int],
        item_type: str,
        stars_amount: int,
        invoice_payload: str,
        payer_telegram_id: Optional[int] = None,
        account_id: Optional[int] = None,
    ) -> int:
        """Record created invoice for tracking"""
        async with aiosqlite.connect(self.db_path) as db:
            # Freeze the verified first-touch source at invoice creation. A later
            # campaign visit must never reassign an existing invoice or payment.
            attribution = await (await db.execute(
                """SELECT link_id FROM growth_leads WHERE telegram_id=?
                   AND first_seen >= datetime('now','-7 days')""", (payer_telegram_id,)
            )).fetchone()
            cursor = await db.execute(
                """
                INSERT INTO tenant_payments 
                (tenant_id, bot_id, account_id, item_type, stars_amount, invoice_payload, payer_telegram_id, campaign_link_id, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending')
                """,
                (tenant_id, bot_id, account_id, item_type, stars_amount, invoice_payload, payer_telegram_id,
                 attribution[0] if attribution else None)
            )
            payment_id = cursor.lastrowid
            if payment_id is not None:
                await self._insert_audit_event(
                    db, tenant_id, "billing", "stars_invoice.created",
                    f"{stars_amount} Stars tutarında fatura oluşturuldu",
                    actor_telegram_id=payer_telegram_id, target_type="payment",
                    target_id=payment_id, outcome="pending",
                    metadata={"bot_id": bot_id, "account_id": account_id, "item_type": item_type,
                              "stars_amount": stars_amount},
                )
            await db.commit()
            if payment_id is None:
                raise RuntimeError("Failed to record payment intent: lastrowid is None")
            return int(payment_id)

    async def _intro_week_eligible_in_db(self, db: aiosqlite.Connection, tenant_id: int, bot_id: int) -> bool:
        """One paid starter week per independent Telegram account and workspace."""
        bot = await (await db.execute(
            """SELECT b.telegram_user_id, b.session_string, t.telegram_id AS owner_id,
                      t.role AS tenant_role, a.dm_carrier
               FROM tenant_bots b JOIN tenants t ON t.id=b.tenant_id
               LEFT JOIN tenant_accounts a ON a.id=b.account_id
               WHERE b.id=? AND b.tenant_id=?""", (bot_id, tenant_id)
        )).fetchone()
        if not bot or not bot["telegram_user_id"] or not bot["session_string"]:
            return False
        if bot["tenant_role"] == "super_admin" or bot["dm_carrier"] == "business":
            return False
        prior_payment = await (await db.execute(
            """SELECT 1 FROM tenant_payments p JOIN tenant_bots b ON b.id=p.bot_id
               WHERE p.item_type='intro_week' AND p.status='paid'
                 AND (p.tenant_id=? OR b.telegram_user_id=?) LIMIT 1""",
            (tenant_id, bot["telegram_user_id"])
        )).fetchone()
        if prior_payment:
            return False
        conflicting_trial = await (await db.execute(
            """SELECT 1 FROM tenant_trials WHERE bot_id!=?
               AND (tenant_id=? OR owner_telegram_id=? OR telegram_user_id=?) LIMIT 1""",
            (bot_id, tenant_id, bot["owner_id"], bot["telegram_user_id"])
        )).fetchone()
        if conflicting_trial:
            return False
        own_trial = await (await db.execute(
            "SELECT 1 FROM tenant_trials WHERE tenant_id=? AND bot_id=?",
            (tenant_id, bot_id)
        )).fetchone()
        return own_trial is not None

    async def intro_week_eligible(self, tenant_id: int, bot_id: int) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            return await self._intro_week_eligible_in_db(db, tenant_id, bot_id)

    async def apply_successful_payment(
        self,
        invoice_payload: str,
        telegram_payment_charge_id: str,
        provider_payment_charge_id: Optional[str] = None,
        payer_telegram_id: Optional[int] = None,
        currency: Optional[str] = None,
        total_amount: Optional[int] = None,
    ) -> bool:
        """Process successful Stars payment and extend licenses"""
        if not telegram_payment_charge_id or payer_telegram_id is None or currency != "XTR" or total_amount is None:
            return False
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("BEGIN IMMEDIATE")
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """SELECT p.* FROM tenant_payments p
                   JOIN tenants t ON t.id = p.tenant_id
                   LEFT JOIN tenant_bots b ON b.id = p.bot_id AND b.tenant_id = p.tenant_id
                   LEFT JOIN tenant_accounts a ON a.id = p.account_id AND a.tenant_id = p.tenant_id
                   WHERE p.invoice_payload = ? AND p.status = 'pending'
                   AND (b.id IS NOT NULL OR a.id IS NOT NULL)
                   AND COALESCE(p.payer_telegram_id, t.telegram_id) = ? AND p.stars_amount = ?
                   AND p.item_type IN ('intro_week', 'bot_subscription', 'gpt_addon')""",
                (invoice_payload, payer_telegram_id, total_amount)
            )
            row = await cursor.fetchone()
            if not row:
                logger.warning("Stars payment rejected: pending intent, payer, or amount mismatch")
                return False

            duplicate = await db.execute(
                "SELECT 1 FROM tenant_payments WHERE telegram_payment_charge_id = ?",
                (telegram_payment_charge_id,)
            )
            if await duplicate.fetchone():
                return False

            payment_id = row["id"]
            bot_id = row["bot_id"]
            item_type = row["item_type"]
            if item_type == "intro_week" and not await self._intro_week_eligible_in_db(db, int(row["tenant_id"]), int(bot_id)):
                logger.warning("Stars introductory payment cannot be applied: account is no longer eligible")
                return False
            now = datetime.utcnow()
            new_exp: Optional[str] = None
            bot_previous_exp: Optional[str] = None
            bot_new_exp: Optional[str] = None
            account_previous_exp: Optional[str] = None
            account_new_exp: Optional[str] = None
            trial_previous_exp: Optional[str] = None
            trial_new_exp: Optional[str] = None

            # Extend the purchased entitlement without discarding remaining time.
            account_id = row["account_id"] if "account_id" in row.keys() else None
            if bot_id:
                bot_cursor = await db.execute(
                    "SELECT b.*, t.telegram_id AS owner_id FROM tenant_bots b JOIN tenants t ON t.id=b.tenant_id WHERE b.id = ?",
                    (bot_id,)
                )
                bot_row = await bot_cursor.fetchone()
                if bot_row:
                    if not account_id and bot_row["account_id"]:
                        account_id = bot_row["account_id"]
                    if item_type in ("bot_subscription", "intro_week"):
                        current_exp = bot_row["bot_sub_expires_at"]
                        bot_previous_exp = current_exp
                        base_date = datetime.fromisoformat(current_exp) if current_exp and current_exp > now.isoformat() else now
                        new_exp = (base_date + timedelta(days=7 if item_type == "intro_week" else 30)).isoformat()
                        bot_new_exp = new_exp
                        await db.execute(
                            "UPDATE tenant_bots SET bot_sub_expires_at = ?, is_active = 1 WHERE id = ?",
                            (new_exp, bot_id)
                        )
                        if item_type == "intro_week":
                            # The AI demo is limited by the same durable reservation mechanism
                            # as the free trial. A previous free trial on this bot is renewed once.
                            trial = await (await db.execute(
                                "SELECT expires_at FROM tenant_trials WHERE tenant_id=? AND bot_id=?",
                                (int(row["tenant_id"]), bot_id)
                            )).fetchone()
                            trial_previous_exp = trial["expires_at"] if trial else None
                            trial_base = max(now, datetime.fromisoformat(trial["expires_at"])) if trial else now
                            trial_exp = (trial_base + timedelta(days=7)).isoformat()
                            trial_new_exp = trial_exp
                            if trial:
                                await db.execute(
                                    "UPDATE tenant_trials SET started_at=?, expires_at=?, calls_used=0, tokens_reserved=0 WHERE tenant_id=? AND bot_id=?",
                                    (now.isoformat(), trial_exp, int(row["tenant_id"]), bot_id)
                                )
                            else:
                                await db.execute(
                                    "INSERT INTO tenant_trials(tenant_id,owner_telegram_id,telegram_user_id,bot_id,started_at,expires_at) VALUES(?,?,?,?,?,?)",
                                    (int(row["tenant_id"]), int(bot_row["owner_id"]), int(bot_row["telegram_user_id"]), bot_id, now.isoformat(), trial_exp)
                                )
                    elif item_type == "gpt_addon":
                        current_exp = bot_row["gpt_addon_expires_at"]
                        bot_previous_exp = current_exp
                        base_date = datetime.fromisoformat(current_exp) if current_exp and current_exp > now.isoformat() else now
                        new_exp = (base_date + timedelta(days=30)).isoformat()
                        bot_new_exp = new_exp
                        await db.execute(
                            "UPDATE tenant_bots SET gpt_addon_expires_at = ? WHERE id = ?",
                            (new_exp, bot_id)
                        )
                        # Also enable GPT in DM settings
                        await db.execute(
                            "UPDATE tenant_bot_dm_settings SET gpt_enabled = 1 WHERE bot_id = ?",
                            (bot_id,)
                        )

            # Sync account_licenses if account_id is identified
            if account_id:
                lic_cursor = await db.execute("SELECT * FROM account_licenses WHERE account_id = ?", (account_id,))
                lic_row = await lic_cursor.fetchone()
                if lic_row:
                    col = "bot_sub_expires_at" if item_type in ("bot_subscription", "intro_week") else "gpt_addon_expires_at"
                    current_exp = lic_row[col]
                    account_previous_exp = current_exp
                    base_date = datetime.fromisoformat(current_exp) if current_exp and current_exp > now.isoformat() else now
                    acct_new_exp = (base_date + timedelta(days=7 if item_type == "intro_week" else 30)).isoformat()
                    account_new_exp = acct_new_exp
                    await db.execute(f"UPDATE account_licenses SET {col} = ?, updated_at = CURRENT_TIMESTAMP WHERE account_id = ?", (acct_new_exp, account_id))
                else:
                    col = "bot_sub_expires_at" if item_type in ("bot_subscription", "intro_week") else "gpt_addon_expires_at"
                    acct_new_exp = (now + timedelta(days=7 if item_type == "intro_week" else 30)).isoformat()
                    account_new_exp = acct_new_exp
                    await db.execute(
                        f"INSERT INTO account_licenses (account_id, tenant_id, {col}) VALUES (?, ?, ?)",
                        (account_id, int(row["tenant_id"]), acct_new_exp)
                    )
                if not new_exp:
                    new_exp = acct_new_exp

            # The verified Telegram event and the exact entitlement delta are
            # persisted together. A refund can therefore reverse only this
            # purchase without discarding unrelated remaining license time.
            await db.execute(
                """UPDATE tenant_payments
                   SET status='paid', telegram_payment_charge_id=?,
                       provider_payment_charge_id=?, paid_at=CURRENT_TIMESTAMP,
                       bot_previous_expires_at=?, bot_new_expires_at=?,
                       account_previous_expires_at=?, account_new_expires_at=?,
                       trial_previous_expires_at=?, trial_new_expires_at=?
                   WHERE id=? AND status='pending'""",
                (telegram_payment_charge_id, provider_payment_charge_id,
                 bot_previous_exp, bot_new_exp, account_previous_exp,
                 account_new_exp, trial_previous_exp, trial_new_exp, payment_id),
            )

            await self._insert_audit_event(
                db, int(row["tenant_id"]), "billing", "stars_payment.paid",
                f"{total_amount} Stars ödemesi alındı ve lisans uzatıldı",
                actor_telegram_id=payer_telegram_id, target_type="payment",
                target_id=payment_id, outcome="success",
                metadata={"bot_id": bot_id, "account_id": account_id, "item_type": item_type,
                          "stars_amount": total_amount, "new_expires_at": new_exp},
            )

            await db.commit()
            logger.info(f"🎉 Payment successfully applied for bot {bot_id} / account {account_id}, item: {item_type}")
            return True

    async def validate_stars_checkout(self, invoice_payload: str, payer_telegram_id: int,
                                      currency: str, total_amount: int) -> bool:
        """Approve only a pending invoice owned by the paying Telegram user."""
        if currency != "XTR":
            return False
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """SELECT p.item_type, p.tenant_id, p.bot_id FROM tenant_payments p
                   JOIN tenants t ON t.id = p.tenant_id
                   LEFT JOIN tenant_bots b ON b.id = p.bot_id AND b.tenant_id = p.tenant_id
                   LEFT JOIN tenant_accounts a ON a.id = p.account_id AND a.tenant_id = p.tenant_id
                   WHERE p.invoice_payload = ? AND p.status = 'pending'
                     AND (b.id IS NOT NULL OR a.id IS NOT NULL)
                     AND COALESCE(p.payer_telegram_id, t.telegram_id) = ? AND p.stars_amount = ?
                     AND p.item_type IN ('intro_week', 'bot_subscription', 'gpt_addon')""",
                (invoice_payload, payer_telegram_id, total_amount)
            )
            intent = await cursor.fetchone()
            if not intent:
                return False
            if intent["item_type"] == "intro_week":
                # Existing invoice links can outlive the catalog. Reject the
                # pre-checkout before Stars are charged; a successful payment
                # already accepted before retirement is still honored below.
                return False
            return True

    async def refund_stars_payment(
        self,
        telegram_payment_charge_id: str,
        reason: str,
        api_caller: Callable[..., Any],
        actor_telegram_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Refund one verified license payment and reverse only its entitlement delta."""
        charge_id = telegram_payment_charge_id.strip()
        clean_reason = reason.strip()
        if not charge_id or not clean_reason:
            raise ValueError("Ödeme işlem kimliği ve iade gerekçesi gerekli")

        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("BEGIN IMMEDIATE")
            payment = await (await db.execute(
                "SELECT * FROM tenant_payments WHERE telegram_payment_charge_id=?",
                (charge_id,),
            )).fetchone()
            if not payment:
                raise ValueError("İade edilecek doğrulanmış Stars ödemesi bulunamadı")
            if payment["status"] == "refunded":
                return {
                    "status": "already_refunded",
                    "payment_id": int(payment["id"]),
                    "charge_id": charge_id,
                }
            if payment["status"] != "paid" or not payment["payer_telegram_id"]:
                raise ValueError("Yalnızca ödenmiş ve ödeme yapanı doğrulanmış kayıt iade edilebilir")
            await db.execute(
                """INSERT INTO tenant_payment_refunds
                   (payment_id, telegram_payment_charge_id, payer_telegram_id, reason, status)
                   VALUES (?, ?, ?, ?, 'requested')
                   ON CONFLICT(payment_id) DO UPDATE SET
                     reason=excluded.reason, status='requested', last_error=NULL""",
                (payment["id"], charge_id, payment["payer_telegram_id"], clean_reason),
            )
            await db.commit()
            payer_id = int(payment["payer_telegram_id"])

        try:
            api_result = api_caller(
                "refundStarPayment",
                user_id=payer_id,
                telegram_payment_charge_id=charge_id,
            )
            if hasattr(api_result, "__await__"):
                api_result = await api_result
            if api_result is False:
                raise RuntimeError("Telegram iade isteğini reddetti")
        except Exception as exc:
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute(
                    """UPDATE tenant_payment_refunds
                       SET status='failed', attempts=attempts+1, last_error=?
                       WHERE telegram_payment_charge_id=?""",
                    (str(exc)[:500], charge_id),
                )
                await db.commit()
            raise RuntimeError(f"Telegram Stars iadesi başarısız: {exc}") from exc

        def reversed_expiry(
            current_value: Optional[str],
            previous_value: Optional[str],
            applied_value: Optional[str],
            days: int,
        ) -> Optional[str]:
            if not current_value or not applied_value:
                return current_value
            current = datetime.fromisoformat(current_value)
            applied = datetime.fromisoformat(applied_value)
            if current <= datetime.utcnow():
                return current_value
            if current == applied:
                return previous_value or "1970-01-01T00:00:00"
            # Other paid/manual extensions may have happened before the refund.
            # Remove only this purchase's duration from the current aggregate.
            return (current - timedelta(days=days)).isoformat()

        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("BEGIN IMMEDIATE")
            payment = await (await db.execute(
                "SELECT * FROM tenant_payments WHERE telegram_payment_charge_id=?",
                (charge_id,),
            )).fetchone()
            if not payment:
                raise RuntimeError("Telegram iadesi yapıldı ancak yerel ödeme kaydı bulunamadı")
            if payment["status"] == "refunded":
                return {
                    "status": "already_refunded",
                    "payment_id": int(payment["id"]),
                    "charge_id": charge_id,
                }

            item_type = str(payment["item_type"])
            days = 7 if item_type == "intro_week" else 30
            license_column = (
                "bot_sub_expires_at"
                if item_type in ("bot_subscription", "intro_week")
                else "gpt_addon_expires_at"
            )
            bot_id = payment["bot_id"]
            account_id = payment["account_id"]
            now = datetime.utcnow()

            if bot_id:
                bot = await (await db.execute(
                    f"SELECT {license_column} FROM tenant_bots WHERE id=? AND tenant_id=?",
                    (bot_id, payment["tenant_id"]),
                )).fetchone()
                if bot:
                    reverted = reversed_expiry(
                        bot[license_column], payment["bot_previous_expires_at"],
                        payment["bot_new_expires_at"], days,
                    )
                    await db.execute(
                        f"UPDATE tenant_bots SET {license_column}=? WHERE id=?",
                        (reverted, bot_id),
                    )
                    active = bool(reverted and datetime.fromisoformat(reverted) > now)
                    if item_type in ("bot_subscription", "intro_week") and not active:
                        await db.execute("UPDATE tenant_bots SET is_active=0 WHERE id=?", (bot_id,))
                    if item_type == "gpt_addon" and not active:
                        await db.execute(
                            "UPDATE tenant_bot_dm_settings SET gpt_enabled=0 WHERE bot_id=?",
                            (bot_id,),
                        )

            if account_id:
                account_license = await (await db.execute(
                    f"SELECT {license_column} FROM account_licenses WHERE account_id=? AND tenant_id=?",
                    (account_id, payment["tenant_id"]),
                )).fetchone()
                if account_license:
                    reverted = reversed_expiry(
                        account_license[license_column],
                        payment["account_previous_expires_at"],
                        payment["account_new_expires_at"], days,
                    )
                    await db.execute(
                        f"UPDATE account_licenses SET {license_column}=?, updated_at=CURRENT_TIMESTAMP "
                        "WHERE account_id=?",
                        (reverted, account_id),
                    )

            if item_type == "intro_week" and bot_id and payment["trial_new_expires_at"]:
                trial = await (await db.execute(
                    "SELECT expires_at FROM tenant_trials WHERE tenant_id=? AND bot_id=?",
                    (payment["tenant_id"], bot_id),
                )).fetchone()
                if trial:
                    reverted = reversed_expiry(
                        trial["expires_at"], payment["trial_previous_expires_at"],
                        payment["trial_new_expires_at"], days,
                    )
                    await db.execute(
                        "UPDATE tenant_trials SET expires_at=? WHERE tenant_id=? AND bot_id=?",
                        (reverted, payment["tenant_id"], bot_id),
                    )

            await db.execute(
                """UPDATE tenant_payments
                   SET status='refunded', refunded_at=CURRENT_TIMESTAMP, refund_reason=?
                   WHERE id=? AND status='paid'""",
                (clean_reason, payment["id"]),
            )
            await db.execute(
                """UPDATE tenant_payment_refunds
                   SET status='refunded', attempts=attempts+1, last_error=NULL,
                       refunded_at=CURRENT_TIMESTAMP
                   WHERE payment_id=?""",
                (payment["id"],),
            )
            await self._insert_audit_event(
                db, int(payment["tenant_id"]), "billing", "stars_payment.refunded",
                f"{payment['stars_amount']} Stars ödemesi iade edildi ve lisans geri alındı",
                actor_telegram_id=actor_telegram_id,
                target_type="payment", target_id=payment["id"], outcome="success",
                metadata={"bot_id": bot_id, "account_id": account_id,
                          "item_type": item_type, "stars_amount": payment["stars_amount"],
                          "reason": clean_reason},
                request_id=f"stars-refund:{payment['id']}",
            )
            await db.commit()
            return {
                "status": "refunded",
                "payment_id": int(payment["id"]),
                "charge_id": charge_id,
                "amount": int(payment["stars_amount"]),
                "item_type": item_type,
                "bot_id": bot_id,
                "account_id": account_id,
                "license_reversed": True,
            }

    # ==================== Telegram Business & Account Operations ====================

    async def get_or_create_account(
        self, tenant_id: int, owner_telegram_id: int, account_name: str, dm_carrier: str = "userbot"
    ) -> Dict[str, Any]:
        """Fetch existing tenant account or create a new one."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM tenant_accounts WHERE tenant_id = ? AND owner_telegram_id = ?",
                (tenant_id, owner_telegram_id)
            )
            row = await cursor.fetchone()
            if row:
                return dict(row)
            cursor = await db.execute(
                """INSERT INTO tenant_accounts (tenant_id, owner_telegram_id, account_name, dm_carrier)
                   VALUES (?, ?, ?, ?)""",
                (tenant_id, owner_telegram_id, account_name, dm_carrier)
            )
            account_id = cursor.lastrowid
            await db.execute(
                "INSERT OR IGNORE INTO account_licenses (account_id, tenant_id) VALUES (?, ?)",
                (account_id, tenant_id)
            )
            await db.commit()
            return {
                "id": account_id,
                "tenant_id": tenant_id,
                "owner_telegram_id": owner_telegram_id,
                "account_name": account_name,
                "dm_carrier": dm_carrier,
                "is_active": 1,
            }

    async def get_account(self, account_id: int) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT * FROM tenant_accounts WHERE id = ?", (account_id,))
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def get_account_dm_settings(self, account_id: int) -> Dict[str, Any]:
        defaults: Dict[str, Any] = {
            "account_id": account_id, "is_enabled": False, "gpt_enabled": False,
            "first_reply_enabled": False, "first_reply_text": "", "welcome_message": "",
            "services": [], "invite_text": "", "invite_url": "", "persona_prompt": "",
            "tone": "warm", "adult_mode_enabled": False,
        }
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (await db.execute(
                "SELECT * FROM account_dm_settings WHERE account_id = ?", (account_id,)
            )).fetchone()
        if not row:
            return defaults
        settings = dict(row)
        try:
            settings["services"] = json.loads(settings.get("services_json") or "[]")
        except (TypeError, ValueError):
            settings["services"] = []
        return settings

    async def update_account_dm_settings(self, account_id: int, tenant_id: int, settings: Dict[str, Any]) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """INSERT INTO account_dm_settings
                   (account_id, tenant_id, is_enabled, gpt_enabled, first_reply_enabled,
                    first_reply_text, welcome_message, services_json, invite_text, invite_url,
                    persona_prompt, tone, adult_mode_enabled)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(account_id) DO UPDATE SET
                    is_enabled=excluded.is_enabled, gpt_enabled=excluded.gpt_enabled,
                    first_reply_enabled=excluded.first_reply_enabled,
                    first_reply_text=excluded.first_reply_text, welcome_message=excluded.welcome_message,
                    services_json=excluded.services_json, invite_text=excluded.invite_text,
                    invite_url=excluded.invite_url, persona_prompt=excluded.persona_prompt,
                    tone=excluded.tone, adult_mode_enabled=excluded.adult_mode_enabled,
                    updated_at=CURRENT_TIMESTAMP""",
                (account_id, tenant_id, int(settings["is_enabled"]), int(settings["gpt_enabled"]),
                 int(settings["first_reply_enabled"]), settings["first_reply_text"],
                 settings["welcome_message"], json.dumps(settings["services"], ensure_ascii=False),
                 settings["invite_text"], settings["invite_url"], settings["persona_prompt"],
                 settings["tone"], int(settings["adult_mode_enabled"]))
            )
            if not settings["adult_mode_enabled"]:
                await db.execute(
                    "UPDATE account_dm_threads SET adult_opt_in = 0 WHERE account_id = ?", (account_id,)
                )
            await db.commit()

    async def find_unique_account_by_owner(self, owner_telegram_id: int) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            rows = list(await (await db.execute(
                "SELECT * FROM tenant_accounts WHERE owner_telegram_id = ? LIMIT 2",
                (owner_telegram_id,)
            )).fetchall())
            return dict(rows[0]) if len(rows) == 1 else None

    async def get_accounts_by_tenant(self, tenant_id: int) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """SELECT a.*, l.bot_sub_expires_at, l.gpt_addon_expires_at,
                          c.connection_id, c.can_reply, c.is_active as business_active
                   FROM tenant_accounts a
                   LEFT JOIN account_licenses l ON l.account_id = a.id
                   LEFT JOIN tenant_business_connections c ON c.account_id = a.id AND c.is_active = 1
                   WHERE a.tenant_id = ?
                   ORDER BY a.id ASC""",
                (tenant_id,)
            )
            return [dict(r) for r in await cursor.fetchall()]

    async def set_account_dm_carrier(self, account_id: int, carrier: str) -> bool:
        if carrier not in ("userbot", "business"):
            return False
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE tenant_accounts SET dm_carrier = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (carrier, account_id)
            )
            await db.commit()
            return True

    async def get_account_license(self, account_id: int) -> Dict[str, Any]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT * FROM account_licenses WHERE account_id = ?", (account_id,))
            row = await cursor.fetchone()
            if not row:
                return {"bot_sub_active": False, "gpt_addon_active": False, "bot_sub_expires_at": None, "gpt_addon_expires_at": None}
            now = datetime.utcnow().isoformat()
            sub_exp = row["bot_sub_expires_at"]
            gpt_exp = row["gpt_addon_expires_at"]
            return {
                "bot_sub_active": bool(sub_exp and sub_exp > now),
                "gpt_addon_active": bool(gpt_exp and gpt_exp > now),
                "bot_sub_expires_at": sub_exp,
                "gpt_addon_expires_at": gpt_exp,
            }

    async def grant_account_license(
        self,
        account_id: int,
        item_type: str = "bot_subscription",
        days: int = 30,
        tenant_id: int = 1,
    ) -> Dict[str, Any]:
        """Grants or extends an account license."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            col = "bot_sub_expires_at" if item_type in ("bot_subscription", "intro_week") else "gpt_addon_expires_at"
            now = datetime.utcnow()
            cursor = await db.execute("SELECT * FROM account_licenses WHERE account_id = ?", (account_id,))
            row = await cursor.fetchone()
            if row and row[col]:
                current_exp = row[col]
                base_date = datetime.fromisoformat(current_exp) if current_exp > now.isoformat() else now
                new_exp = (base_date + timedelta(days=days)).isoformat()
                await db.execute(f"UPDATE account_licenses SET {col} = ?, updated_at = CURRENT_TIMESTAMP WHERE account_id = ?", (new_exp, account_id))
            elif row:
                new_exp = (now + timedelta(days=days)).isoformat()
                await db.execute(f"UPDATE account_licenses SET {col} = ?, updated_at = CURRENT_TIMESTAMP WHERE account_id = ?", (new_exp, account_id))
            else:
                new_exp = (now + timedelta(days=days)).isoformat()
                await db.execute(f"INSERT INTO account_licenses (account_id, tenant_id, {col}) VALUES (?, ?, ?)", (account_id, tenant_id, new_exp))
            await db.commit()
            return {"account_id": account_id, "item_type": item_type, "expires_at": new_exp, "status": "active"}

    async def revoke_account_license(
        self,
        account_id: int,
        item_type: str = "bot_subscription",
    ) -> Dict[str, Any]:
        """Revokes an account license on refund."""
        async with aiosqlite.connect(self.db_path) as db:
            col = "bot_sub_expires_at" if item_type in ("bot_subscription", "intro_week") else "gpt_addon_expires_at"
            await db.execute(f"UPDATE account_licenses SET {col} = '1970-01-01T00:00:00', updated_at = CURRENT_TIMESTAMP WHERE account_id = ?", (account_id,))
            await db.commit()
            return {"account_id": account_id, "item_type": item_type, "status": "revoked"}


    async def upsert_business_connection(
        self,
        account_id: int,
        bot_telegram_id: int,
        connection_id: str,
        user_telegram_id: int,
        dc_id: int,
        can_reply: bool,
        is_active: bool,
        raw_rights_json: str = "{}"
    ) -> Dict[str, Any]:
        """Record or update a Telegram Business Connection with generation tracking."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            if is_active:
                await db.execute(
                    """UPDATE tenant_business_connections SET is_active = 0, updated_at = CURRENT_TIMESTAMP
                       WHERE account_id = ? AND connection_id != ?""",
                    (account_id, connection_id)
                )
            cursor = await db.execute(
                "SELECT * FROM tenant_business_connections WHERE connection_id = ?", (connection_id,)
            )
            existing = await cursor.fetchone()
            if existing:
                generation = existing["generation"] + 1 if (is_active and not existing["is_active"]) else existing["generation"]
                await db.execute(
                    """UPDATE tenant_business_connections
                       SET account_id = ?, bot_telegram_id = ?, user_telegram_id = ?,
                           dc_id = ?, can_reply = ?, is_active = ?, generation = ?,
                           raw_rights_json = ?, updated_at = CURRENT_TIMESTAMP
                       WHERE connection_id = ?""",
                    (account_id, bot_telegram_id, user_telegram_id, dc_id,
                     int(can_reply), int(is_active), generation, raw_rights_json, connection_id)
                )
            else:
                generation = 1
                await db.execute(
                    """INSERT INTO tenant_business_connections
                       (account_id, bot_telegram_id, connection_id, user_telegram_id, dc_id, can_reply, is_active, generation, raw_rights_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (account_id, bot_telegram_id, connection_id, user_telegram_id, dc_id, int(can_reply), int(is_active), generation, raw_rights_json)
                )
            await db.commit()
            return {
                "account_id": account_id,
                "connection_id": connection_id,
                "can_reply": can_reply,
                "is_active": is_active,
                "generation": generation,
            }

    async def get_business_connection(self, connection_id: str) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT * FROM tenant_business_connections WHERE connection_id = ?", (connection_id,))
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def get_business_connection_by_account(self, account_id: int) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM tenant_business_connections WHERE account_id = ? AND is_active = 1 ORDER BY id DESC LIMIT 1",
                (account_id,)
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def seller_bot_account_count(self, bot_telegram_id: int) -> int:
        async with aiosqlite.connect(self.db_path) as db:
            row = await (await db.execute(
                """SELECT COUNT(DISTINCT account_id) FROM tenant_business_connections
                   WHERE bot_telegram_id = ? AND is_active = 1""", (bot_telegram_id,)
            )).fetchone()
            return int(row[0]) if row else 0

    async def record_business_update(
        self,
        update_id: str,
        connection_id: str,
        update_type: str,
        payload: Dict[str, Any],
        chat_id: Optional[int] = None,
        message_id: Optional[int] = None
    ) -> bool:
        """Idempotent record of incoming business updates in inbox. Returns False if duplicate."""
        async with aiosqlite.connect(self.db_path) as db:
            try:
                await db.execute(
                    """INSERT INTO business_update_inbox (update_id, connection_id, update_type, chat_id, message_id, payload_json)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (update_id, connection_id, update_type, chat_id, message_id, json.dumps(payload, ensure_ascii=False))
                )
                await db.commit()
                return True
            except aiosqlite.IntegrityError:
                return False

    async def get_or_create_dm_thread(
        self, tenant_id: int, account_id: int, connection_id: str, chat_id: int, peer_name: str = ""
    ) -> Dict[str, Any]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM account_dm_threads WHERE account_id = ? AND connection_id = ? AND chat_id = ?",
                (account_id, connection_id, chat_id)
            )
            row = await cursor.fetchone()
            if row:
                return dict(row)
            await db.execute(
                """INSERT INTO account_dm_threads (tenant_id, account_id, connection_id, chat_id, peer_name)
                   VALUES (?, ?, ?, ?, ?)""",
                (tenant_id, account_id, connection_id, chat_id, peer_name)
            )
            await db.commit()
            return {
                "tenant_id": tenant_id, "account_id": account_id, "connection_id": connection_id,
                "chat_id": chat_id, "peer_name": peer_name, "is_paused": 0, "human_takeover": 0, "first_reply_sent": 0
            }

    async def set_thread_pause_state(
        self, account_id: int, connection_id: str, chat_id: int, is_paused: bool, human_takeover: bool = False
    ) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """UPDATE account_dm_threads
                   SET is_paused = ?, human_takeover = ?, updated_at = CURRENT_TIMESTAMP
                   WHERE account_id = ? AND connection_id = ? AND chat_id = ?""",
                (int(is_paused), int(human_takeover), account_id, connection_id, chat_id)
            )
            # If paused or takeover, cancel pending jobs
            if is_paused or human_takeover:
                await db.execute(
                    """UPDATE account_dm_jobs
                       SET status = 'cancelled', error = 'paused_or_human_takeover', updated_at = CURRENT_TIMESTAMP
                       WHERE account_id = ? AND connection_id = ? AND chat_id = ? AND status IN ('waiting', 'ready')""",
                    (account_id, connection_id, chat_id)
                )
            await db.commit()

    async def schedule_or_update_dm_job(
        self,
        tenant_id: int,
        account_id: int,
        connection_id: str,
        chat_id: int,
        incoming_text: str,
        message_id: int,
        generation: int,
        delay_seconds: int = 30
    ) -> Dict[str, Any]:
        """30-second debounce: append text to existing waiting job or create a new job."""
        due_at = (datetime.utcnow() + timedelta(seconds=delay_seconds)).isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(
                """UPDATE account_dm_threads SET last_message_text = ?, last_message_at = CURRENT_TIMESTAMP,
                   updated_at = CURRENT_TIMESTAMP WHERE account_id = ? AND connection_id = ? AND chat_id = ?""",
                (incoming_text, account_id, connection_id, chat_id)
            )
            cursor = await db.execute(
                """SELECT * FROM account_dm_jobs
                   WHERE account_id = ? AND connection_id = ? AND chat_id = ? AND status = 'waiting'
                   ORDER BY id DESC LIMIT 1""",
                (account_id, connection_id, chat_id)
            )
            existing = await cursor.fetchone()
            if existing:
                texts = json.loads(existing["accumulated_texts_json"])
                texts.append({"message_id": message_id, "text": incoming_text, "received_at": datetime.utcnow().isoformat()})
                await db.execute(
                    """UPDATE account_dm_jobs
                       SET accumulated_texts_json = ?, last_incoming_message_id = ?, due_at = ?, updated_at = CURRENT_TIMESTAMP
                       WHERE id = ?""",
                    (json.dumps(texts, ensure_ascii=False), message_id, due_at, existing["id"])
                )
                await db.commit()
                return {"job_id": existing["id"], "action": "updated", "due_at": due_at}
            else:
                texts = [{"message_id": message_id, "text": incoming_text, "received_at": datetime.utcnow().isoformat()}]
                cursor = await db.execute(
                    """INSERT INTO account_dm_jobs
                       (tenant_id, account_id, connection_id, chat_id, generation, status, accumulated_texts_json, last_incoming_message_id, due_at)
                       VALUES (?, ?, ?, ?, ?, 'waiting', ?, ?, ?)""",
                    (tenant_id, account_id, connection_id, chat_id, generation, json.dumps(texts, ensure_ascii=False), message_id, due_at)
                )
                job_id = cursor.lastrowid
                await db.commit()
                return {"job_id": job_id, "action": "created", "due_at": due_at}

    async def get_due_dm_jobs(self, bot_telegram_id: Optional[int] = None) -> List[Dict[str, Any]]:
        now = datetime.utcnow().isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """SELECT j.*, a.dm_carrier, c.can_reply, c.is_active as conn_active, c.dc_id,
                          t.is_paused, t.human_takeover, t.first_reply_sent,
                          l.bot_sub_expires_at, l.gpt_addon_expires_at
                   FROM account_dm_jobs j
                   JOIN tenant_accounts a ON a.id = j.account_id
                   JOIN tenant_business_connections c ON c.connection_id = j.connection_id
                   LEFT JOIN account_dm_threads t ON t.account_id = j.account_id AND t.connection_id = j.connection_id AND t.chat_id = j.chat_id
                   LEFT JOIN account_licenses l ON l.account_id = j.account_id
                   WHERE j.status = 'waiting' AND j.due_at <= ? AND j.generation = c.generation
                     AND (? IS NULL OR c.bot_telegram_id = ?)
                   ORDER BY j.due_at ASC LIMIT 50""",
                (now, bot_telegram_id, bot_telegram_id)
            )
            return [dict(r) for r in await cursor.fetchall()]

    async def get_dm_job(self, job_id: int) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (await db.execute(
                "SELECT * FROM account_dm_jobs WHERE id = ?", (job_id,)
            )).fetchone()
            return dict(row) if row else None

    async def complete_dm_job(self, job_id: int, thread_first_reply_sent: bool = True) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute("SELECT * FROM account_dm_jobs WHERE id = ?", (job_id,))
            row = await cursor.fetchone()
            if row:
                await db.execute(
                    "UPDATE account_dm_jobs SET status = 'completed', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (job_id,)
                )
                if thread_first_reply_sent:
                    await db.execute(
                        """UPDATE account_dm_threads
                           SET first_reply_sent = 1, updated_at = CURRENT_TIMESTAMP
                           WHERE account_id = ? AND connection_id = ? AND chat_id = ?""",
                        (row[2], row[3], row[4])
                    )
                await db.commit()

    async def cancel_dm_job(self, job_id: int, reason: str) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE account_dm_jobs SET status = 'cancelled', error = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (reason, job_id)
            )
            await db.commit()

    # ==================== Creator Media & Offers (Lara / Geisha Pilot) ====================

    async def create_creator_media(
        self, tenant_id: int, account_id: int, creator_name: str,
        media_type: str, title: str, description: str, storage_path: str
    ) -> int:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                """INSERT INTO creator_media (tenant_id, account_id, creator_name, media_type, title, description, storage_path, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'draft')""",
                (tenant_id, account_id, creator_name, media_type, title, description, storage_path)
            )
            media_id = cursor.lastrowid
            await db.commit()
            if media_id is None:
                raise RuntimeError("Failed to insert creator media: lastrowid is None")
            return media_id

    async def list_creator_media(self, tenant_id: int, creator_name: Optional[str] = None) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            if creator_name:
                cursor = await db.execute(
                    "SELECT * FROM creator_media WHERE tenant_id = ? AND creator_name = ? ORDER BY id DESC",
                    (tenant_id, creator_name)
                )
            else:
                cursor = await db.execute(
                    "SELECT * FROM creator_media WHERE tenant_id = ? ORDER BY id DESC",
                    (tenant_id,)
                )
            return [dict(r) for r in await cursor.fetchall()]

    async def create_creator_offer(
        self, media_id: int, seller_name: str, revenue_channel_id: int,
        revenue_channel_title: str, stars_price: int, delivery_mode: str = "secretary_dm"
    ) -> int:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                """INSERT INTO creator_offers (media_id, seller_name, revenue_channel_id, revenue_channel_title, stars_price, delivery_mode)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (media_id, seller_name, revenue_channel_id, revenue_channel_title, stars_price, delivery_mode)
            )
            offer_id = cursor.lastrowid
            await db.commit()
            if offer_id is None:
                raise RuntimeError("Failed to insert creator offer: lastrowid is None")
            return offer_id

    async def get_creator_offers(
        self, tenant_id: int, seller_name: Optional[str] = None, account_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            query = """SELECT o.*, m.tenant_id, m.account_id, m.title, m.description, m.media_type, m.storage_path
                       FROM creator_offers o
                       JOIN creator_media m ON m.id = o.media_id
                       WHERE m.tenant_id = ?"""
            params: List[Any] = [tenant_id]
            if seller_name:
                query += " AND o.seller_name = ?"
                params.append(seller_name)
            if account_id is not None:
                query += " AND m.account_id = ?"
                params.append(account_id)
            query += " ORDER BY o.id DESC"
            cursor = await db.execute(query, params)
            return [dict(r) for r in await cursor.fetchall()]

    async def record_paid_media_publication(
        self, offer_id: int, channel_id: int, telegram_message_id: int, request_id: str
    ) -> int:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                """INSERT INTO paid_media_publications (offer_id, channel_id, telegram_message_id, request_id, status, published_at)
                   VALUES (?, ?, ?, ?, 'published', CURRENT_TIMESTAMP)""",
                (offer_id, channel_id, telegram_message_id, request_id)
            )
            pub_id = cursor.lastrowid
            await db.commit()
            if pub_id is None:
                raise RuntimeError("Failed to insert paid media publication: lastrowid is None")
            return pub_id

    async def reserve_paid_media_publication(self, offer_id: int, chat_id: int, request_id: str) -> int:
        """Reserve a delivery key before network I/O; never replay an uncertain send."""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                """INSERT INTO paid_media_publications (offer_id, channel_id, request_id, status)
                   VALUES (?, ?, ?, 'pending')""",
                (offer_id, chat_id, request_id)
            )
            await db.commit()
            if cursor.lastrowid is None:
                raise RuntimeError("Paid media reservation failed")
            return int(cursor.lastrowid)

    async def complete_paid_media_publication(self, publication_id: int, telegram_message_id: int) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """UPDATE paid_media_publications SET telegram_message_id = ?, status = 'published',
                   published_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'pending'""",
                (telegram_message_id, publication_id)
            )
            await db.commit()

    async def record_creator_sale(
        self,
        offer_id: int,
        seller_name: str,
        stars_amount: int,
        telegram_transaction_id: str,
        buyer_telegram_id: Optional[int] = None,
        publication_id: Optional[int] = None,
        raw_event: Optional[Dict[str, Any]] = None
    ) -> bool:
        """Idempotently records a verified Telegram Stars sale for creator content."""
        async with aiosqlite.connect(self.db_path) as db:
            try:
                await db.execute(
                    """INSERT INTO creator_sales_ledger
                       (offer_id, publication_id, seller_name, buyer_telegram_id, stars_amount, telegram_transaction_id, raw_event_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (offer_id, publication_id, seller_name, buyer_telegram_id, stars_amount,
                     telegram_transaction_id, json.dumps(raw_event or {}, ensure_ascii=False))
                )
                await db.commit()
                return True
            except aiosqlite.IntegrityError:
                return False

    async def record_creator_refund(
        self,
        original_transaction_id: str,
        refund_transaction_id: str,
        reason: str = "refund",
        raw_event: Optional[Dict[str, Any]] = None
    ) -> bool:
        """Records a reverse entry (ters kayıt) for a refunded Telegram Stars transaction without deleting original history."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM creator_sales_ledger WHERE telegram_transaction_id = ? AND is_refund = 0",
                (original_transaction_id,)
            )
            original = await cursor.fetchone()
            if not original:
                return False
            try:
                await db.execute(
                    """INSERT INTO creator_sales_ledger
                       (offer_id, publication_id, seller_name, buyer_telegram_id, stars_amount, telegram_transaction_id, is_refund, raw_event_json)
                       VALUES (?, ?, ?, ?, ?, ?, 1, ?)""",
                    (original["offer_id"], original["publication_id"], original["seller_name"],
                     original["buyer_telegram_id"], -abs(original["stars_amount"]),
                     refund_transaction_id,
                     json.dumps({"reversal_for": original_transaction_id, "reason": reason, "raw": raw_event or {}}, ensure_ascii=False))
                )
                await db.commit()
                return True
            except aiosqlite.IntegrityError:
                return False

    async def get_creator_revenue_summary(
        self, seller_name: str, tenant_id: Optional[int] = None, account_id: Optional[int] = None
    ) -> Dict[str, Any]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """SELECT COUNT(CASE WHEN is_refund = 0 THEN 1 END) as total_sales,
                          COALESCE(SUM(stars_amount), 0) as total_stars,
                          COUNT(DISTINCT CASE WHEN is_refund = 0 THEN buyer_telegram_id END) as unique_buyers,
                          COUNT(CASE WHEN is_refund = 1 THEN 1 END) as total_refunds,
                          MAX(recorded_at) as last_sale_at
                   FROM creator_sales_ledger s
                   JOIN creator_offers o ON o.id = s.offer_id
                   JOIN creator_media m ON m.id = o.media_id
                   WHERE s.seller_name = ? AND o.delivery_mode = 'secretary_dm'
                     AND (? IS NULL OR m.tenant_id = ?)
                     AND (? IS NULL OR m.account_id = ?)""",
                (seller_name, tenant_id, tenant_id, account_id, account_id)
            )
            row = await cursor.fetchone()
            return dict(row) if row else {"total_sales": 0, "total_stars": 0, "unique_buyers": 0, "total_refunds": 0, "last_sale_at": None}

    async def get_paid_media_publication(self, request_id: str) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (await db.execute(
                "SELECT * FROM paid_media_publications WHERE request_id = ?", (request_id,)
            )).fetchone()
            return dict(row) if row else None

    async def get_secretary_dm_thread(self, account_id: int, connection_id: str, chat_id: int) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (await db.execute(
                """SELECT * FROM account_dm_threads
                   WHERE account_id = ? AND connection_id = ? AND chat_id = ?""",
                (account_id, connection_id, chat_id)
            )).fetchone()
            return dict(row) if row else None

    async def update_thread_adult_state(
        self, account_id: int, connection_id: str, chat_id: int,
        *, verified: Optional[bool] = None, opted_in: Optional[bool] = None
    ) -> bool:
        changes = []
        params: List[Any] = []
        if verified is not None:
            changes.append("adult_verified = ?")
            params.append(int(verified))
        if opted_in is not None:
            changes.append("adult_opt_in = ?")
            params.append(int(opted_in))
        if not changes:
            return False
        params.extend((account_id, connection_id, chat_id))
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                f"UPDATE account_dm_threads SET {', '.join(changes)}, updated_at = CURRENT_TIMESTAMP "
                "WHERE account_id = ? AND connection_id = ? AND chat_id = ?", params
            )
            await db.commit()
            return cursor.rowcount > 0

    async def mark_seller_bot_synced(
        self, account_id: int, bot_telegram_id: int, next_offset: int, history_complete: bool
    ) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """INSERT INTO seller_bot_sync (account_id, bot_telegram_id, next_offset, history_complete)
                   VALUES (?, ?, ?, ?) ON CONFLICT(account_id) DO UPDATE SET
                   bot_telegram_id = excluded.bot_telegram_id, next_offset = excluded.next_offset,
                   history_complete = excluded.history_complete, last_synced_at = CURRENT_TIMESTAMP""",
                (account_id, bot_telegram_id, next_offset, int(history_complete))
            )
            await db.commit()

    async def get_seller_bot_sync(self, account_id: int) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (await db.execute(
                "SELECT * FROM seller_bot_sync WHERE account_id = ?", (account_id,)
            )).fetchone()
            return dict(row) if row else None

    async def record_conversation_log(
        self,
        bot_key: str,
        chat_type: str,
        user_id: Union[int, str],
        user_name: str,
        message_text: str,
        reply_text: str = "",
        chat_id: Optional[int] = None,
        chat_title: Optional[str] = None,
        username: Optional[str] = None,
        ai_engine: Optional[str] = None,
        status: str = "replied",
        tenant_id: int = 1
    ) -> int:
        """Record an incoming message and AI reply in conversation_logs."""
        try:
            parsed_user_id = int(user_id)
        except (ValueError, TypeError):
            parsed_user_id = 0
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                """INSERT INTO conversation_logs
                   (tenant_id, bot_key, chat_type, chat_id, chat_title, user_id, user_name, username, message_text, reply_text, ai_engine, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (tenant_id, bot_key.lower(), chat_type, chat_id, chat_title, parsed_user_id, user_name, username, message_text, reply_text, ai_engine, status)
            )
            await db.commit()
            return cursor.lastrowid or 0

    async def get_conversation_logs(
        self,
        tenant_id: int = 1,
        bot_key: Optional[str] = None,
        chat_type: Optional[str] = None,
        limit: int = 50
    ) -> List[Dict[str, Any]]:
        """Retrieve latest conversation logs."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            query = "SELECT * FROM conversation_logs WHERE tenant_id = ?"
            params: List[Any] = [tenant_id]
            if bot_key:
                query += " AND bot_key = ?"
                params.append(bot_key.lower())
            if chat_type and chat_type != "all":
                query += " AND chat_type = ?"
                params.append(chat_type.lower())
            query += " ORDER BY id DESC LIMIT ?"
            params.append(limit)
            cursor = await db.execute(query, params)
            return [dict(r) for r in await cursor.fetchall()]

    async def create_payment_support_ticket(self, telegram_user_id: int, message: str) -> int:
        """Accept a payment question from a user who contacted the billing bot."""
        detail = message.strip()
        if not detail or len(detail) > 1500:
            raise ValueError("Destek açıklaması 1–1500 karakter olmalı")
        async with aiosqlite.connect(self.db_path) as connection:
            await connection.execute("BEGIN IMMEDIATE")
            count = await connection.execute(
                """SELECT COUNT(*) FROM payment_support_tickets
                   WHERE telegram_user_id=? AND created_at>=datetime('now','-1 hour')""",
                (int(telegram_user_id),),
            )
            count_row = await count.fetchone()
            if count_row and count_row[0] >= 5:
                raise ValueError("Bir saatlik destek talebi sınırına ulaştınız")
            cursor = await connection.execute(
                "INSERT INTO payment_support_tickets (telegram_user_id, message) VALUES (?, ?)",
                (int(telegram_user_id), detail),
            )
            await connection.commit()
            if cursor.lastrowid is None:
                raise RuntimeError("Failed to insert payment support ticket: lastrowid is None")
            return int(cursor.lastrowid)

    async def list_payment_support_tickets(self, limit: int = 100) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            cursor = await connection.execute(
                "SELECT * FROM payment_support_tickets ORDER BY id DESC LIMIT ?",
                (max(1, min(int(limit), 100)),),
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def reserve_payment_support_reply(
        self, ticket_id: int, response: str, request_id: str, admin_telegram_id: int,
    ) -> Dict[str, Any]:
        """Claim one reply before network I/O; ambiguous sends are never retried."""
        reply = response.strip()
        if not reply or len(reply) > 1500 or not request_id.strip():
            raise ValueError("Yanıt veya işlem kimliği geçersiz")
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            await connection.execute("BEGIN IMMEDIATE")
            cursor = await connection.execute(
                "SELECT id, telegram_user_id, status FROM payment_support_tickets WHERE id=?",
                (int(ticket_id),),
            )
            ticket = await cursor.fetchone()
            if not ticket or ticket["status"] != "open":
                raise ValueError("Destek kaydı bulunamadı veya daha önce yanıtlandı")
            await connection.execute(
                """UPDATE payment_support_tickets
                   SET status='sending', response=?, response_request_id=?, responded_by=?
                   WHERE id=? AND status='open'""",
                (reply, request_id.strip(), int(admin_telegram_id), int(ticket_id)),
            )
            await connection.commit()
            return {"id": int(ticket_id), "telegram_user_id": int(ticket["telegram_user_id"]), "response": reply}

    async def mark_payment_support_replied(self, ticket_id: int, request_id: str) -> None:
        async with aiosqlite.connect(self.db_path) as connection:
            await connection.execute(
                """UPDATE payment_support_tickets
                   SET status='replied', responded_at=CURRENT_TIMESTAMP
                   WHERE id=? AND response_request_id=? AND status='sending'""",
                (int(ticket_id), request_id),
            )
            await connection.commit()


    # ==================== Tenant-isolated creator storefront ====================

    async def get_store_for_account(self, tenant_id: int, account_id: int) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            row = await (await connection.execute(
                "SELECT * FROM creator_stores WHERE tenant_id=? AND account_id=?",
                (int(tenant_id), int(account_id)),
            )).fetchone()
            return dict(row) if row else None

    async def get_store_by_slug(self, slug: str, *, active_only: bool = True) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            query = "SELECT * FROM creator_stores WHERE slug=?"
            if active_only:
                query += " AND is_active=1"
            row = await (await connection.execute(query, (slug,))).fetchone()
            return dict(row) if row else None

    async def save_creator_store(
        self, tenant_id: int, account_id: int, slug: str,
        display_name: str, description: str, is_active: bool,
        support_contact: str = "", refund_policy: str = "", terms_policy: str = "",
    ) -> Dict[str, Any]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            await connection.execute("BEGIN IMMEDIATE")
            account = await (await connection.execute(
                "SELECT id FROM tenant_accounts WHERE id=? AND tenant_id=?",
                (int(account_id), int(tenant_id)),
            )).fetchone()
            if not account:
                raise ValueError("Satıcı hesabı bulunamadı")
            existing = await (await connection.execute(
                "SELECT id, slug FROM creator_stores WHERE account_id=? AND tenant_id=?",
                (int(account_id), int(tenant_id)),
            )).fetchone()
            stable_slug = str(existing["slug"]) if existing else slug
            await connection.execute(
                """INSERT INTO creator_stores
                   (tenant_id,account_id,slug,display_name,description,support_contact,refund_policy,terms_policy,is_active)
                   VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(account_id) DO UPDATE SET
                   display_name=excluded.display_name, description=excluded.description,
                   support_contact=excluded.support_contact, refund_policy=excluded.refund_policy,
                   terms_policy=excluded.terms_policy, is_active=excluded.is_active, updated_at=CURRENT_TIMESTAMP""",
                (int(tenant_id), int(account_id), stable_slug, display_name.strip(), description.strip(),
                 support_contact.strip(), refund_policy.strip(), terms_policy.strip(), int(is_active)),
            )
            row = await (await connection.execute(
                "SELECT * FROM creator_stores WHERE tenant_id=? AND account_id=?",
                (int(tenant_id), int(account_id)),
            )).fetchone()
            await connection.commit()
            return dict(row)

    async def save_creator_store_product(
        self, *, tenant_id: int, account_id: int, product_id: Optional[int], title: str,
        description: str, product_type: str, stars_price: int, delivery_text: str,
        file_paths: List[str], vip_channel_id: Optional[int], vip_duration_days: Optional[int],
        is_active: bool, stock_quantity: Optional[int] = None,
    ) -> int:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            await connection.execute("BEGIN IMMEDIATE")
            store = await (await connection.execute(
                "SELECT id FROM creator_stores WHERE tenant_id=? AND account_id=?",
                (int(tenant_id), int(account_id)),
            )).fetchone()
            if not store:
                raise ValueError("Önce bu hesap için mağaza oluşturun")
            values = (
                int(store["id"]), int(tenant_id), int(account_id), title.strip(), description.strip(),
                product_type, int(stars_price), delivery_text, json.dumps(file_paths, ensure_ascii=False),
                vip_channel_id, vip_duration_days, stock_quantity, int(is_active),
            )
            if product_id is None:
                cursor = await connection.execute(
                    """INSERT INTO creator_store_products
                       (store_id,tenant_id,account_id,title,description,product_type,stars_price,
                        delivery_text,delivery_file_paths,vip_channel_id,vip_duration_days,stock_quantity,is_active)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""", values,
                )
                created_id = cursor.lastrowid
                if created_id is None:
                    raise RuntimeError("Ürün kaydedilemedi")
                product_id = int(created_id)
            else:
                cursor = await connection.execute(
                    """UPDATE creator_store_products SET store_id=?,tenant_id=?,account_id=?,title=?,
                       description=?,product_type=?,stars_price=?,delivery_text=?,delivery_file_paths=?,
                       vip_channel_id=?,vip_duration_days=?,stock_quantity=?,is_active=?,updated_at=CURRENT_TIMESTAMP
                       WHERE id=? AND tenant_id=? AND account_id=?""",
                    (*values, int(product_id), int(tenant_id), int(account_id)),
                )
                if not cursor.rowcount:
                    raise ValueError("Ürün bu satıcı hesabında bulunamadı")
            await connection.commit()
            return int(product_id)

    async def get_creator_store_products(
        self, tenant_id: int, account_id: int, *, active_only: bool = False,
    ) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            query = "SELECT * FROM creator_store_products WHERE tenant_id=? AND account_id=?"
            if active_only:
                query += " AND is_active=1 AND (stock_quantity IS NULL OR stock_quantity>0)"
            query += " ORDER BY id DESC"
            rows = await (await connection.execute(query, (int(tenant_id), int(account_id)))).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                item["delivery_file_paths"] = json.loads(item.get("delivery_file_paths") or "[]")
                result.append(item)
            return result

    async def get_shop_product(
        self, slug: str, product_id: int, *, active_only: bool = True,
    ) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            query = """SELECT p.*,s.slug,s.display_name FROM creator_store_products p
                       JOIN creator_stores s ON s.id=p.store_id AND s.tenant_id=p.tenant_id
                       WHERE s.slug=? AND p.id=?"""
            if active_only:
                query += " AND s.is_active=1 AND p.is_active=1 AND (p.stock_quantity IS NULL OR p.stock_quantity>0)"
            row = await (await connection.execute(query, (slug, int(product_id)))).fetchone()
            if not row:
                return None
            item = dict(row)
            item["delivery_file_paths"] = json.loads(item.get("delivery_file_paths") or "[]")
            return item

    async def create_shop_order(
        self, *, order_id: str, slug: str, product_id: int, access_token_hash: str,
        invoice_payload: str, buyer_telegram_id: Optional[int] = None,
        max_age_minutes: int = 30,
    ) -> Dict[str, Any]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            await connection.execute("BEGIN IMMEDIATE")
            product = await (await connection.execute(
                """SELECT p.*,s.id AS store_id,s.tenant_id AS store_tenant_id,s.account_id AS store_account_id
                   FROM creator_store_products p JOIN creator_stores s ON s.id=p.store_id
                   WHERE s.slug=? AND s.is_active=1 AND p.id=? AND p.is_active=1""",
                (slug, int(product_id)),
            )).fetchone()
            if not product:
                raise ValueError("Mağaza ürünü bulunamadı veya satışta değil")
            stock_limited = product["stock_quantity"] is not None
            if stock_limited:
                cursor = await connection.execute(
                    """UPDATE creator_store_products SET stock_quantity=stock_quantity-1
                       WHERE id=? AND stock_quantity>0 AND is_active=1""",
                    (int(product_id),),
                )
                if not cursor.rowcount:
                    raise ValueError("Ürün stoğu tükendi")
            await connection.execute(
                """INSERT INTO creator_shop_orders
                   (id,store_id,product_id,tenant_id,account_id,buyer_telegram_id,stars_amount,invoice_payload,access_token_hash,
                    product_type,product_title,product_description,delivery_text,delivery_file_paths,vip_channel_id,vip_duration_days,
                    stock_limited,stock_reserved)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (order_id, int(product["store_id"]), int(product_id), int(product["store_tenant_id"]),
                 int(product["store_account_id"]), int(buyer_telegram_id) if buyer_telegram_id is not None else None,
                 int(product["stars_price"]), invoice_payload, access_token_hash,
                 product["product_type"], product["title"], product["description"], product["delivery_text"],
                 product["delivery_file_paths"], product["vip_channel_id"], product["vip_duration_days"],
                 int(stock_limited), int(stock_limited)),
            )
            row = await (await connection.execute(
                "SELECT * FROM creator_shop_orders WHERE id=?", (order_id,),
            )).fetchone()
            await connection.commit()
            return dict(row)

    async def mark_shop_invoice_failed(self, order_id: str) -> None:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            await connection.execute("BEGIN IMMEDIATE")
            order = await (await connection.execute(
                "SELECT product_id,stock_reserved FROM creator_shop_orders WHERE id=? AND status='pending'",
                (order_id,),
            )).fetchone()
            if order:
                await connection.execute(
                    """UPDATE creator_shop_orders SET invoice_failed_at=CURRENT_TIMESTAMP,status='expired',
                       stock_reserved=0 WHERE id=? AND status='pending'""", (order_id,),
                )
                if order["stock_reserved"]:
                    await connection.execute(
                        """UPDATE creator_store_products SET stock_quantity=stock_quantity+1
                           WHERE id=? AND stock_quantity IS NOT NULL""", (int(order["product_id"]),),
                    )
            await connection.commit()

    async def get_shop_order(self, order_id: str) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            row = await (await connection.execute(
                """SELECT o.*,s.slug,s.display_name AS store_name
                   FROM creator_shop_orders o JOIN creator_stores s ON s.id=o.store_id WHERE o.id=?""", (order_id,),
            )).fetchone()
            if not row:
                return None
            item = dict(row)
            item["delivery_file_paths"] = json.loads(item.get("delivery_file_paths") or "[]")
            return item

    async def validate_shop_pre_checkout(
        self, *, invoice_payload: str, payer_id: int, currency: str, amount: int,
        max_age_minutes: int = 30,
    ) -> bool:
        async with aiosqlite.connect(self.db_path) as connection:
            await connection.execute("BEGIN IMMEDIATE")
            row = await (await connection.execute(
                """SELECT o.id,o.buyer_telegram_id,o.currency,o.stars_amount,o.status,
                          o.product_type,o.account_id,o.product_id,o.vip_channel_id
                   FROM creator_shop_orders o
                   WHERE o.invoice_payload=? AND o.created_at >= datetime('now', ?)""",
                (invoice_payload, f"-{int(max_age_minutes)} minutes"),
            )).fetchone()
            valid = bool(row and row[4] == "pending" and row[2] == currency
                         and int(row[3]) == int(amount)
                         and (row[1] is None or int(row[1]) == int(payer_id)))
            if valid and row[5] == "vip":
                other_open = await (await connection.execute(
                    """SELECT 1 FROM creator_shop_orders WHERE account_id=? AND vip_channel_id=?
                       AND product_type='vip' AND buyer_telegram_id=? AND status='pending' AND id!=?
                       AND created_at >= datetime('now', ?) LIMIT 1""",
                    (int(row[6]), int(row[8]), int(payer_id), row[0], f"-{int(max_age_minutes)} minutes"),
                )).fetchone()
                valid = other_open is None
            if valid:
                await connection.execute(
                    "UPDATE creator_shop_orders SET buyer_telegram_id=? WHERE id=? AND buyer_telegram_id IS NULL",
                    (int(payer_id), row[0]),
                )
            await connection.commit()
            return valid

    async def apply_shop_successful_payment(
        self, *, order_id: str, invoice_payload: str, payer_id: int, currency: str,
        amount: int, telegram_charge_id: str, provider_charge_id: str = "",
        max_age_minutes: int = 30,
    ) -> Dict[str, Any]:
        if not telegram_charge_id:
            raise ValueError("Telegram ödeme işlem kimliği eksik")
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            await connection.execute("BEGIN IMMEDIATE")
            order = await (await connection.execute(
                """SELECT o.* FROM creator_shop_orders o
                   WHERE o.id=? AND o.invoice_payload=?""", (order_id, invoice_payload),
            )).fetchone()
            if not order:
                raise ValueError("Ödeme siparişi eşleşmedi")
            if order["status"] in ("paid", "delivering", "delivered", "delivery_failed"):
                if order["telegram_payment_charge_id"] != telegram_charge_id or int(order["buyer_telegram_id"] or 0) != int(payer_id):
                    raise ValueError("Sipariş farklı bir ödemeyle zaten işlendi")
                await connection.commit()
                return {**dict(order), "duplicate": True}
            if order["status"] not in ("pending", "expired") or order["currency"] != currency or int(order["stars_amount"]) != int(amount):
                raise ValueError("Ödeme tutarı, para birimi veya sipariş durumu eşleşmiyor")
            if order["buyer_telegram_id"] is not None and int(order["buyer_telegram_id"]) != int(payer_id):
                raise ValueError("Ödeyen Telegram hesabı siparişle eşleşmiyor")
            used = await (await connection.execute(
                "SELECT id FROM creator_shop_orders WHERE telegram_payment_charge_id=?", (telegram_charge_id,),
            )).fetchone()
            if used:
                raise ValueError("Telegram ödeme kimliği daha önce kullanıldı")
            vip_expiry = None
            if order["product_type"] == "vip":
                duration = int(order["vip_duration_days"] or 0)
                if duration != 30 or not order["vip_channel_id"]:
                    raise ValueError("VIP üyelik tam 30 günlük olarak yapılandırılmalı")
                now = datetime.utcnow()
                prior = await (await connection.execute(
                    """SELECT MAX(membership_expires_at) FROM creator_shop_entitlements
                       WHERE account_id=? AND buyer_telegram_id=? AND channel_id=? AND revoke_status='active'""",
                    (int(order["account_id"]), int(payer_id), int(order["vip_channel_id"])),
                )).fetchone()
                base = now
                if prior and prior[0]:
                    try:
                        prior_dt = datetime.fromisoformat(str(prior[0]).replace("Z", "+00:00")).replace(tzinfo=None)
                        base = max(base, prior_dt)
                    except ValueError:
                        pass
                vip_expiry = (base + timedelta(days=duration)).isoformat(timespec="seconds")
            await connection.execute(
                """UPDATE creator_shop_orders SET buyer_telegram_id=?,status='paid',delivery_status='pending',
                   telegram_payment_charge_id=?,provider_payment_charge_id=?,paid_at=CURRENT_TIMESTAMP,stock_reserved=0
                   WHERE id=? AND status IN ('pending','expired')""",
                (int(payer_id), telegram_charge_id, provider_charge_id or None, order_id),
            )
            if vip_expiry:
                await connection.execute(
                    """UPDATE creator_shop_entitlements SET membership_expires_at=?,
                       renewal_reminder_status='pending',renewal_reminder_attempted_at=NULL,
                       renewal_reminder_sent_at=NULL,renewal_reminder_order_id=NULL,
                       renewal_invoice_link=NULL,renewal_reminder_error=NULL
                       WHERE account_id=? AND buyer_telegram_id=? AND channel_id=? AND revoke_status='active'""",
                    (vip_expiry, int(order["account_id"]), int(payer_id), int(order["vip_channel_id"])),
                )
                await connection.execute(
                    """INSERT INTO creator_shop_entitlements
                       (tenant_id,account_id,product_id,buyer_telegram_id,order_id,channel_id,membership_expires_at)
                       VALUES(?,?,?,?,?,?,?)""",
                    (int(order["tenant_id"]), int(order["account_id"]), int(order["product_id"]), int(payer_id),
                     order_id, int(order["vip_channel_id"]), vip_expiry),
                )
            await connection.commit()
            result = dict(order)
            result.update({"buyer_telegram_id": int(payer_id), "status": "paid", "duplicate": False,
                           "telegram_payment_charge_id": telegram_charge_id, "membership_expires_at": vip_expiry})
            return result

    async def claim_shop_delivery(self, order_id: str) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            await connection.execute("BEGIN IMMEDIATE")
            cursor = await connection.execute(
                """UPDATE creator_shop_orders SET status='delivering',delivery_status='sending'
                   WHERE id=? AND status IN ('paid','delivery_failed') AND delivery_status IN ('pending','failed')""",
                (order_id,),
            )
            if not cursor.rowcount:
                await connection.commit()
                return None
            row = await (await connection.execute(
                """SELECT o.*,s.display_name AS store_name
                   FROM creator_shop_orders o JOIN creator_stores s ON s.id=o.store_id WHERE o.id=?""", (order_id,),
            )).fetchone()
            await connection.commit()
            item = dict(row)
            item["delivery_file_paths"] = json.loads(item.get("delivery_file_paths") or "[]")
            return item

    async def finish_shop_delivery(self, order_id: str, *, success: bool, error: str = "") -> None:
        async with aiosqlite.connect(self.db_path) as connection:
            await connection.execute(
                """UPDATE creator_shop_orders SET status=?,delivery_status=?,delivery_error=?
                   WHERE id=? AND status='delivering'""",
                ("delivered" if success else "delivery_failed", "delivered" if success else "failed",
                 None if success else error[:500], order_id),
            )
            await connection.commit()

    async def get_shop_entitlement(self, order_id: str) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            row = await (await connection.execute(
                "SELECT * FROM creator_shop_entitlements WHERE order_id=?", (order_id,),
            )).fetchone()
            return dict(row) if row else None

    async def save_shop_invite(self, order_id: str, invite_link: str, expiry: str) -> None:
        async with aiosqlite.connect(self.db_path) as connection:
            await connection.execute(
                """UPDATE creator_shop_entitlements SET invite_link=?,membership_expires_at=?
                   WHERE order_id=? AND revoke_status='active'""", (invite_link, expiry, order_id),
            )
            await connection.commit()

    async def list_shop_orders(self, tenant_id: int, account_id: int, limit: int = 100) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            rows = await (await connection.execute(
                """SELECT o.id,o.product_id,o.buyer_telegram_id,o.stars_amount,o.currency,o.status,
                          o.delivery_status,o.created_at,o.paid_at,o.refunded_at,o.refund_reason,
                          o.telegram_payment_charge_id,p.title AS product_title,p.product_type
                   FROM creator_shop_orders o JOIN creator_store_products p ON p.id=o.product_id
                   WHERE o.tenant_id=? AND o.account_id=? ORDER BY o.created_at DESC LIMIT ?""",
                (int(tenant_id), int(account_id), max(1, min(int(limit), 200))),
            )).fetchall()
            return [dict(row) for row in rows]

    async def list_buyer_shop_orders(self, buyer_telegram_id: int, limit: int = 50) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            rows = await (await connection.execute(
                """SELECT o.id AS order_id,o.product_title AS product,o.product_type,o.stars_amount,
                          o.currency,o.status,o.delivery_status,o.created_at,o.paid_at,o.refunded_at,
                          e.membership_expires_at,
                          CASE WHEN o.status='delivered' THEN e.invite_link ELSE NULL END AS invite_link
                   FROM creator_shop_orders o
                   LEFT JOIN creator_shop_entitlements e ON e.order_id=o.id
                   WHERE o.buyer_telegram_id=? ORDER BY o.created_at DESC LIMIT ?""",
                (int(buyer_telegram_id), max(1, min(int(limit), 100))),
            )).fetchall()
            return [dict(row) for row in rows]

    async def claim_shop_refund(self, order_id: str, tenant_id: int, account_id: int, reason: str) -> Dict[str, Any]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            await connection.execute("BEGIN IMMEDIATE")
            order = await (await connection.execute(
                """SELECT * FROM creator_shop_orders WHERE id=? AND tenant_id=? AND account_id=?""",
                (order_id, int(tenant_id), int(account_id)),
            )).fetchone()
            if not order:
                raise ValueError("Sipariş bulunamadı")
            if order["status"] == "refunded":
                await connection.commit()
                return {**dict(order), "already_refunded": True}
            if order["status"] not in ("delivered", "delivery_failed", "paid", "refund_failed") or not order["telegram_payment_charge_id"]:
                raise ValueError("Yalnızca tahsil edilmiş sipariş iade edilebilir")
            await connection.execute(
                "UPDATE creator_shop_orders SET status='refund_processing',refund_reason=? WHERE id=?",
                (reason[:500], order_id),
            )
            await connection.commit()
            return dict(order)

    async def fail_shop_refund(self, order_id: str) -> None:
        async with aiosqlite.connect(self.db_path) as connection:
            await connection.execute(
                "UPDATE creator_shop_orders SET status='refund_failed' WHERE id=? AND status='refund_processing'",
                (order_id,),
            )
            await connection.commit()

    async def complete_shop_refund(self, order_id: str) -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            await connection.execute("BEGIN IMMEDIATE")
            row = await (await connection.execute(
                """SELECT o.* FROM creator_shop_orders o WHERE o.id=?""", (order_id,),
            )).fetchone()
            if not row or row["status"] != "refund_processing":
                await connection.commit()
                return None
            await connection.execute(
                "UPDATE creator_shop_orders SET status='refunded',refunded_at=CURRENT_TIMESTAMP WHERE id=?",
                (order_id,),
            )
            if row["stock_limited"]:
                await connection.execute(
                    "UPDATE creator_store_products SET stock_quantity=stock_quantity+1 WHERE id=? AND stock_quantity IS NOT NULL",
                    (int(row["product_id"]),),
                )
            if row["product_type"] == "vip":
                await connection.execute(
                    """UPDATE creator_shop_entitlements SET revoke_status='ban_pending'
                       WHERE account_id=? AND buyer_telegram_id=? AND channel_id=? AND revoke_status!='revoked'""",
                    (int(row["account_id"]), int(row["buyer_telegram_id"]), int(row["vip_channel_id"])),
                )
            await connection.commit()
            return dict(row)

    async def list_expired_shop_entitlements(
        self, limit: int = 100, account_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            query = """SELECT * FROM creator_shop_entitlements
                       WHERE revoke_status IN ('active','ban_pending','unban_pending')
                         AND (datetime(membership_expires_at)<=CURRENT_TIMESTAMP OR revoke_status!='active')"""
            params: List[Any] = []
            if account_id is not None:
                query += " AND account_id=?"
                params.append(int(account_id))
            query += " ORDER BY membership_expires_at LIMIT ?"
            params.append(max(1, min(int(limit), 500)))
            rows = await (await connection.execute(query, params)).fetchall()
            return [dict(row) for row in rows]

    async def list_due_shop_renewal_reminders(
        self, days_before_expiry: int = 3, limit: int = 100, account_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            query = """SELECT e.*,s.slug,p.is_active AS product_active
                   FROM creator_shop_entitlements e
                   JOIN creator_stores s ON s.account_id=e.account_id AND s.tenant_id=e.tenant_id
                   JOIN creator_store_products p ON p.id=e.product_id
                   WHERE e.revoke_status='active'
                     {account_filter}
                     AND ((e.renewal_reminder_status='pending')
                       OR (e.renewal_reminder_status='failed'
                           AND datetime(e.renewal_reminder_attempted_at)<=datetime('now','-6 hours'))
                       OR (e.renewal_reminder_status='sending'
                           AND datetime(e.renewal_reminder_attempted_at)<=datetime('now','-10 minutes')))
                     AND s.is_active=1 AND p.is_active=1
                     AND datetime(e.membership_expires_at)>CURRENT_TIMESTAMP
                     AND datetime(e.membership_expires_at)<=datetime('now', ?)
                     AND NOT EXISTS (
                       SELECT 1 FROM creator_shop_entitlements newer
                       WHERE newer.account_id=e.account_id AND newer.buyer_telegram_id=e.buyer_telegram_id
                         AND newer.channel_id=e.channel_id AND newer.revoke_status='active'
                         AND (datetime(newer.membership_expires_at)>datetime(e.membership_expires_at)
                              OR (datetime(newer.membership_expires_at)=datetime(e.membership_expires_at)
                                  AND newer.id>e.id))
                     )
                   ORDER BY e.membership_expires_at LIMIT ?"""
            account_filter = "AND e.account_id=? " if account_id is not None else ""
            query = query.format(account_filter=account_filter)
            params: List[Any] = []
            if account_id is not None:
                params.append(int(account_id))
            params.extend((f"+{max(1, min(int(days_before_expiry), 30))} days", max(1, min(int(limit), 500))))
            rows = await (await connection.execute(query, params)).fetchall()
            return [dict(row) for row in rows]

    async def claim_shop_renewal_reminder(self, entitlement_id: int, days_before_expiry: int = 3) -> bool:
        async with aiosqlite.connect(self.db_path) as connection:
            cursor = await connection.execute(
                """UPDATE creator_shop_entitlements SET renewal_reminder_status='sending',
                   renewal_reminder_attempted_at=CURRENT_TIMESTAMP
                   WHERE id=? AND revoke_status='active'
                     AND datetime(membership_expires_at)>CURRENT_TIMESTAMP
                     AND datetime(membership_expires_at)<=datetime('now', ?)
                     AND NOT EXISTS (
                       SELECT 1 FROM creator_shop_entitlements newer
                       WHERE newer.account_id=creator_shop_entitlements.account_id
                         AND newer.buyer_telegram_id=creator_shop_entitlements.buyer_telegram_id
                         AND newer.channel_id=creator_shop_entitlements.channel_id
                         AND newer.revoke_status='active'
                         AND (datetime(newer.membership_expires_at)>datetime(creator_shop_entitlements.membership_expires_at)
                              OR (datetime(newer.membership_expires_at)=datetime(creator_shop_entitlements.membership_expires_at)
                                  AND newer.id>creator_shop_entitlements.id))
                     )
                     AND ((renewal_reminder_status='pending')
                       OR (renewal_reminder_status='failed'
                           AND datetime(renewal_reminder_attempted_at)<=datetime('now','-6 hours'))
                       OR (renewal_reminder_status='sending'
                           AND datetime(renewal_reminder_attempted_at)<=datetime('now','-10 minutes')))""",
                (int(entitlement_id), f"+{max(1, min(int(days_before_expiry), 30))} days"),
            )
            await connection.commit()
            return bool(cursor.rowcount)

    async def save_shop_renewal_invoice(self, entitlement_id: int, order_id: str, invoice_link: str) -> None:
        async with aiosqlite.connect(self.db_path) as connection:
            await connection.execute(
                """UPDATE creator_shop_entitlements SET renewal_reminder_order_id=?,renewal_invoice_link=?
                   WHERE id=? AND renewal_reminder_status='sending'""",
                (order_id, invoice_link, int(entitlement_id)),
            )
            await connection.commit()

    async def finish_shop_renewal_reminder(self, entitlement_id: int, *, success: bool, error: str = "") -> None:
        async with aiosqlite.connect(self.db_path) as connection:
            await connection.execute(
                """UPDATE creator_shop_entitlements SET renewal_reminder_status=?,
                   renewal_reminder_sent_at=CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE renewal_reminder_sent_at END,
                   renewal_reminder_error=? WHERE id=? AND renewal_reminder_status='sending'""",
                ("sent" if success else "failed", int(success), None if success else error[:500], int(entitlement_id)),
            )
            await connection.commit()

    async def list_shop_access_revoke_pending(
        self, account_id: int, buyer_telegram_id: int, channel_id: int,
    ) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            rows = await (await connection.execute(
                """SELECT * FROM creator_shop_entitlements WHERE account_id=? AND buyer_telegram_id=?
                   AND channel_id=? AND revoke_status!='revoked' ORDER BY id""",
                (int(account_id), int(buyer_telegram_id), int(channel_id)),
            )).fetchall()
            return [dict(row) for row in rows]

    async def shop_access_revocation_pending(self, account_id: int, buyer_telegram_id: int, channel_id: int) -> bool:
        async with aiosqlite.connect(self.db_path) as connection:
            row = await (await connection.execute(
                """SELECT 1 FROM creator_shop_entitlements WHERE account_id=? AND buyer_telegram_id=?
                   AND channel_id=? AND revoke_status!='revoked' LIMIT 1""",
                (int(account_id), int(buyer_telegram_id), int(channel_id)),
            )).fetchone()
            return row is not None

    async def update_shop_entitlement_revoke(
        self, entitlement_id: int, status: str, error: str = "",
    ) -> None:
        if status not in {"active", "ban_pending", "unban_pending", "revoked"}:
            raise ValueError("Geçersiz üyelik durumu")
        async with aiosqlite.connect(self.db_path) as connection:
            await connection.execute(
                """UPDATE creator_shop_entitlements SET revoke_status=?,last_revoke_error=?,
                   revoked_at=CASE WHEN ?='revoked' THEN CURRENT_TIMESTAMP ELSE revoked_at END
                   WHERE id=?""", (status, error[:500] or None, status, int(entitlement_id)),
            )
            await connection.commit()

    async def expire_stale_shop_orders(self, max_age_minutes: int = 30, account_id: Optional[int] = None) -> int:
        async with aiosqlite.connect(self.db_path) as connection:
            connection.row_factory = aiosqlite.Row
            await connection.execute("BEGIN IMMEDIATE")
            query = """SELECT id,product_id,stock_reserved FROM creator_shop_orders
                       WHERE status='pending' AND created_at < datetime('now', ?)"""
            params: List[Any] = [f"-{int(max_age_minutes)} minutes"]
            if account_id is not None:
                query += " AND account_id=?"
                params.append(int(account_id))
            expired = await (await connection.execute(query, params)).fetchall()
            for order in expired:
                await connection.execute(
                    "UPDATE creator_shop_orders SET status='expired',stock_reserved=0 WHERE id=? AND status='pending'",
                    (order["id"],),
                )
                if order["stock_reserved"]:
                    await connection.execute(
                        """UPDATE creator_store_products SET stock_quantity=stock_quantity+1
                           WHERE id=? AND stock_quantity IS NOT NULL""", (int(order["product_id"]),),
                    )
            await connection.commit()
            return len(expired)

    async def retryable_shop_deliveries(self, limit: int = 100, account_id: Optional[int] = None) -> List[str]:
        async with aiosqlite.connect(self.db_path) as connection:
            query = "SELECT id FROM creator_shop_orders WHERE status='delivery_failed'"
            params: List[Any] = []
            if account_id is not None:
                query += " AND account_id=?"
                params.append(int(account_id))
            query += " ORDER BY paid_at LIMIT ?"
            params.append(max(1, min(int(limit), 500)))
            rows = await (await connection.execute(
                query, params,
            )).fetchall()
            return [str(row[0]) for row in rows]
