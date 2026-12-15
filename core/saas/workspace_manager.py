"""
Multi-Tenant SaaS Workspace & Subscription Service for GavatCore
Enforces workspace isolation, self-service Telegram bot & channel onboarding,
plan quotas, entitlement enforcement, and Stars billing integration.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import httpx

from core.saas.models import (
    AuditLog,
    Campaign,
    CampaignDelivery,
    Entitlement,
    Plan,
    Subscription,
    TelegramBotConnection,
    TelegramChannelConnection,
    UsageEvent,
    User,
    Workspace,
    WorkspaceMember,
)

logger = logging.getLogger("gavatcore.saas")

DEFAULT_PLANS: List[Plan] = [
    Plan(
        id="plan_free",
        name="Free Tier",
        slug="free",
        price_xtr=0,
        billing_interval_days=3650,
        max_bots=1,
        max_channels=1,
        max_campaigns=1,
        max_monthly_messages=100,
        can_use_ai=False,
        features={"support": "community", "analytics": "basic"},
    ),
    Plan(
        id="plan_starter",
        name="Starter",
        slug="starter",
        price_xtr=299,
        billing_interval_days=30,
        max_bots=2,
        max_channels=3,
        max_campaigns=5,
        max_monthly_messages=2500,
        can_use_ai=False,
        features={"support": "standard", "analytics": "advanced"},
    ),
    Plan(
        id="plan_pro",
        name="Pro Creator",
        slug="pro",
        price_xtr=499,
        billing_interval_days=30,
        max_bots=5,
        max_channels=10,
        max_campaigns=20,
        max_monthly_messages=10000,
        can_use_ai=True,
        features={"support": "priority", "analytics": "full", "ai_replies": True},
    ),
    Plan(
        id="plan_vip",
        name="Baron VIP Agency",
        slug="vip",
        price_xtr=799,
        billing_interval_days=30,
        max_bots=15,
        max_channels=50,
        max_campaigns=100,
        max_monthly_messages=50000,
        can_use_ai=True,
        features={"support": "dedicated_manager", "analytics": "full", "custom_persona": True},
    ),
]


class QuotaExceededError(Exception):
    """Raised when a workspace exceeds its plan limits."""
    pass


class PermissionPreflightError(Exception):
    """Raised when Telegram bot or channel lacks required permissions."""
    pass


class WorkspaceManager:
    """Manages workspaces, bot/channel connections, quotas, and subscriptions."""

    def __init__(self, db_or_path: Union[str, Path, sqlite3.Connection] = ":memory:") -> None:
        if isinstance(db_or_path, sqlite3.Connection):
            self.db = db_or_path
            self._owns_db = False
        else:
            self.db = sqlite3.connect(db_or_path, check_same_thread=False)
            self._owns_db = True
        self.db.row_factory = sqlite3.Row
        self._init_schema()
        self._seed_plans()

    def _init_schema(self) -> None:
        with self.db:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telegram_id INTEGER UNIQUE NOT NULL,
                    username TEXT,
                    email TEXT,
                    full_name TEXT,
                    role TEXT NOT NULL DEFAULT 'user',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS workspaces (
                    id TEXT PRIMARY KEY,
                    owner_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    slug TEXT UNIQUE NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(owner_id) REFERENCES users(id)
                );

                CREATE TABLE IF NOT EXISTS workspace_members (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    role TEXT NOT NULL DEFAULT 'member',
                    joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(workspace_id, user_id),
                    FOREIGN KEY(workspace_id) REFERENCES workspaces(id),
                    FOREIGN KEY(user_id) REFERENCES users(id)
                );

                CREATE TABLE IF NOT EXISTS telegram_bots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id TEXT NOT NULL,
                    bot_token TEXT NOT NULL,
                    bot_id INTEGER NOT NULL,
                    username TEXT,
                    first_name TEXT,
                    is_verified BOOLEAN NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'active',
                    last_checked_at TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(workspace_id, bot_id),
                    FOREIGN KEY(workspace_id) REFERENCES workspaces(id)
                );

                CREATE TABLE IF NOT EXISTS telegram_channels (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id TEXT NOT NULL,
                    bot_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL,
                    title TEXT,
                    username TEXT,
                    is_admin BOOLEAN NOT NULL DEFAULT 0,
                    can_post_messages BOOLEAN NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'connected',
                    verified_at TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(workspace_id, channel_id),
                    FOREIGN KEY(workspace_id) REFERENCES workspaces(id),
                    FOREIGN KEY(bot_id) REFERENCES telegram_bots(id)
                );

                CREATE TABLE IF NOT EXISTS plans (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    slug TEXT UNIQUE NOT NULL,
                    price_xtr INTEGER NOT NULL,
                    billing_interval_days INTEGER NOT NULL DEFAULT 30,
                    max_bots INTEGER NOT NULL DEFAULT 1,
                    max_channels INTEGER NOT NULL DEFAULT 1,
                    max_campaigns INTEGER NOT NULL DEFAULT 2,
                    max_monthly_messages INTEGER NOT NULL DEFAULT 500,
                    can_use_ai BOOLEAN NOT NULL DEFAULT 0,
                    features_json TEXT DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS subscriptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id TEXT UNIQUE NOT NULL,
                    plan_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    current_period_end TIMESTAMP,
                    cancel_at_period_end BOOLEAN NOT NULL DEFAULT 0,
                    charge_id TEXT,
                    FOREIGN KEY(workspace_id) REFERENCES workspaces(id),
                    FOREIGN KEY(plan_id) REFERENCES plans(id)
                );

                CREATE TABLE IF NOT EXISTS entitlements (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id TEXT,
                    user_id INTEGER,
                    product_id TEXT,
                    feature_key TEXT,
                    value_int INTEGER DEFAULT 1,
                    is_enabled BOOLEAN DEFAULT 1,
                    order_id TEXT,
                    status TEXT NOT NULL DEFAULT 'active',
                    granted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    expires_at TIMESTAMP,
                    revoked_at TIMESTAMP
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_entitlements_ws_feature ON entitlements(workspace_id, feature_key);



                CREATE TABLE IF NOT EXISTS campaigns (
                    id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    channel_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    messages_json TEXT NOT NULL DEFAULT '[]',
                    interval_seconds INTEGER NOT NULL DEFAULT 3600,
                    status TEXT NOT NULL DEFAULT 'draft',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(workspace_id) REFERENCES workspaces(id),
                    FOREIGN KEY(channel_id) REFERENCES telegram_channels(id)
                );

                CREATE TABLE IF NOT EXISTS campaign_deliveries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    campaign_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    channel_id INTEGER NOT NULL,
                    message TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'sent',
                    error TEXT,
                    delivered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(campaign_id) REFERENCES campaigns(id),
                    FOREIGN KEY(workspace_id) REFERENCES workspaces(id)
                );

                CREATE TABLE IF NOT EXISTS usage_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id TEXT NOT NULL,
                    metric_name TEXT NOT NULL,
                    quantity INTEGER NOT NULL DEFAULT 1,
                    metadata_json TEXT DEFAULT '{}',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(workspace_id) REFERENCES workspaces(id)
                );
                CREATE INDEX IF NOT EXISTS idx_usage_ws_metric ON usage_events(workspace_id, metric_name, created_at);

                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id TEXT NOT NULL,
                    actor_id INTEGER,
                    action TEXT NOT NULL,
                    resource_type TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    outcome TEXT NOT NULL DEFAULT 'success',
                    metadata_json TEXT DEFAULT '{}',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(workspace_id) REFERENCES workspaces(id)
                );
            """)

    def _seed_plans(self) -> None:
        with self.db:
            for p in DEFAULT_PLANS:
                self.db.execute(
                    """INSERT OR REPLACE INTO plans (
                        id, name, slug, price_xtr, billing_interval_days, max_bots, max_channels,
                        max_campaigns, max_monthly_messages, can_use_ai, features_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        p.id, p.name, p.slug, p.price_xtr, p.billing_interval_days, p.max_bots,
                        p.max_channels, p.max_campaigns, p.max_monthly_messages, 1 if p.can_use_ai else 0,
                        json.dumps(p.features),
                    ),
                )

    def close(self) -> None:
        if self._owns_db:
            self.db.close()

    # -------------------------------------------------------------------------
    # 1. User & Workspace Registration
    # -------------------------------------------------------------------------

    def register_user(
        self,
        telegram_id: int,
        username: Optional[str] = None,
        email: Optional[str] = None,
        full_name: Optional[str] = None,
    ) -> User:
        """Finds or creates a user by Telegram ID."""
        row = self.db.execute("SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
        if row:
            return User(
                id=row["id"],
                telegram_id=row["telegram_id"],
                username=row["username"],
                email=row["email"],
                full_name=row["full_name"],
                role=row["role"],
                created_at=row["created_at"],
            )

        with self.db:
            cursor = self.db.execute(
                """INSERT INTO users (telegram_id, username, email, full_name, role)
                   VALUES (?, ?, ?, ?, 'user')""",
                (telegram_id, username, email, full_name),
            )
            user_id = cursor.lastrowid

        if user_id is None:
            raise RuntimeError("Kullanıcı kaydı oluşturulamadı veya ID alınamadı.")

        return User(
            id=user_id,
            telegram_id=telegram_id,
            username=username,
            email=email,
            full_name=full_name,
            role="user",
        )

    def create_workspace(
        self,
        user_id: int,
        name: str,
        slug: Optional[str] = None,
    ) -> Workspace:
        """Creates a new workspace, adds user as owner, and attaches default free plan."""
        ws_id = f"ws_{uuid.uuid4().hex[:12]}"
        ws_slug = slug or f"{name.lower().replace(' ', '-')[:20]}-{ws_id[-4:]}"

        with self.db:
            self.db.execute(
                """INSERT INTO workspaces (id, owner_id, name, slug, status)
                   VALUES (?, ?, ?, ?, 'active')""",
                (ws_id, user_id, name, ws_slug),
            )
            self.db.execute(
                """INSERT INTO workspace_members (workspace_id, user_id, role)
                   VALUES (?, ?, 'owner')""",
                (ws_id, user_id),
            )
            # Default to free tier
            self.activate_subscription(
                workspace_id=ws_id,
                plan_slug="free",
                duration_days=3650,
            )

        self.log_audit(
            workspace_id=ws_id,
            actor_id=user_id,
            action="workspace.create",
            resource_type="workspace",
            resource_id=ws_id,
            metadata={"name": name, "slug": ws_slug},
        )
        return Workspace(id=ws_id, owner_id=user_id, name=name, slug=ws_slug)

    def get_workspace(self, workspace_id: str) -> Optional[Workspace]:
        row = self.db.execute("SELECT * FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
        if not row:
            return None
        return Workspace(
            id=row["id"],
            owner_id=row["owner_id"],
            name=row["name"],
            slug=row["slug"],
            status=row["status"],
            created_at=row["created_at"],
        )

    # -------------------------------------------------------------------------
    # 2. Self-Service Telegram Bot Connection & Verification
    # -------------------------------------------------------------------------

    async def connect_telegram_bot(
        self,
        workspace_id: str,
        bot_token: str,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> TelegramBotConnection:
        """
        Validates bot token against Telegram /getMe API, checks workspace quota,
        and saves verified connection.
        """
        self._enforce_quota(workspace_id, "max_bots")

        # Verify bot token via Telegram getMe
        async def _verify() -> Dict[str, Any]:
            if http_client:
                res = await http_client.get(f"https://api.telegram.org/bot{bot_token}/getMe")
                return res.json()
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(f"https://api.telegram.org/bot{bot_token}/getMe")
                return res.json()

        try:
            data = await _verify()
        except Exception as exc:
            raise PermissionPreflightError(f"Telegram API bağlantı hatası: {exc}") from exc

        if not data.get("ok"):
            raise PermissionPreflightError(f"Geçersiz Telegram bot token: {data.get('description', 'Bilinmeyen hata')}")

        bot_info = data["result"]
        bot_id = bot_info["id"]
        username = bot_info.get("username")
        first_name = bot_info.get("first_name")
        now = datetime.utcnow().isoformat()

        with self.db:
            cursor = self.db.execute(
                """INSERT INTO telegram_bots (
                    workspace_id, bot_token, bot_id, username, first_name, is_verified, status, last_checked_at
                ) VALUES (?, ?, ?, ?, ?, 1, 'active', ?)
                ON CONFLICT(workspace_id, bot_id) DO UPDATE SET
                    bot_token=excluded.bot_token,
                    username=excluded.username,
                    first_name=excluded.first_name,
                    is_verified=1,
                    status='active',
                    last_checked_at=excluded.last_checked_at""",
                (workspace_id, bot_token, bot_id, username, first_name, now),
            )
            bot_pk = cursor.lastrowid

        if bot_pk is None or bot_pk == 0:
            row = self.db.execute(
                "SELECT id FROM telegram_bots WHERE workspace_id = ? AND bot_id = ?",
                (workspace_id, bot_id),
            ).fetchone()
            if row is None:
                raise RuntimeError("Bot kaydı oluşturulamadı veya ID alınamadı.")
            bot_pk = int(row["id"])

        self.log_audit(
            workspace_id=workspace_id,
            actor_id=None,
            action="bot.connect",
            resource_type="telegram_bot",
            resource_id=str(bot_id),
            metadata={"username": username, "first_name": first_name},
        )
        return TelegramBotConnection(
            id=bot_pk,
            workspace_id=workspace_id,
            bot_token=bot_token,
            bot_id=bot_id,
            username=username,
            first_name=first_name,
            is_verified=True,
            status="active",
        )

    # -------------------------------------------------------------------------
    # 3. Channel Onboarding & Permission Preflight Verification
    # -------------------------------------------------------------------------

    async def connect_telegram_channel(
        self,
        workspace_id: str,
        bot_pk: int,
        channel_id: int,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> TelegramChannelConnection:
        """
        Runs preflight permission check on the channel:
        Verifies that the workspace's bot is an administrator with can_post_messages.
        """
        self._enforce_quota(workspace_id, "max_channels")

        bot_row = self.db.execute(
            "SELECT * FROM telegram_bots WHERE id = ? AND workspace_id = ?",
            (bot_pk, workspace_id),
        ).fetchone()
        if not bot_row:
            raise ValueError(f"Bot (ID {bot_pk}) bu workspace'e ait değil.")

        bot_token = bot_row["bot_token"]
        bot_id = bot_row["bot_id"]

        # Call getChat & getChatMember
        async def _check() -> Tuple[Dict[str, Any], Dict[str, Any]]:
            client = http_client or httpx.AsyncClient(timeout=10.0)
            try:
                chat_res = await client.post(
                    f"https://api.telegram.org/bot{bot_token}/getChat",
                    json={"chat_id": channel_id},
                )
                member_res = await client.post(
                    f"https://api.telegram.org/bot{bot_token}/getChatMember",
                    json={"chat_id": channel_id, "user_id": bot_id},
                )
                return chat_res.json(), member_res.json()
            finally:
                if not http_client:
                    await client.aclose()

        chat_data, member_data = await _check()

        if not chat_data.get("ok"):
            desc = chat_data.get("description", "Kanal bulunamadı.")
            raise PermissionPreflightError(f"Hedef kanal doğrulanamadı: {desc}")

        if not member_data.get("ok"):
            desc = member_data.get("description", "Bot kanala eklenmemiş.")
            raise PermissionPreflightError(f"Kanal üyelik hatası: {desc}")

        chat_result = chat_data["result"]
        member_result = member_data["result"]
        status = member_result.get("status")

        if status not in ("administrator", "creator"):
            raise PermissionPreflightError(f"Bot hedef kanalda yönetici (admin) değil. Mevcut durum: {status}")

        can_post = member_result.get("can_post_messages", True) if status == "administrator" else True
        if not can_post:
            raise PermissionPreflightError("Botun kanalda mesaj yayınlama (can_post_messages) yetkisi yok.")

        title = chat_result.get("title", f"Channel {channel_id}")
        username = chat_result.get("username")
        now = datetime.utcnow().isoformat()

        with self.db:
            cursor = self.db.execute(
                """INSERT INTO telegram_channels (
                    workspace_id, bot_id, channel_id, title, username, is_admin, can_post_messages, status, verified_at
                ) VALUES (?, ?, ?, ?, ?, 1, 1, 'connected', ?)
                ON CONFLICT(workspace_id, channel_id) DO UPDATE SET
                    bot_id=excluded.bot_id,
                    title=excluded.title,
                    username=excluded.username,
                    is_admin=1,
                    can_post_messages=1,
                    status='connected',
                    verified_at=excluded.verified_at""",
                (workspace_id, bot_pk, channel_id, title, username, now),
            )
            chan_pk = cursor.lastrowid

        if chan_pk is None or chan_pk == 0:
            row = self.db.execute(
                "SELECT id FROM telegram_channels WHERE workspace_id = ? AND channel_id = ?",
                (workspace_id, channel_id),
            ).fetchone()
            if row is None:
                raise RuntimeError("Kanal kaydı oluşturulamadı veya ID alınamadı.")
            chan_pk = int(row["id"])

        self.log_audit(
            workspace_id=workspace_id,
            actor_id=None,
            action="channel.connect",
            resource_type="telegram_channel",
            resource_id=str(channel_id),
            metadata={"title": title, "username": username, "status": "connected"},
        )
        return TelegramChannelConnection(
            id=chan_pk,
            workspace_id=workspace_id,
            bot_id=bot_pk,
            channel_id=channel_id,
            title=title,
            username=username,
            is_admin=True,
            can_post_messages=True,
            status="connected",
        )

    # -------------------------------------------------------------------------
    # 4. Plan & Entitlement Subscriptions
    # -------------------------------------------------------------------------

    def list_plans(self) -> List[Plan]:
        rows = self.db.execute("SELECT * FROM plans ORDER BY price_xtr ASC").fetchall()
        return [
            Plan(
                id=r["id"],
                name=r["name"],
                slug=r["slug"],
                price_xtr=r["price_xtr"],
                billing_interval_days=r["billing_interval_days"],
                max_bots=r["max_bots"],
                max_channels=r["max_channels"],
                max_campaigns=r["max_campaigns"],
                max_monthly_messages=r["max_monthly_messages"],
                can_use_ai=bool(r["can_use_ai"]),
                features=json.loads(r["features_json"] or "{}"),
            )
            for r in rows
        ]

    def activate_subscription(
        self,
        workspace_id: str,
        plan_slug: str,
        charge_id: Optional[str] = None,
        duration_days: int = 30,
    ) -> Subscription:
        """Upgrades/activates a plan subscription and sets workspace entitlements."""
        plan_row = self.db.execute("SELECT * FROM plans WHERE slug = ?", (plan_slug,)).fetchone()
        if not plan_row:
            raise ValueError(f"Geçersiz plan: {plan_slug}")

        plan = dict(plan_row)
        now = datetime.utcnow()
        period_end = (now + timedelta(days=duration_days)).isoformat()

        with self.db:
            # Upsert subscription
            self.db.execute(
                """INSERT INTO subscriptions (
                    workspace_id, plan_id, status, started_at, current_period_end, charge_id
                ) VALUES (?, ?, 'active', ?, ?, ?)
                ON CONFLICT(workspace_id) DO UPDATE SET
                    plan_id=excluded.plan_id,
                    status='active',
                    current_period_end=excluded.current_period_end,
                    charge_id=excluded.charge_id""",
                (workspace_id, plan["id"], now.isoformat(), period_end, charge_id),
            )

            # Sync Entitlements
            entitlements = [
                ("max_bots", plan["max_bots"]),
                ("max_channels", plan["max_channels"]),
                ("max_campaigns", plan["max_campaigns"]),
                ("max_monthly_messages", plan["max_monthly_messages"]),
                ("can_use_ai", 1 if plan["can_use_ai"] else 0),
            ]
            for key, val in entitlements:
                self.db.execute(
                    """INSERT INTO entitlements (workspace_id, feature_key, value_int, is_enabled, expires_at)
                       VALUES (?, ?, ?, 1, ?)
                       ON CONFLICT(workspace_id, feature_key) DO UPDATE SET
                       value_int=excluded.value_int,
                       is_enabled=1,
                       expires_at=excluded.expires_at""",
                    (workspace_id, key, val, period_end),
                )

        self.log_audit(
            workspace_id=workspace_id,
            actor_id=None,
            action="subscription.activate",
            resource_type="subscription",
            resource_id=plan["id"],
            metadata={"plan_slug": plan_slug, "charge_id": charge_id, "expires_at": period_end},
        )
        return Subscription(
            id=1,
            workspace_id=workspace_id,
            plan_id=plan["id"],
            status="active",
            started_at=now.isoformat(),
            current_period_end=period_end,
            charge_id=charge_id,
        )

    def cancel_or_refund_subscription(
        self,
        workspace_id: str,
        charge_id: Optional[str] = None,
    ) -> None:
        """Revokes subscription and downgrades entitlements to free tier on refund or cancellation."""
        with self.db:
            self.db.execute(
                "UPDATE subscriptions SET status = 'canceled' WHERE workspace_id = ?",
                (workspace_id,),
            )
            # Reset entitlements to free tier
            self.activate_subscription(workspace_id, plan_slug="free", duration_days=3650)

        self.log_audit(
            workspace_id=workspace_id,
            actor_id=None,
            action="subscription.cancel_or_refund",
            resource_type="subscription",
            resource_id=str(charge_id or ""),
            metadata={"reason": "refund_or_cancel"},
        )

    # -------------------------------------------------------------------------
    # 5. Quota Enforcement & Metering
    # -------------------------------------------------------------------------

    def _enforce_quota(self, workspace_id: str, quota_name: str) -> None:
        """Enforces limits on max_bots, max_channels, max_campaigns, max_monthly_messages."""
        ent = self.db.execute(
            "SELECT value_int FROM entitlements WHERE workspace_id = ? AND feature_key = ? AND is_enabled = 1",
            (workspace_id, quota_name),
        ).fetchone()

        limit = ent["value_int"] if ent else 1

        if quota_name == "max_bots":
            cnt = self.db.execute(
                "SELECT COUNT(*) as c FROM telegram_bots WHERE workspace_id = ? AND status = 'active'",
                (workspace_id,),
            ).fetchone()["c"]
            if cnt >= limit:
                raise QuotaExceededError(f"Bot kotası aşıldı! Mevcut: {cnt}, Plan limiti: {limit}. Paketi yükseltin.")

        elif quota_name == "max_channels":
            cnt = self.db.execute(
                "SELECT COUNT(*) as c FROM telegram_channels WHERE workspace_id = ? AND status = 'connected'",
                (workspace_id,),
            ).fetchone()["c"]
            if cnt >= limit:
                raise QuotaExceededError(f"Kanal kotası aşıldı! Mevcut: {cnt}, Plan limiti: {limit}. Paketi yükseltin.")

        elif quota_name == "max_campaigns":
            cnt = self.db.execute(
                "SELECT COUNT(*) as c FROM campaigns WHERE workspace_id = ? AND status != 'completed'",
                (workspace_id,),
            ).fetchone()["c"]
            if cnt >= limit:
                raise QuotaExceededError(f"Kampanya kotası aşıldı! Mevcut: {cnt}, Plan limiti: {limit}.")

        elif quota_name == "max_monthly_messages":
            # Usage in the last 30 days
            since = (datetime.utcnow() - timedelta(days=30)).isoformat()
            usage = self.db.execute(
                """SELECT COALESCE(SUM(quantity), 0) as u FROM usage_events
                   WHERE workspace_id = ? AND metric_name = 'messages_sent' AND created_at >= ?""",
                (workspace_id, since),
            ).fetchone()["u"]
            if usage >= limit:
                raise QuotaExceededError(f"Aylık mesaj kotası doldu ({usage}/{limit}). Mesaj gönderimi durduruldu.")

    def record_usage(
        self,
        workspace_id: str,
        metric_name: str,
        quantity: int = 1,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Records metered usage event."""
        with self.db:
            self.db.execute(
                """INSERT INTO usage_events (workspace_id, metric_name, quantity, metadata_json)
                   VALUES (?, ?, ?, ?)""",
                (workspace_id, metric_name, quantity, json.dumps(metadata or {})),
            )

    # -------------------------------------------------------------------------
    # 6. Campaign Manager & Publication
    # -------------------------------------------------------------------------

    def create_campaign(
        self,
        workspace_id: str,
        channel_pk: int,
        name: str,
        messages: List[str],
        interval_seconds: int = 3600,
    ) -> Campaign:
        """Creates a campaign bound to a workspace and verified channel."""
        self._enforce_quota(workspace_id, "max_campaigns")

        chan = self.db.execute(
            "SELECT * FROM telegram_channels WHERE id = ? AND workspace_id = ?",
            (channel_pk, workspace_id),
        ).fetchone()
        if not chan:
            raise ValueError(f"Kanal (ID {channel_pk}) bu workspace'e ait değil.")

        camp_id = f"cmp_{uuid.uuid4().hex[:12]}"
        with self.db:
            self.db.execute(
                """INSERT INTO campaigns (id, workspace_id, channel_id, name, messages_json, interval_seconds, status)
                   VALUES (?, ?, ?, ?, ?, ?, 'draft')""",
                (camp_id, workspace_id, channel_pk, name, json.dumps(messages), interval_seconds),
            )

        self.log_audit(
            workspace_id=workspace_id,
            actor_id=None,
            action="campaign.create",
            resource_type="campaign",
            resource_id=camp_id,
            metadata={"name": name, "messages_count": len(messages)},
        )
        return Campaign(
            id=camp_id,
            workspace_id=workspace_id,
            channel_id=channel_pk,
            name=name,
            messages=messages,
            interval_seconds=interval_seconds,
            status="draft",
        )

    async def publish_campaign_message(
        self,
        workspace_id: str,
        campaign_id: str,
        message_text: str,
        telegram_sender: Optional[Callable[[int, str], Any]] = None,
    ) -> CampaignDelivery:
        """
        Publishes a campaign message:
        1. Enforces monthly message quota.
        2. Dispatches message to channel via telegram_sender.
        3. Records campaign delivery.
        4. Increments usage metering.
        """
        self._enforce_quota(workspace_id, "max_monthly_messages")

        camp_row = self.db.execute(
            "SELECT * FROM campaigns WHERE id = ? AND workspace_id = ?",
            (campaign_id, workspace_id),
        ).fetchone()
        if not camp_row:
            raise ValueError("Kampanya bulunamadı.")

        chan_row = self.db.execute(
            "SELECT * FROM telegram_channels WHERE id = ? AND workspace_id = ?",
            (camp_row["channel_id"], workspace_id),
        ).fetchone()
        if not chan_row:
            raise ValueError("Kampanyanın bağlı olduğu kanal bulunamadı.")

        target_channel_id = chan_row["channel_id"]

        status = "sent"
        error_msg = None
        if telegram_sender:
            try:
                res = telegram_sender(target_channel_id, message_text)
                if hasattr(res, "__await__"):
                    await res
            except Exception as exc:
                status = "failed"
                error_msg = str(exc)

        with self.db:
            cursor = self.db.execute(
                """INSERT INTO campaign_deliveries (
                    campaign_id, workspace_id, channel_id, message, status, error
                ) VALUES (?, ?, ?, ?, ?, ?)""",
                (campaign_id, workspace_id, target_channel_id, message_text, status, error_msg),
            )
            deliv_id = cursor.lastrowid

        if deliv_id is None:
            raise RuntimeError("İletim kaydı oluşturulamadı veya ID alınamadı.")

        if status == "sent":
            self.record_usage(
                workspace_id=workspace_id,
                metric_name="messages_sent",
                quantity=1,
                metadata={"campaign_id": campaign_id, "channel_id": target_channel_id},
            )

        return CampaignDelivery(
            id=deliv_id,
            campaign_id=campaign_id,
            workspace_id=workspace_id,
            channel_id=target_channel_id,
            message=message_text,
            status=status,
            error=error_msg,
        )

    # -------------------------------------------------------------------------
    # 7. Workspace Analytics & Overview
    # -------------------------------------------------------------------------

    def get_workspace_analytics(self, workspace_id: str) -> Dict[str, Any]:
        """Provides complete multi-tenant dashboard overview for the workspace."""
        ws = self.get_workspace(workspace_id)
        if not ws:
            raise ValueError(f"Workspace {workspace_id} bulunamadı.")

        bots = self.db.execute(
            "SELECT COUNT(*) as c FROM telegram_bots WHERE workspace_id = ? AND status = 'active'",
            (workspace_id,),
        ).fetchone()["c"]

        channels = self.db.execute(
            "SELECT COUNT(*) as c FROM telegram_channels WHERE workspace_id = ? AND status = 'connected'",
            (workspace_id,),
        ).fetchone()["c"]

        campaigns = self.db.execute(
            "SELECT COUNT(*) as c FROM campaigns WHERE workspace_id = ?",
            (workspace_id,),
        ).fetchone()["c"]

        sub_row = self.db.execute(
            """SELECT s.*, p.name as plan_name, p.slug as plan_slug, p.max_monthly_messages, p.max_bots, p.max_channels
               FROM subscriptions s
               JOIN plans p ON p.id = s.plan_id
               WHERE s.workspace_id = ?""",
            (workspace_id,),
        ).fetchone()

        since = (datetime.utcnow() - timedelta(days=30)).isoformat()
        monthly_msgs = self.db.execute(
            """SELECT COALESCE(SUM(quantity), 0) as u FROM usage_events
               WHERE workspace_id = ? AND metric_name = 'messages_sent' AND created_at >= ?""",
            (workspace_id, since),
        ).fetchone()["u"]

        recent_audits = self.db.execute(
            "SELECT action, resource_type, outcome, created_at FROM audit_logs WHERE workspace_id = ? ORDER BY id DESC LIMIT 10",
            (workspace_id,),
        ).fetchall()

        return {
            "workspace": {
                "id": ws.id,
                "name": ws.name,
                "slug": ws.slug,
                "status": ws.status,
            },
            "subscription": {
                "plan_name": sub_row["plan_name"] if sub_row else "Free",
                "plan_slug": sub_row["plan_slug"] if sub_row else "free",
                "status": sub_row["status"] if sub_row else "active",
                "expires_at": sub_row["current_period_end"] if sub_row else None,
            },
            "resources": {
                "connected_bots": int(bots),
                "max_bots": int(sub_row["max_bots"] if sub_row else 1),
                "connected_channels": int(channels),
                "max_channels": int(sub_row["max_channels"] if sub_row else 1),
                "total_campaigns": int(campaigns),
            },
            "usage": {
                "messages_sent_30d": int(monthly_msgs),
                "monthly_limit": int(sub_row["max_monthly_messages"] if sub_row else 100),
            },
            "recent_audit_logs": [dict(a) for a in recent_audits],
        }

    # -------------------------------------------------------------------------
    # 8. Audit Logging
    # -------------------------------------------------------------------------

    def log_audit(
        self,
        workspace_id: str,
        actor_id: Optional[int],
        action: str,
        resource_type: str,
        resource_id: str,
        outcome: str = "success",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Records an immutable audit trail entry."""
        with self.db:
            self.db.execute(
                """INSERT INTO audit_logs (
                    workspace_id, actor_id, action, resource_type, resource_id, outcome, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (workspace_id, actor_id, action, resource_type, resource_id, outcome, json.dumps(metadata or {})),
            )
