import asyncio
from collections import defaultdict
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from services.telegram.asil_baron.dm import AsilBaronDMHandler
from services.telegram.asil_baron.state import ChatPreferenceStore


def handler_for(tmp_path):
    handler = object.__new__(AsilBaronDMHandler)
    handler.enabled = True
    handler.require_opt_in = False
    handler.allowed_user_ids = set()
    handler.preferences = ChatPreferenceStore(tmp_path / "preferences.json")
    handler.previous_response_ids = {}
    handler.pending_tasks = {}
    handler.pending_texts = defaultdict(list)
    handler.pending_events = {}
    handler.config = {"settings_loader": AsyncMock(return_value={"is_enabled": True, "gpt_enabled": True})}
    handler.client = SimpleNamespace(send_message=AsyncMock())
    handler._generate = AsyncMock(return_value="Bir ||| İki")
    handler._send_message = AsyncMock()
    return handler


def event(text="Merhaba"):
    return SimpleNamespace(out=False, is_private=True, raw_text=text, sender_id=7, chat_id=7,
                           get_sender=AsyncMock(return_value=SimpleNamespace(bot=False, is_self=False)))


@pytest.mark.asyncio
@pytest.mark.parametrize("switch", ["is_enabled", "gpt_enabled"])
async def test_either_panel_switch_blocks_new_and_queued_reply(tmp_path, switch):
    handler = handler_for(tmp_path)
    handler.config["settings_loader"].return_value[switch] = False
    await handler.handle_incoming_dm(event())
    await handler._reply(event(), "Merhaba")
    assert not handler.pending_tasks
    handler._generate.assert_not_awaited()
    handler._send_message.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("outgoing", [False, True])
async def test_ai_off_cancels_pending_task_and_persists(tmp_path, outgoing):
    handler = handler_for(tmp_path)
    pending = asyncio.create_task(asyncio.sleep(60))
    handler.pending_tasks[7] = pending
    handler.pending_texts[7] = ["Merhaba"]
    handler.pending_events[7] = event()
    if outgoing:
        await handler.handle_outgoing_dm(event("/ai_off"))
    else:
        await handler.handle_incoming_dm(event("/ai_off"))
    with pytest.raises(asyncio.CancelledError):
        await pending
    assert not handler.pending_tasks and not handler.pending_texts and not handler.pending_events
    assert ChatPreferenceStore(tmp_path / "preferences.json").get(7) == "disabled"


@pytest.mark.asyncio
async def test_disable_during_generation_discards_result(tmp_path):
    handler = handler_for(tmp_path)
    async def generate(*args):
        handler.config["settings_loader"].return_value["gpt_enabled"] = False
        return "Geç kalmış yanıt"
    handler._generate.side_effect = generate
    await handler._reply(event(), "Merhaba")
    handler._generate.assert_awaited_once()
    handler._send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_disable_between_bubbles_blocks_remaining_parts(tmp_path):
    handler = handler_for(tmp_path)
    async def sent(*args):
        handler.preferences.set(7, "disabled")
    handler._send_message.side_effect = sent
    await handler._reply(event(), "Merhaba")
    handler._send_message.assert_awaited_once_with(7, "Bir")


@pytest.mark.asyncio
async def test_panel_failure_blocks_reply_and_ai_on_cannot_override_panel(tmp_path):
    handler = handler_for(tmp_path)
    handler.config["settings_loader"].side_effect = RuntimeError("database unavailable")
    await handler._reply(event(), "Merhaba")
    handler._generate.assert_not_awaited()
    await handler.handle_incoming_dm(event("/ai_on"))
    assert "gönderilmeyecek" in handler._send_message.call_args.args[1]
    assert not await handler._reply_allowed(7)
