#!/usr/bin/env python3
"""
Unit and Integration Tests for UnifiedBotHandler
=================================================
Validates centralized message handling, bot hook plugins, debouncing,
anti-spam, character routing, group mention detection, and error resilience.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from telethon.errors.rpcerrorlist import FloodWaitError

from services.telegram.unified_bot_handler import (
    BalkizHook,
    BaronHook,
    BotHook,
    LaraHook,
    UnifiedBotHandler,
    handle_bot_dm,
    handle_bot_group_message,
    unified_bot_handler,
)


class MockSender:
    def __init__(self, sender_id: int = 12345, first_name: str = "TestUser", username: str = "testuser") -> None:
        self.id = sender_id
        self.first_name = first_name
        self.username = username


class MockEvent:
    def __init__(
        self,
        text: str = "",
        chat_id: int = -1001234567,
        event_id: int = 999,
        reply_to_msg_id: Optional[int] = None,
        sender: Optional[MockSender] = None,
    ) -> None:
        self.raw_text = text
        self.text = text
        self.chat_id = chat_id
        self.id = event_id
        self.reply_to_msg_id = reply_to_msg_id
        self._sender = sender or MockSender()

    async def get_sender(self) -> MockSender:
        return self._sender

    async def get_reply_message(self) -> Any:
        if self.reply_to_msg_id:
            return SimpleNamespace(sender_id=777)
        return None


def test_unified_bot_handler_initialization() -> None:
    handler = UnifiedBotHandler()
    assert "balkiz" in handler.hooks
    assert "baron" in handler.hooks
    assert "lara" in handler.hooks
    assert "yayincilara" in handler.hooks
    assert handler.stats["total_dms"] == 0
    assert handler.stats["errors"] == 0


def test_custom_hook_registration() -> None:
    handler = UnifiedBotHandler()

    class CustomHook(BotHook):
        def __init__(self) -> None:
            super().__init__("custom")

        async def handle_command(
            self,
            client: Any,
            sender: Any,
            message_text: str,
            bot_key: str,
            message_id: Optional[int] = None,
        ) -> Optional[str]:
            if message_text == "/custom":
                return "Custom Command Output"
            return None

    handler.register_hook("custom_bot", CustomHook())
    hook = handler.get_hook("custom_bot")
    assert hook is not None
    assert hook.name == "custom"


@pytest.mark.asyncio
async def test_balkiz_special_commands_and_loyalty() -> None:
    hook = BalkizHook()
    client = MagicMock()
    sender = MockSender(sender_id=888)

    # Test /seferverse
    resp_sefer = await hook.handle_command(client, sender, "/seferverse", "balkiz")
    assert resp_sefer is not None
    assert "SEFERVerse" in resp_sefer

    # Test /loyalty
    resp_loyalty = await hook.handle_command(client, sender, "/loyalty", "balkiz")
    assert resp_loyalty is not None
    assert "Sadakat Durumu" in resp_loyalty

    # Test /poem
    resp_poem = await hook.handle_command(client, sender, "/poem", "balkiz")
    assert resp_poem is not None
    assert "kod şiiri" in resp_poem

    # Test sentiment loyalty adjustments in before_reply
    ctx: Dict[str, Any] = {}
    await hook.before_reply(client, sender, "Seni çok seviyorum canım", "balkiz", ctx)
    assert hook.get_loyalty_score("888") > 1.0 or hook.get_loyalty_score("888") == 1.0
    assert "Balkız gibi konuş" in ctx.get("extra_prompt", "")

    # Negative sentiment drops loyalty
    hook.loyalty_scores["888"] = 0.8
    await hook.before_reply(client, sender, "Çok aptal bir sistem bu", "balkiz", ctx)
    assert hook.get_loyalty_score("888") == pytest.approx(0.7)


@pytest.mark.asyncio
async def test_baron_special_commands() -> None:
    hook = BaronHook()
    client = MagicMock()
    sender = MockSender(sender_id=777)

    with patch("services.telegram.unified_bot_handler.read_panel_settings", return_value={"humanizer_enabled": True}):
        resp = await hook.handle_command(client, sender, "/durum", "baron")
        assert resp is not None
        assert "Baron Komuta Merkezi Aktif" in resp


@pytest.mark.asyncio
async def test_lara_commands_and_vip_payment_flow() -> None:
    hook = LaraHook()
    client = MagicMock()
    sender = MockSender(sender_id=666)

    # Test /mode command
    resp_mode = await hook.handle_command(client, sender, "/mode", "lara")
    assert resp_mode is not None
    assert "Lara mod" in resp_mode

    # Test Payment intent keyword triggers immediate VIP instruction
    ctx: Dict[str, Any] = {}
    resp_payment = await hook.before_reply(client, sender, "Hesap ve iban bilgilerini gönderir misin?", "lara", ctx)
    assert resp_payment is not None
    assert "VIP" in resp_payment

    # Test VIP keyword sets extra_prompt context
    ctx.clear()
    resp_vip = await hook.before_reply(client, sender, "Özel vip odanız var mı?", "lara", ctx)
    assert resp_vip is None
    assert "VIP" in ctx.get("extra_prompt", "")


@pytest.mark.asyncio
async def test_dm_batching_debounce() -> None:
    handler = UnifiedBotHandler()
    user_key = "test_bot:999"

    first_task = asyncio.create_task(handler._collect_dm_batch(user_key, "Mesaj 1", delay=0.05))
    await asyncio.sleep(0.01)
    second_res = await handler._collect_dm_batch(user_key, "Mesaj 2", delay=0.05)

    assert second_res is None
    first_res = await first_task
    assert first_res == "Mesaj 1\nMesaj 2"


@pytest.mark.asyncio
async def test_dm_sliding_window_debounce_multiple_messages() -> None:
    handler = UnifiedBotHandler()
    user_key = "test_bot:1000"

    # Start first message with 0.06s debounce
    task = asyncio.create_task(handler._collect_dm_batch(user_key, "Selam", delay=0.06))
    await asyncio.sleep(0.03)

    # Second message extends window by another 0.06s
    res2 = await handler._collect_dm_batch(user_key, "nasılsın", delay=0.06)
    assert res2 is None
    await asyncio.sleep(0.03)

    # Third message extends window again
    res3 = await handler._collect_dm_batch(user_key, "bir şey soracaktım", delay=0.06)
    assert res3 is None

    # Wait for the combined result
    combined = await task
    assert combined == "Selam\nnasılsın\nbir şey soracaktım"


@pytest.mark.asyncio
async def test_handle_dm_absorbs_rapid_messages_into_single_ai_call() -> None:
    handler = UnifiedBotHandler()
    handler.debounce_seconds = 0.08
    client = MagicMock()
    sender = MockSender(sender_id=7777, first_name="TestUser")

    mock_humanizer = MagicMock()
    mock_humanizer.send_typing_then_message = AsyncMock()
    handler._humanizers["baron"] = mock_humanizer

    # Mock Grok reply generator
    handler.grok_client.api_key = "test-key"
    handler.grok_client.generate_reply = AsyncMock(return_value="Tek yanıt üretildi!")  # type: ignore[method-assign]

    # Send first message as task
    task1 = asyncio.create_task(
        handler.handle_dm(client, sender, "Mesaj bir", bot_key="baron")
    )
    await asyncio.sleep(0.02)

    # Send second message immediately
    handled2 = await handler.handle_dm(client, sender, "Mesaj iki", bot_key="baron")
    assert handled2 is True  # Absorbed without calling fallback!

    # Wait for first task to finish debouncing and responding
    handled1 = await task1
    assert handled1 is True

    # Assert AI was only called ONCE with the combined text
    handler.grok_client.generate_reply.assert_awaited_once()
    await_args = handler.grok_client.generate_reply.await_args
    assert await_args is not None
    _, call_kwargs = await_args
    assert "Mesaj bir\nMesaj iki" in call_kwargs["user_text"]

    # Assert humanizer sent only 1 message
    mock_humanizer.send_typing_then_message.assert_awaited_once()



@pytest.mark.asyncio
async def test_anti_spam_cooldown() -> None:
    handler = UnifiedBotHandler()
    handler.cooldown_seconds = 2.0
    user_key = "bot:111"

    # First message: not rate limited
    assert handler._is_rate_limited(user_key) is False

    # Immediate second message: rate limited!
    assert handler._is_rate_limited(user_key) is True


@pytest.mark.asyncio
async def test_handle_dm_command_execution() -> None:
    handler = UnifiedBotHandler()
    client = MagicMock()
    sender = MockSender(sender_id=555)

    mock_humanizer = MagicMock()
    mock_humanizer.send_typing_then_message = AsyncMock()
    handler._humanizers["balkiz"] = mock_humanizer

    # Send command /seferverse
    handled = await handler.handle_dm(
        client=client,
        sender=sender,
        message_text="/seferverse",
        message_id=101,
        bot_key="balkiz",
    )

    assert handled is True
    assert handler.stats["commands_handled"] == 1
    mock_humanizer.send_typing_then_message.assert_awaited_once()
    await_args = mock_humanizer.send_typing_then_message.await_args
    assert await_args is not None
    call_args = await_args[1]
    assert call_args["chat_id"] == 555
    assert "SEFERVerse" in call_args["message"]
    assert call_args["reply_to"] == 101


@pytest.mark.asyncio
async def test_handle_dm_with_grok_ai() -> None:
    handler = UnifiedBotHandler()
    client = MagicMock()
    sender = MockSender(sender_id=444, first_name="Ali")

    mock_humanizer = MagicMock()
    mock_humanizer.send_typing_then_message = AsyncMock()
    handler._humanizers["baron"] = mock_humanizer

    # Mock GrokClient to return a response
    handler.grok_client.api_key = "xai-test-key"
    handler.grok_client.generate_reply = AsyncMock(return_value="Baron yanıtı: Masaya ne koyuyorsun?")  # type: ignore[method-assign]
    
    handled = await handler.handle_dm(
        client=client,
        sender=sender,
        message_text="Merhaba iş konuşmak istiyorum",
        bot_key="baron",
    )

    assert handled is True
    assert handler.stats["grok_replies"] == 1
    mock_humanizer.send_typing_then_message.assert_awaited_once()
    await_args = mock_humanizer.send_typing_then_message.await_args
    assert await_args is not None
    call_args = await_args[1]
    assert call_args["message"] == "Baron yanıtı: Masaya ne koyuyorsun?"


@pytest.mark.asyncio
async def test_handle_dm_template_fallback_when_ai_unconfigured() -> None:
    handler = UnifiedBotHandler()
    client = MagicMock()
    sender = MockSender(sender_id=333, first_name="Mehmet")

    mock_humanizer = MagicMock()
    mock_humanizer.send_typing_then_message = AsyncMock()
    handler._humanizers["baron"] = mock_humanizer

    # Set Grok & GPT as unconfigured
    handler.grok_client.api_key = ""
    handler.gpt_generator.client = None

    handled = await handler.handle_dm(
        client=client,
        sender=sender,
        message_text="Selam",
        bot_key="baron",
    )

    assert handled is True
    assert handler.stats["template_replies"] == 1
    mock_humanizer.send_typing_then_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_group_message_scenarios() -> None:
    handler = UnifiedBotHandler()
    client = MagicMock()
    client.get_me = AsyncMock(return_value=SimpleNamespace(id=777))

    mock_humanizer = MagicMock()
    mock_humanizer.send_typing_then_message = AsyncMock()
    handler._humanizers["baron"] = mock_humanizer

    # 1. Ignored when bot is NOT mentioned and NOT replied to
    event_ignore = MockEvent(text="Genel sohbet mesajı", reply_to_msg_id=None)
    handled_ignore = await handler.handle_group_message(
        client=client,
        event=event_ignore,
        bot_username="baron_bot",
        bot_key="baron",
    )
    assert handled_ignore is False

    # 2. Responded when bot IS mentioned
    handler.grok_client.api_key = "xai-test-key"
    handler.grok_client.generate_reply = AsyncMock(return_value="Grupta cevap veriyorum.")  # type: ignore[method-assign]
    
    event_mention = MockEvent(text="@baron_bot selam nasılsın?", reply_to_msg_id=None)
    handled_mention = await handler.handle_group_message(
        client=client,
        event=event_mention,
        bot_username="baron_bot",
        bot_key="baron",
    )
    assert handled_mention is True
    assert handler.stats["total_group_messages"] == 1
    mock_humanizer.send_typing_then_message.assert_awaited_once()
    await_args = mock_humanizer.send_typing_then_message.await_args
    assert await_args is not None
    call_args = await_args[1]
    assert call_args["chat_id"] == event_mention.chat_id
    assert call_args["reply_to"] == event_mention.id


@pytest.mark.asyncio
async def test_flood_wait_handling() -> None:
    handler = UnifiedBotHandler()
    client = MagicMock()
    sender = MockSender(sender_id=222)

    mock_humanizer = MagicMock()
    mock_humanizer.send_typing_then_message = AsyncMock(side_effect=FloodWaitError(request=None))
    mock_humanizer.send_typing_then_message.side_effect.seconds = 0
    handler._humanizers["test_bot"] = mock_humanizer

    with patch("asyncio.sleep", AsyncMock()):
        handled = await handler.handle_dm(
            client=client,
            sender=sender,
            message_text="Test flood",
            bot_key="test_bot",
        )

        assert handled is False
        assert handler.stats["flood_waits"] == 1
