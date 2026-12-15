"""Inbound Telegram group chat mention and reply handler for ASİL BARON."""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import re
from typing import Any, Deque, Dict, List, Optional, Set, cast

from openai import AsyncOpenAI
import structlog
from telethon import events
from telethon.errors import FloodWaitError
from telethon.tl.types import MessageEntityMention, MessageEntityMentionName

from services.ai.grok_client import GrokClient
from .announcements import DEFAULT_VARIATIONS

logger = structlog.get_logger("gavatcore.asil_baron_group")


def _as_bool(value: Any, default: bool = False) -> bool:
    """Parse string-backed booleans from ConfigManager safely."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


class AsilBaronGroupHandler:
    """Replies to @mentions, replies, or name calls in Telegram groups."""

    def __init__(self, client: Any, bot_name: str, config: Dict[str, Any]) -> None:
        self.client = client
        self.bot_name = bot_name
        self.config = config

        self.profile = self._load_profile(config.get("persona_file"))
        self.templates: List[str] = list(self.profile.get("reply_messages", DEFAULT_VARIATIONS))
        self.prompt: str = self.profile.get("persona", {}).get("gpt_prompt", "")

        self.enabled: bool = _as_bool(
            config.get("group_reply_enabled", True)
            if "group_reply_enabled" in config
            else os.getenv("ASILBARON_GROUP_REPLY_ENABLED", "true"),
            True,
        )

        self.cooldown_seconds: float = max(
            2.0,
            float(os.getenv("ASILBARON_GROUP_COOLDOWN_SECONDS", "10.0")),
        )
        self.max_replies_per_hour: int = max(
            1,
            int(os.getenv("ASILBARON_GROUP_MAX_REPLIES_PER_HOUR", "30")),
        )

        self.ai_provider: str = str(
            config.get("ai_provider") or os.getenv("ASILBARON_AI_PROVIDER", "auto")
        ).lower()

        # AI Clients
        self.grok = GrokClient()
        openai_key = os.getenv("OPENAI_API_KEY", "").strip()
        self.openai: Optional[AsyncOpenAI] = (
            AsyncOpenAI(api_key=openai_key) if openai_key else None
        )
        self.openai_model = os.getenv("ASILBARON_OPENAI_MODEL", "gpt-4o-mini")

        # Bot identity cache
        self.my_id: Optional[int] = None
        self.my_username: str = (config.get("expected_username") or "siyahkare").lstrip("@").lower()

        # State & rate limiting
        self.last_reply_times: Dict[int, datetime] = {}
        self.reply_history: Dict[int, Deque[datetime]] = defaultdict(deque)
        self.locks: Dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)

        raw_allowed = os.getenv("ASILBARON_GROUP_ALLOWED_IDS", "").strip()
        self.allowed_group_ids: Set[int] = self._parse_ids(raw_allowed) if raw_allowed else set()

    @staticmethod
    def _parse_ids(raw: str) -> Set[int]:
        ids = set()
        for item in raw.split(","):
            item = item.strip()
            if item:
                try:
                    ids.add(int(item))
                except ValueError:
                    continue
        return ids

    @staticmethod
    def _load_profile(path_value: Optional[str]) -> Dict[str, Any]:
        if not path_value:
            path_value = "data/personas/asil_baron.json"
        path = Path(path_value)
        if path.exists():
            try:
                with path.open("r", encoding="utf-8") as handle:
                    data = json.load(handle)
                if isinstance(data, dict):
                    return data
            except Exception as e:
                logger.warning("Failed to load persona profile, using defaults", error=str(e))
        return {}

    async def _resolve_me(self) -> None:
        """Cache bot's user ID and username."""
        if self.my_id is None:
            try:
                me = await self.client.get_me()
                if me:
                    self.my_id = me.id
                    if getattr(me, "username", None):
                        self.my_username = me.username.lower()
            except Exception as e:
                logger.debug("Could not resolve get_me in group handler", error=str(e))

    def register_handlers(self) -> None:
        """Register Telethon event listener for group messages."""
        self.client.on(
            events.NewMessage(
                incoming=True,
                func=lambda event: getattr(event, "is_group", False) or getattr(event, "is_channel", False),
            )
        )(self.handle_group_message)

        logger.info(
            "ASİL BARON group mention/chat handler active",
            enabled=self.enabled,
            cooldown=self.cooldown_seconds,
            grok_available=self.grok.is_configured,
            openai_available=self.openai is not None,
            ai_provider=self.ai_provider,
        )

    def is_addressed_to_bot(self, event: Any, text: str) -> bool:
        """Check whether the message mentions, replies to, or names the bot."""
        text_lower = text.lower()

        # 1. Check direct username mention: @siyahkare or configured username
        if f"@{self.my_username}" in text_lower:
            return True

        # 2. Check Telethon message entities for mention
        entities = getattr(event.message, "entities", None)
        if entities:
            for ent in entities:
                if isinstance(ent, MessageEntityMentionName):
                    if self.my_id and ent.user_id == self.my_id:
                        return True
                elif isinstance(ent, MessageEntityMention):
                    offset = ent.offset
                    length = ent.length
                    mention_text = text[offset : offset + length].lower().lstrip("@")
                    if mention_text == self.my_username:
                        return True

        # 3. Check keywords / name triggers
        triggers = ["asil baron", "asilbaron", "baron bey", "baron abi"]
        if any(re.search(rf"\b{re.escape(trigger)}\b", text_lower) for trigger in triggers):
            return True

        return False

    async def is_reply_to_bot(self, event: Any) -> bool:
        """Check if message is an explicit reply to one of the bot's messages."""
        if not getattr(event, "is_reply", False):
            return False

        try:
            reply_msg = await event.get_reply_message()
            if not reply_msg:
                return False
            if self.my_id and reply_msg.sender_id == self.my_id:
                return True
            # Also check if replied message was from bot's expected username
            sender = await reply_msg.get_sender()
            if sender and getattr(sender, "username", None):
                if sender.username.lower() == self.my_username:
                    return True
        except Exception as e:
            logger.debug("Error checking reply recipient", error=str(e))
        return False

    def _check_rate_limits(self, chat_id: int) -> bool:
        """Return False if cooldown or hourly limit has been exceeded for this group."""
        now = datetime.now(timezone.utc)

        # Check cooldown
        last_time = self.last_reply_times.get(chat_id)
        if last_time and (now - last_time).total_seconds() < self.cooldown_seconds:
            logger.debug("Group reply suppressed by cooldown", chat_id=chat_id)
            return False

        # Check hourly replies
        history = self.reply_history[chat_id]
        one_hour_ago = now - timedelta(hours=1)
        while history and history[0] < one_hour_ago:
            history.popleft()

        if len(history) >= self.max_replies_per_hour:
            logger.warning("Group reply hourly cap reached", chat_id=chat_id)
            return False

        return True

    def _record_reply(self, chat_id: int) -> None:
        now = datetime.now(timezone.utc)
        self.last_reply_times[chat_id] = now
        self.reply_history[chat_id].append(now)

    async def handle_group_message(self, event: Any) -> None:
        """Process incoming group messages, replying when mentioned or replied to."""
        if not self.enabled:
            return

        # Ignore outgoing messages
        if getattr(event, "out", False):
            return

        chat_id = event.chat_id
        if self.allowed_group_ids and chat_id not in self.allowed_group_ids:
            return

        # Ensure bot user ID is resolved
        await self._resolve_me()

        # Ignore bots
        try:
            sender = await event.get_sender()
            if sender and (getattr(sender, "bot", False) or getattr(sender, "is_self", False)):
                return
        except Exception:
            pass

        raw_text = (getattr(event, "raw_text", None) or "").strip()
        if not raw_text:
            return

        # Determine if addressed to bot
        addressed = self.is_addressed_to_bot(event, raw_text)
        if not addressed:
            addressed = await self.is_reply_to_bot(event)

        if not addressed:
            return

        # Enforce rate limits
        if not self._check_rate_limits(chat_id):
            return

        # Lock per chat to serialize responses
        async with self.locks[chat_id]:
            # Double check cooldown inside lock
            now = datetime.now(timezone.utc)
            last_time = self.last_reply_times.get(chat_id)
            if last_time and (now - last_time).total_seconds() < self.cooldown_seconds:
                return

            self._record_reply(chat_id)

            clean_text = re.sub(rf"@{re.escape(self.my_username)}", "", raw_text, flags=re.IGNORECASE).strip()
            if not clean_text:
                clean_text = raw_text

            reply_text = await self._generate_group_reply(chat_id, clean_text)
            if not reply_text:
                return

            try:
                # Simulate realistic typing delay
                if hasattr(self.client, "action"):
                    try:
                        async with self.client.action(chat_id, "typing"):
                            await asyncio.sleep(random.uniform(0.5, 1.5))
                    except Exception:
                        pass

                await event.reply(reply_text)
                logger.info(
                    "ASİL BARON group mention reply sent",
                    chat_id=chat_id,
                    sender_id=event.sender_id,
                    reply=reply_text[:60],
                )
            except FloodWaitError as error:
                logger.warning("FloodWait on group reply", seconds=error.seconds, chat_id=chat_id)
            except Exception as error:
                logger.warning("Failed to send group reply", error=str(error), chat_id=chat_id)

    async def _generate_group_reply(self, chat_id: int, text: str) -> str:
        """Generate in-character group response using Grok, OpenAI, or template fallback."""
        instructions = self._group_instructions()

        # 1. Try Grok if configured and preferred/auto
        if self.ai_provider in ("grok", "auto") and self.grok.is_configured:
            try:
                output = await self.grok.generate_reply(
                    system_prompt=instructions,
                    user_text=text,
                    max_tokens=150,
                    temperature=0.75,
                )
                if output and output.strip():
                    return self._clean_reply(output)
            except Exception as error:
                logger.warning("Grok group reply error; trying next provider", error=str(error))

        # 2. Try OpenAI if available
        if self.openai and self.ai_provider in ("openai", "auto"):
            try:
                response = await self.openai.chat.completions.create(
                    model=self.openai_model,
                    messages=[
                        {"role": "system", "content": instructions},
                        {"role": "user", "content": text},
                    ],
                    max_tokens=150,
                    temperature=0.75,
                )
                if response.choices and len(response.choices) > 0:
                    choice_text = (response.choices[0].message.content or "").strip()
                    if choice_text:
                        return self._clean_reply(choice_text)
            except Exception as error:
                logger.warning("OpenAI group reply error", error=str(error))

        # 3. Fallback: select from persona template variations
        return self._fallback_reply(text)

    def _group_instructions(self) -> str:
        base_prompt = self.prompt or (
            "Sen @SiyahKare hesabının ASİL BARON karakterisin. "
            "Özgüvenli, karizmatik, net ve otoriter bir üslupla konuşursun."
        )
        return (
            f"{base_prompt}\n\n"
            "ÖNEMLİ GRUP KURALLARI:\n"
            "- Bir Telegram grubunda sana hitap eden kullanıcıya doğrudan yanıt veriyorsun.\n"
            "- Maksimum 1-2 cümle, son derece vurucu, net, zeki ve özgüvenli Türkçe konuş.\n"
            "- Asla lafı uzatma, spam yapma, yapay zeka olduğunu gereksiz yere tekrarlama.\n"
            "- Kullanıcı gruba katılmak isterse /davet yazmasını söyle; bağlantı uydurma."
        )

    def _clean_reply(self, text: str) -> str:
        cleaned = text.strip().strip('"').strip("'")
        # If response returned bubble delimiters, pick the first one for group chat
        if "|||" in cleaned:
            parts = [p.strip() for p in cleaned.split("|||") if p.strip()]
            if parts:
                cleaned = parts[0]
        return cleaned

    def _fallback_reply(self, text: str) -> str:
        """Deterministic template fallback based on input hash."""
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:2], "big") % len(self.templates)
        return self._clean_reply(self.templates[idx])
