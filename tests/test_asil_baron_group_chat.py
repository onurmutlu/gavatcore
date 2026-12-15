import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, patch
import pytest
from telethon.tl.types import MessageEntityMention, MessageEntityMentionName

from services.telegram.asil_baron.group_chat import AsilBaronGroupHandler


class DummyAction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        pass


@pytest.fixture
def group_handler():
    handler = object.__new__(AsilBaronGroupHandler)
    handler.client = SimpleNamespace(
        get_me=AsyncMock(return_value=SimpleNamespace(id=1001, username="siyahkare")),
        action=lambda chat_id, act: DummyAction(),
    )
    handler.bot_name = "asilbaron"
    handler.config = {"expected_username": "siyahkare"}
    handler.templates = ["Baron replik 1", "Baron replik 2"]
    handler.prompt = "Sen Asil Baron'sun."
    handler.enabled = True
    handler.cooldown_seconds = 5.0
    handler.max_replies_per_hour = 10
    handler.ai_provider = "auto"
    handler.my_id = 1001
    handler.my_username = "siyahkare"
    handler.last_reply_times = {}
    from collections import defaultdict, deque
    handler.reply_history = defaultdict(deque)
    handler.locks = defaultdict(asyncio.Lock)
    handler.allowed_group_ids = set()
    handler.grok = cast(Any, SimpleNamespace(is_configured=False, generate_reply=AsyncMock()))
    handler.openai = None
    return handler


def test_is_addressed_to_bot_with_username_mention(group_handler):
    event = SimpleNamespace(message=SimpleNamespace(entities=None))
    assert group_handler.is_addressed_to_bot(event, "Selam @SiyahKare nasılsın?") is True
    assert group_handler.is_addressed_to_bot(event, "@siyahkare burada mısın?") is True
    assert group_handler.is_addressed_to_bot(event, "Selam @baskabiri nasılsın?") is False


def test_is_addressed_to_bot_with_keyword_trigger(group_handler):
    event = SimpleNamespace(message=SimpleNamespace(entities=None))
    assert group_handler.is_addressed_to_bot(event, "Asil Baron ne düşünüyorsun?") is True
    assert group_handler.is_addressed_to_bot(event, "baron bey bakar mısınız?") is True
    assert group_handler.is_addressed_to_bot(event, "Bugün hava çok güzel") is False


def test_is_addressed_to_bot_with_entities(group_handler):
    entity = MessageEntityMentionName(offset=0, length=5, user_id=1001)
    event = SimpleNamespace(message=SimpleNamespace(entities=[entity]))
    assert group_handler.is_addressed_to_bot(event, "selam sana") is True

    other_entity = MessageEntityMentionName(offset=0, length=5, user_id=9999)
    event_other = SimpleNamespace(message=SimpleNamespace(entities=[other_entity]))
    assert group_handler.is_addressed_to_bot(event_other, "selam sana") is False


@pytest.mark.asyncio
async def test_is_reply_to_bot(group_handler):
    # Reply to bot's message
    event_reply = SimpleNamespace(
        is_reply=True,
        get_reply_message=AsyncMock(return_value=SimpleNamespace(
            sender_id=1001,
            get_sender=AsyncMock(return_value=SimpleNamespace(username="siyahkare")),
        )),
    )
    assert await group_handler.is_reply_to_bot(event_reply) is True

    # Reply to another user's message
    event_reply_other = SimpleNamespace(
        is_reply=True,
        get_reply_message=AsyncMock(return_value=SimpleNamespace(
            sender_id=2002,
            get_sender=AsyncMock(return_value=SimpleNamespace(username="diger")),
        )),
    )
    assert await group_handler.is_reply_to_bot(event_reply_other) is False

    # Not a reply
    event_not_reply = SimpleNamespace(is_reply=False)
    assert await group_handler.is_reply_to_bot(event_not_reply) is False


def test_rate_limits_cooldown_and_max_replies(group_handler):
    chat_id = -100123456
    assert group_handler._check_rate_limits(chat_id) is True

    group_handler._record_reply(chat_id)
    # Immediately check again -> suppressed by cooldown
    assert group_handler._check_rate_limits(chat_id) is False


@pytest.mark.asyncio
async def test_handle_group_message_replies_using_grok(group_handler):
    group_handler.grok.is_configured = True
    group_handler.grok.generate_reply = AsyncMock(return_value="Cesaretin beni etkiledi.")

    event = SimpleNamespace(
        out=False,
        is_group=True,
        chat_id=-100111,
        sender_id=5555,
        raw_text="@siyahkare sen kimsin?",
        message=SimpleNamespace(entities=None),
        get_sender=AsyncMock(return_value=SimpleNamespace(bot=False, is_self=False)),
        is_reply=False,
        reply=AsyncMock(),
    )

    await group_handler.handle_group_message(event)

    event.reply.assert_awaited_once_with("Cesaretin beni etkiledi.")
    group_handler.grok.generate_reply.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_group_message_falls_back_to_template_when_grok_fails(group_handler):
    group_handler.grok.is_configured = True
    group_handler.grok.generate_reply = AsyncMock(side_effect=RuntimeError("Grok service error"))

    event = SimpleNamespace(
        out=False,
        is_group=True,
        chat_id=-100222,
        sender_id=6666,
        raw_text="asil baron burası neresi?",
        message=SimpleNamespace(entities=None),
        get_sender=AsyncMock(return_value=SimpleNamespace(bot=False, is_self=False)),
        is_reply=False,
        reply=AsyncMock(),
    )

    await group_handler.handle_group_message(event)

    event.reply.assert_awaited_once()
    reply_arg = event.reply.await_args[0][0]
    assert reply_arg in group_handler.templates


@pytest.mark.asyncio
async def test_handle_group_message_ignores_unrelated_messages(group_handler):
    event = SimpleNamespace(
        out=False,
        is_group=True,
        chat_id=-100333,
        sender_id=7777,
        raw_text="bugün hava çok sıcak değil mi arkadaşlar?",
        message=SimpleNamespace(entities=None),
        get_sender=AsyncMock(return_value=SimpleNamespace(bot=False, is_self=False)),
        is_reply=False,
        reply=AsyncMock(),
    )

    await group_handler.handle_group_message(event)
    event.reply.assert_not_awaited()
