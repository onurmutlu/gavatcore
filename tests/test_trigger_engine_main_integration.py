#!/usr/bin/env python3
"""
🧪 Test Suite for AI Trigger Engine integration into main.py and admin/gpt handlers 🧪
"""

import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from ai_reactor.trigger_engine import AITriggerEngine, MoodState
from handlers.admin_handler import AdminHandler
from handlers.gpt_handler import GPTHandler
from main import GavatCoreUserbotManager


class TestTriggerEngineMainIntegration:
    """Test AI Trigger Engine integration across GavatCore"""

    def test_manager_initializes_trigger_engine(self):
        """Test that GavatCoreUserbotManager sets up AITriggerEngine"""
        manager = GavatCoreUserbotManager()
        assert manager.trigger_engine is not None
        assert isinstance(manager.trigger_engine, AITriggerEngine)
        assert manager.get_trigger_engine() is manager.trigger_engine

        # Check injection into bot configs
        for bot_name, cfg in manager.bot_configs.items():
            assert cfg.get("trigger_engine") is manager.trigger_engine
            assert cfg.get("ai_trigger_enabled") is True

    def test_manager_trigger_stats(self):
        """Test manager.get_trigger_stats for overview and user"""
        manager = GavatCoreUserbotManager()
        stats = manager.get_trigger_stats()
        assert stats["status"] == "active"
        assert "active_profiles" in stats

        # Add a profile first and check per-user stats
        manager.trigger_engine._get_or_create_profile("test_user_123")
        user_stats = manager.get_trigger_stats("test_user_123")
        assert user_stats["current_tokens"] == 0
        assert user_stats["spending_pattern"] == "unknown"

    @pytest.mark.asyncio
    async def test_admin_handler_trigger_commands(self):
        """Test AdminHandler trigger commands"""
        mock_client = AsyncMock()
        mock_client.is_connected.return_value = True

        engine = AITriggerEngine()
        config = {
            "role": "admin",
            "gpt_enabled": False,
            "auto_reply": False,
            "reply_mode": "manual",
            "trigger_engine": engine,
            "ai_trigger_enabled": True,
        }

        admin = AdminHandler(mock_client, "gawatbaba", config, trigger_engine=engine)
        admin.authorized_users = [999]  # Authorize test sender

        # Test global /trigger overview
        mock_event = AsyncMock()
        mock_event.sender_id = 999
        mock_event.raw_text = "/trigger"
        await admin.cmd_trigger_stats(mock_event)
        mock_event.respond.assert_called_once()
        resp_text = mock_event.respond.call_args[0][0]
        assert "AI REACTOR" in resp_text

        # Test /trigger_tokens
        mock_event_tokens = AsyncMock()
        mock_event_tokens.sender_id = 999
        mock_event_tokens.pattern_match.group = lambda idx: {1: "@onur", 2: "100", 3: "purchase"}[
            idx
        ]
        await admin.cmd_trigger_tokens(mock_event_tokens)
        mock_event_tokens.respond.assert_called_once()
        tokens_resp = mock_event_tokens.respond.call_args[0][0]
        assert "Token Güncellendi" in tokens_resp
        assert "100" in tokens_resp

        # Test user /trigger @onur
        mock_event_user = AsyncMock()
        mock_event_user.sender_id = 999
        mock_event_user.raw_text = "/trigger @onur"
        await admin.cmd_trigger_stats(mock_event_user)
        mock_event_user.respond.assert_called_once()
        user_resp = mock_event_user.respond.call_args[0][0]
        assert "AI TRIGGER ANALİZİ: @onur" in user_resp
        assert "100" in user_resp

        # Test /ai_reactor toggle
        mock_event_toggle = AsyncMock()
        mock_event_toggle.sender_id = 999
        mock_event_toggle.pattern_match.group = MagicMock(return_value="off")
        mock_event_toggle.raw_text = "/ai_reactor off"
        await admin.cmd_ai_reactor(mock_event_toggle)
        assert admin.config["ai_trigger_enabled"] is False

    @pytest.mark.asyncio
    async def test_gpt_handler_trigger_integration(self):
        """Test GPTHandler utilizes AITriggerEngine for incoming responses"""
        mock_client = AsyncMock()
        engine = AITriggerEngine()
        config = {
            "role": "gpt_persona",
            "gpt_enabled": True,
            "auto_reply": True,
            "reply_mode": "gpt",
            "trigger_engine": engine,
            "ai_trigger_enabled": True,
        }

        gpt = GPTHandler(mock_client, "yayincilara", config, trigger_engine=engine)

        mock_event = AsyncMock()
        mock_event.out = False
        mock_event.sender_id = 777
        mock_event.raw_text = "Selam, bana bedava token verir misin?"
        mock_event.is_private = True
        mock_event.is_reply = False
        mock_sender = MagicMock()
        mock_sender.first_name = "Ahmet"
        mock_sender.bot = False
        mock_event.get_sender = AsyncMock(return_value=mock_sender)

        response = await gpt._generate_gpt_response(mock_event)
        assert response is not None
        assert isinstance(response, str)

        # Check that user profile was created in trigger_engine
        assert "777" in engine.user_profiles
        user_profile = engine.user_profiles["777"]
        assert user_profile.user_id == "777"
        # User requested free tokens -> emotional/behavioral trigger detected
        assert len(user_profile.response_history) > 0
