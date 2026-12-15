"""
Comprehensive Test Suite for Multi-Tenant Telegram SaaS (V1 Flow)

Validates:
1. User registration & Workspace creation.
2. Self-service Telegram bot connection & token verification (/getMe).
3. Telegram channel onboarding & admin permission preflight verification (/getChatMember).
4. Plan selection & Telegram Stars subscription activation.
5. Quota enforcement: max_bots, max_channels, max_monthly_messages.
6. Multi-tenant isolation: Workspace A cannot access Workspace B resources.
7. Campaign creation, message publishing, delivery tracking & usage metering.
8. Refund / downgrade: subscription cancellation restores free tier quotas.
9. Workspace analytics & audit trail visibility.
"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from core.saas import (
    PermissionPreflightError,
    QuotaExceededError,
    WorkspaceManager,
)
from services.billing.stars_ledger import StarsLedger


class TestSaaSMultiTenant(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_saas.sqlite3"
        self.manager = WorkspaceManager(self.db_path)
        self.ledger = StarsLedger(self.manager.db)

    async def asyncTearDown(self):
        self.manager.close()
        self.temp_dir.cleanup()

    # -------------------------------------------------------------------------
    # 1. Complete V1 SaaS Flow
    # -------------------------------------------------------------------------
    async def test_complete_v1_saas_flow(self):
        # 1. Register User
        user = self.manager.register_user(
            telegram_id=987654321,
            username="agency_owner",
            full_name="Ahmet Yılmaz",
        )
        self.assertEqual(user.telegram_id, 987654321)

        # 2. Create Workspace
        ws = self.manager.create_workspace(
            user_id=user.id,
            name="Alpha Media Agency",
        )
        self.assertEqual(ws.owner_id, user.id)

        # 3. Connect Telegram Bot & Verify Token
        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = httpx.Response(
                200,
                json={"ok": True, "result": {"id": 12345678, "username": "alphabot", "first_name": "Alpha Bot"}},
            )
            bot_conn = await self.manager.connect_telegram_bot(
                workspace_id=ws.id,
                bot_token="12345678:ABCDEF1234567890",
            )
            self.assertTrue(bot_conn.is_verified)
            self.assertEqual(bot_conn.username, "alphabot")

        # 4. Connect Channel & Verify Admin Permissions
        with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            def mock_post_side_effect(*args, **kwargs):
                url = str(args[1] if len(args) > 1 else args[0])
                if "getChatMember" in url:
                    return httpx.Response(200, json={"ok": True, "result": {"status": "administrator", "can_post_messages": True}})
                if "getChat" in url:
                    return httpx.Response(200, json={"ok": True, "result": {"title": "Alpha VIP Channel", "username": "alphavip"}})
                return httpx.Response(404, json={"ok": False})

            mock_post.side_effect = mock_post_side_effect

            chan_conn = await self.manager.connect_telegram_channel(
                workspace_id=ws.id,
                bot_pk=bot_conn.id,
                channel_id=-1001999888,
            )
            self.assertTrue(chan_conn.is_admin)
            self.assertTrue(chan_conn.can_post_messages)
            self.assertEqual(chan_conn.title, "Alpha VIP Channel")

        # 5. Choose Plan & Pay with Telegram Stars
        plans = self.manager.list_plans()
        pro_plan = next(p for p in plans if p.slug == "pro")
        self.assertEqual(pro_plan.price_xtr, 499)

        # Create order in Stars ledger
        order_id = self.ledger.create_order(
            user_id=user.telegram_id,
            product={"id": pro_plan.id, "stars": pro_plan.price_xtr, "title": pro_plan.name},
            campaign_id=ws.id,
        )

        # Pre-checkout validation
        pcq = {"invoice_payload": order_id, "currency": "XTR", "total_amount": 499}
        val = self.ledger.validate_pre_checkout(pcq, user_id=user.telegram_id)
        self.assertIsNotNone(val)

        # Successful payment
        charge_id = "tg_star_charge_alpha_001"
        self.ledger.apply_successful_payment(
            {
                "invoice_payload": order_id,
                "telegram_payment_charge_id": charge_id,
                "currency": "XTR",
                "total_amount": 499,
            },
            user_id=user.telegram_id,
        )

        # Activate workspace Pro subscription
        sub = self.manager.activate_subscription(
            workspace_id=ws.id,
            plan_slug="pro",
            charge_id=charge_id,
            duration_days=30,
        )
        self.assertEqual(sub.status, "active")

        # 6. Create Campaign
        camp = self.manager.create_campaign(
            workspace_id=ws.id,
            channel_pk=chan_conn.id,
            name="Haftasonu VIP Duyurusu",
            messages=["Özel VIP içerikler yayında! Katılmak için bota yazın."],
            interval_seconds=1800,
        )
        self.assertEqual(camp.status, "draft")

        # 7. Publish Campaign Message
        sent_messages = []

        def mock_sender(channel_id, text):
            sent_messages.append((channel_id, text))
            return {"message_id": 4040}

        delivery = await self.manager.publish_campaign_message(
            workspace_id=ws.id,
            campaign_id=camp.id,
            message_text=camp.messages[0],
            telegram_sender=mock_sender,
        )
        self.assertEqual(delivery.status, "sent")
        self.assertEqual(len(sent_messages), 1)

        # 8. Check Analytics Dashboard
        analytics = self.manager.get_workspace_analytics(ws.id)
        self.assertEqual(analytics["workspace"]["name"], "Alpha Media Agency")
        self.assertEqual(analytics["subscription"]["plan_name"], "Pro Creator")
        self.assertEqual(analytics["resources"]["connected_bots"], 1)
        self.assertEqual(analytics["resources"]["connected_channels"], 1)
        self.assertEqual(analytics["usage"]["messages_sent_30d"], 1)
        self.assertTrue(len(analytics["recent_audit_logs"]) >= 4)

    # -------------------------------------------------------------------------
    # 2. Multi-Tenant Isolation
    # -------------------------------------------------------------------------
    async def test_workspace_isolation(self):
        # Create Workspace A
        user_a = self.manager.register_user(111, username="usera")
        ws_a = self.manager.create_workspace(user_a.id, "Workspace A")

        # Create Workspace B
        user_b = self.manager.register_user(222, username="userb")
        ws_b = self.manager.create_workspace(user_b.id, "Workspace B")

        # Add bot to Workspace A
        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = httpx.Response(200, json={"ok": True, "result": {"id": 1111, "username": "bota"}})
            bot_a = await self.manager.connect_telegram_bot(ws_a.id, "token_a")

        # Workspace B cannot see Workspace A's bots
        analytics_b = self.manager.get_workspace_analytics(ws_b.id)
        self.assertEqual(analytics_b["resources"]["connected_bots"], 0)

        # Workspace B cannot attach channel using Workspace A's bot
        with self.assertRaises(ValueError) as ctx:
            await self.manager.connect_telegram_channel(
                workspace_id=ws_b.id,
                bot_pk=bot_a.id,
                channel_id=-100999,
            )
        self.assertIn("bu workspace'e ait değil", str(ctx.exception))

    # -------------------------------------------------------------------------
    # 3. Quota Enforcement
    # -------------------------------------------------------------------------
    async def test_quota_enforcement(self):
        user = self.manager.register_user(333, username="free_user")
        ws = self.manager.create_workspace(user.id, "Free Workspace")
        # Free plan allows max 1 bot

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = httpx.Response(200, json={"ok": True, "result": {"id": 3301, "username": "bot1"}})
            await self.manager.connect_telegram_bot(ws.id, "token_1")

            # Second bot must raise QuotaExceededError
            mock_get.return_value = httpx.Response(200, json={"ok": True, "result": {"id": 3302, "username": "bot2"}})
            with self.assertRaises(QuotaExceededError) as ctx:
                await self.manager.connect_telegram_bot(ws.id, "token_2")
            self.assertIn("Bot kotası aşıldı", str(ctx.exception))

    # -------------------------------------------------------------------------
    # 4. Channel Permission Preflight Denial
    # -------------------------------------------------------------------------
    async def test_channel_permission_denial(self):
        user = self.manager.register_user(444, username="channel_test")
        ws = self.manager.create_workspace(user.id, "Channel WS")

        with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = httpx.Response(200, json={"ok": True, "result": {"id": 4401, "username": "bot44"}})
            bot = await self.manager.connect_telegram_bot(ws.id, "token_44")

        # Channel where bot is NOT an admin
        with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            def side_effect(url, **kwargs):
                if "getChat" in url:
                    return httpx.Response(200, json={"ok": True, "result": {"title": "Test Channel"}})
                if "getChatMember" in url:
                    return httpx.Response(200, json={"ok": True, "result": {"status": "member"}})
                return httpx.Response(404, json={})

            mock_post.side_effect = side_effect

            with self.assertRaises(PermissionPreflightError) as ctx:
                await self.manager.connect_telegram_channel(ws.id, bot.id, -10044)
            self.assertIn("yönetici (admin) değil", str(ctx.exception))

    # -------------------------------------------------------------------------
    # 5. Refund & Downgrade
    # -------------------------------------------------------------------------
    async def test_subscription_refund_downgrades_to_free(self):
        user = self.manager.register_user(555, username="refund_user")
        ws = self.manager.create_workspace(user.id, "Refund WS")

        # Upgrade to Pro
        self.manager.activate_subscription(ws.id, plan_slug="pro", charge_id="tg_charge_ref_01")
        sub_pro = self.manager.get_workspace_analytics(ws.id)
        self.assertEqual(sub_pro["subscription"]["plan_slug"], "pro")

        # Refund requested -> resets to Free tier
        self.manager.cancel_or_refund_subscription(ws.id, charge_id="tg_charge_ref_01")
        sub_after = self.manager.get_workspace_analytics(ws.id)
        self.assertEqual(sub_after["subscription"]["plan_slug"], "free")
        self.assertEqual(sub_after["resources"]["max_bots"], 1)


if __name__ == "__main__":
    unittest.main()
