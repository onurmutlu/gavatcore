"""Consent-aware inbound Telethon DM handler for the ASİL BARON persona."""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, cast

from openai import AsyncOpenAI, AsyncStream
import structlog
from telethon import events
from telethon.errors import FloodWaitError

from services.ai.grok_client import GrokClient

from .state import ChatPreferenceStore


logger = structlog.get_logger("gavatcore.asil_baron_dm")


def _as_bool(value: Any, default: bool = False) -> bool:
    """Parse environment/config booleans without treating ``"false"`` as true."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


class AsilBaronDMHandler:
    """Reply to incoming private messages; never initiate a conversation."""

    def __init__(self, client: Any, bot_name: str, config: Dict[str, Any]):
        self.client = client
        self.bot_name = bot_name
        self.config = config
        self.profile = self._load_profile(config.get("persona_file"))
        self.templates: List[str] = list(self.profile.get("reply_messages", []))
        self.prompt = self.profile.get("persona", {}).get("gpt_prompt", "")
        self.enabled = _as_bool(config.get("auto_reply"), True)
        self.require_opt_in = _as_bool(config.get("require_opt_in"), False)
        self.hybrid_mode = _as_bool(
            config.get("hybrid_mode", True)
            if "hybrid_mode" in config
            else (config.get("reply_mode") == "hybrid" or _as_bool(os.getenv("ASILBARON_HYBRID_MODE"), True))
        )
        self.model_name = os.getenv("ASILBARON_OPENAI_MODEL", "gpt-5.4-mini")
        self.invite_url = os.getenv("ASILBARON_INVITE_URL", "").strip()
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        self.openai: Optional[AsyncOpenAI] = AsyncOpenAI(api_key=api_key) if api_key else None
        self.ai_provider: str = str(
            config.get("ai_provider") or os.getenv("ASILBARON_AI_PROVIDER", "auto")
        ).lower()
        self.grok_only = _as_bool(config.get("grok_only"), False)
        self.grok = GrokClient()

        self.previous_response_ids: Dict[int, str] = {}
        self.allowed_user_ids = self._parse_allowed_user_ids(
            os.getenv("ASILBARON_DM_ALLOWED_USER_IDS", "")
        )
        state_path = Path(
            os.getenv("ASILBARON_DM_STATE_PATH", "data/runtime/asil_baron_dm_state.json")
        )
        self.preferences = ChatPreferenceStore(state_path)
        self.pending_texts: Dict[int, List[str]] = defaultdict(list)
        self.pending_events: Dict[int, Any] = {}
        self.pending_tasks: Dict[int, asyncio.Task] = {}
        self.locks: Dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self.reply_times: Dict[int, Deque[datetime]] = defaultdict(deque)
        self.debounce_seconds = max(0.2, float(os.getenv("ASILBARON_DM_DEBOUNCE_SECONDS", "1.5")))
        self.max_replies_per_hour = max(
            1, min(60, int(os.getenv("ASILBARON_DM_MAX_REPLIES_PER_HOUR", "20")))
        )
        self._bot_sent_message_ids: set[int] = set()
        self._recent_bot_messages: Dict[int, Deque[str]] = defaultdict(lambda: deque(maxlen=20))

    @staticmethod
    def _parse_allowed_user_ids(raw: str):
        values = set()
        for item in raw.split(","):
            item = item.strip()
            if item:
                values.add(int(item))
        return values

    @staticmethod
    def _load_profile(path_value: Optional[str]) -> Dict[str, Any]:
        if not path_value:
            raise ValueError("ASİL BARON persona_file is required")
        path = Path(path_value)
        with path.open("r", encoding="utf-8") as handle:
            profile = json.load(handle)
        if not isinstance(profile, dict):
            raise ValueError("ASİL BARON persona must be a JSON object")
        replies = profile.get("reply_messages", [])
        if len(replies) != 30:
            raise ValueError("ASİL BARON persona must contain exactly 30 reply_messages")
        return cast(Dict[str, Any], profile)

    def register_handlers(self) -> None:
        self.client.on(events.NewMessage(incoming=True, func=lambda event: event.is_private))(
            self.handle_incoming_dm
        )
        self.client.on(events.NewMessage(outgoing=True, func=lambda event: event.is_private))(
            self.handle_outgoing_dm
        )
        logger.info(
            "ASİL BARON inbound DM handler active",
            templates=len(self.templates),
            gpt_available=self.openai is not None,
            grok_available=self.grok.is_configured,
            ai_provider=self.ai_provider,
            consent_required=self.require_opt_in,
            hybrid_mode=self.hybrid_mode,
        )

    def _cancel_pending(self, chat_id: int) -> None:
        pending = getattr(self, "pending_tasks", {}).pop(chat_id, None)
        if pending and pending is not asyncio.current_task() and not pending.done():
            pending.cancel()
        getattr(self, "pending_texts", {}).pop(chat_id, None)
        getattr(self, "pending_events", {}).pop(chat_id, None)

    async def _panel_allows(self, ai: bool = True) -> bool:
        if not self.enabled:
            return False
        loader = getattr(self, "config", {}).get("settings_loader")
        if not loader:
            return True
        try:
            settings = await loader()
            return bool(settings.get("is_enabled") and not settings.get("automation_paused") and (not ai or settings.get("gpt_enabled")))
        except Exception:
            logger.warning("Panel DM switches unavailable; automatic reply blocked")
            return False

    async def _reply_allowed(self, chat_id: int) -> bool:
        allowed = await self._panel_allows()
        # Read preference after the database await, so /ai_off cannot race this check.
        preference = self.preferences.get(chat_id)
        return allowed and preference != "disabled" and (
            not self.require_opt_in or preference == "enabled"
        )

    async def handle_incoming_dm(self, event: Any) -> None:
        if not self.enabled or event.out or not event.is_private:
            return

        text = (event.raw_text or "").strip()
        if not text or len(text) > 4000:
            return

        sender = await event.get_sender()
        if getattr(sender, "bot", False) or getattr(sender, "is_self", False):
            return
        if self.allowed_user_ids and event.sender_id not in self.allowed_user_ids:
            logger.info("Allowlist dışı DM yok sayıldı", sender_id=event.sender_id)
            return

        chat_id = int(event.chat_id)
        command = text.casefold()
        if command in {"/learn_on", "/learn_confirm", "/learn_off", "/learn_status", "/learn_openai_on", "/learn_openai_confirm", "/learn_openai_off"}:
            loader = self.config.get("learning_command_loader")
            if loader and event.sender_id == chat_id:
                response = await loader(chat_id, command)
                if response:
                    await self._send_local(event, [response])
                    if command in {"/learn_on", "/learn_openai_on"}:
                        await loader(chat_id, command, delivered=True)
            return
        if command == "/ai_on":
            self.preferences.set(chat_id, "enabled")
            self.previous_response_ids.pop(chat_id, None)
            active = await self._panel_allows()
            await self._send_local(event, [
                "Tamam. AI destekli yanıtları açtım; /ai_off ile kapatabilirsin."
                if active else "Sohbet tercihin açıldı; panelde otomatik yanıt veya AI motoru kapalı olduğu için AI yanıtı gönderilmeyecek."
            ])
            return

        if command == "/ai_off":
            self.preferences.set(chat_id, "disabled")
            self._cancel_pending(chat_id)
            self.previous_response_ids.pop(chat_id, None)
            await self._send_local(event, ["Tamam, otomatik yanıtları durdurdum."])
            return

        if not await self._panel_allows(ai=False):
            self._cancel_pending(chat_id)
            return
        preference = self.preferences.get(chat_id)
        if self.require_opt_in and preference != "enabled":
            if preference == "unknown":
                self.preferences.set(chat_id, "prompted")
                await self._send_local(
                    event,
                    [
                        "Bu hesap AI destekli yanıt kullanıyor. Devam etmek için /ai_on, "
                        "yanıt istemiyorsan /ai_off yazabilirsin."
                    ],
                )
            return
        if preference == "disabled":
            return

        if command in {"/davet", "davet", "grup", "/grup"}:
            if self.invite_url:
                await self._send_local(
                    event, [f"Topluluğa buradan katılabilirsin: {self.invite_url}"]
                )
            else:
                await self._send_local(
                    event,
                    ["Davet bağlantısı henüz ayarlı değil; grup yöneticisinden isteyebilirsin."],
                )
            return

        if not await self._reply_allowed(chat_id):
            self._cancel_pending(chat_id)
            return
        if not self._within_rate_limit(chat_id):
            logger.info("DM saatlik yanıt sınırı uygulandı", chat_id=chat_id)
            return

        self.pending_texts[chat_id].append(text)
        self.pending_texts[chat_id] = self.pending_texts[chat_id][-3:]
        self.pending_events[chat_id] = event

        current = self.pending_tasks.get(chat_id)
        if current and not current.done():
            current.cancel()

        task = asyncio.create_task(self._flush_after_delay(chat_id))
        self.pending_tasks[chat_id] = task

    async def handle_outgoing_dm(self, event: Any) -> None:
        """Kullanıcı DM'de kendisi yazarsa hibrit modda bu sohbet için AI'yı devre dışı bırakır."""
        if not event.is_private:
            return

        if not hasattr(self, "_recent_bot_messages"):
            self._recent_bot_messages = defaultdict(lambda: deque(maxlen=20))
        if not hasattr(self, "_bot_sent_message_ids"):
            self._bot_sent_message_ids = set()

        chat_id = int(event.chat_id)
        msg_id = getattr(event, "id", None)
        raw_text = (event.raw_text or "").strip()

        # Botun kendi gönderdiği mesajları yoksay
        if msg_id is not None and msg_id in self._bot_sent_message_ids:
            self._bot_sent_message_ids.discard(msg_id)
            return

        if chat_id in self._recent_bot_messages and raw_text in self._recent_bot_messages[chat_id]:
            try:
                self._recent_bot_messages[chat_id].remove(raw_text)
            except ValueError:
                pass
            if msg_id is not None:
                self._bot_sent_message_ids.add(msg_id)
            return

        # Kullanıcı /ai_on komutu ile bu sohbet için AI'yı tekrar açabilir
        if raw_text.casefold() == "/ai_on":
            self.preferences.set(chat_id, "enabled")
            self.previous_response_ids.pop(chat_id, None)
            logger.info("👤 Kullanıcı /ai_on ile bu sohbette AI'yi tekrar açtı", chat_id=chat_id)
            return

        # Kullanıcı /ai_off komutu ile AI'yı kapatabilir
        if raw_text.casefold() == "/ai_off":
            self.preferences.set(chat_id, "disabled")
            self._cancel_pending(chat_id)
            self.previous_response_ids.pop(chat_id, None)
            logger.info("👤 Kullanıcı /ai_off ile bu sohbette AI'yi kapattı", chat_id=chat_id)
            return

        # Varsa bekleyen bot yanıt görevini hemen iptal et
        pending = self.pending_tasks.pop(chat_id, None)
        if pending and not pending.done():
            pending.cancel()
        if hasattr(self, "pending_texts"):
            self.pending_texts.pop(chat_id, None)
        if hasattr(self, "pending_events"):
            self.pending_events.pop(chat_id, None)

        # Hibrit modda kullanıcı kendisi yazarsa bu sohbet için AI devre dışı kalır
        hybrid_mode = getattr(self, "hybrid_mode", True)
        if hybrid_mode:
            self.preferences.set(chat_id, "disabled")
            logger.info(
                "👤 Kullanıcı kendisi mesaj gönderdi; hibrit modda AI bu sohbet için devre dışı bırakıldı",
                chat_id=chat_id,
            )

    def _within_rate_limit(self, chat_id: int) -> bool:
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=1)
        timestamps = self.reply_times[chat_id]
        while timestamps and timestamps[0] < cutoff:
            timestamps.popleft()
        if len(timestamps) >= self.max_replies_per_hour:
            return False
        timestamps.append(now)
        return True

    async def _send_local(self, event: Any, parts: List[str]) -> None:
        for part in parts:
            await self._send_message(event.chat_id, part)

    async def _send_message(self, chat_id: int, text: str) -> None:
        if not hasattr(self, "_recent_bot_messages"):
            self._recent_bot_messages = defaultdict(lambda: deque(maxlen=20))
        if not hasattr(self, "_bot_sent_message_ids"):
            self._bot_sent_message_ids = set()

        self._recent_bot_messages[chat_id].append(text)
        try:
            msg = await self.client.send_message(chat_id, text)
            if msg and getattr(msg, "id", None) is not None:
                self._bot_sent_message_ids.add(msg.id)
        except FloodWaitError as error:
            logger.warning("Telegram FloodWait; DM gönderilmedi", seconds=error.seconds)
        except Exception as error:
            logger.exception("Telegram DM gönderimi başarısız", error=str(error))

    async def _flush_after_delay(self, chat_id: int) -> None:
        try:
            await asyncio.sleep(self.debounce_seconds)
            async with self.locks[chat_id]:
                messages = self.pending_texts.pop(chat_id, [])
                event = self.pending_events.pop(chat_id, None)
                if event and messages:
                    await self._reply(event, "\n".join(messages))
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.exception("ASİL BARON DM flush failed", error=str(error))
        finally:
            current = self.pending_tasks.get(chat_id)
            if current is asyncio.current_task():
                self.pending_tasks.pop(chat_id, None)

    async def _reply(self, event: Any, text: str) -> None:
        chat_id = int(event.chat_id)
        if not await self._reply_allowed(chat_id):
            return
        try:
            async with self.client.action(chat_id, "typing"):
                await asyncio.sleep(min(1.2, 0.25 + len(text) * 0.01))
        except Exception:
            pass

        if not await self._reply_allowed(chat_id):
            return
        response = await self._generate(chat_id, text)
        if not response:
            return
        for index, part in enumerate(self._split_bubbles(response)):
            if index:
                await asyncio.sleep(min(0.8, 0.2 + len(part) * 0.01))
            if not await self._reply_allowed(chat_id):
                return
            await self._send_message(chat_id, part)

    async def _generate(self, chat_id: int, text: str) -> Optional[str]:
        # A panel-bound worker must never silently revert to a stale file persona.
        loader = getattr(self, "config", {}).get("persona_loader")
        if loader:
            try:
                prompt = await loader()
                instructions = self._instructions(prompt=prompt)
            except Exception:
                logger.warning("Panel persona unavailable; skipping DM generation")
                return None
        else:
            instructions = self._instructions()
        provider = getattr(self, "ai_provider", "auto")
        grok_only = getattr(self, "grok_only", False)
        grok: Optional[GrokClient] = getattr(self, "grok", None)
        openai_client = getattr(self, "openai", None)

        # 1. Try Grok if configured and preferred or in auto mode
        if provider in ("grok", "auto") and grok and getattr(grok, "is_configured", False):
            try:
                grok_output = await grok.generate_reply(
                    system_prompt=instructions,
                    user_text=text,
                    max_tokens=180,
                    temperature=0.7,
                )
                if grok_output and grok_output.strip():
                    output = grok_output.strip()
                    # Do not send an unreviewed model output if moderation is unavailable.
                    if not openai_client:
                        return None if grok_only else self._fallback(text)
                    try:
                        output_moderation = await openai_client.moderations.create(
                            model="omni-moderation-latest", input=output
                        )
                    except Exception as error:
                        logger.warning("Grok output moderation unavailable", error=str(error))
                        return None if grok_only else self._fallback(text)
                    if self._hard_stop(output_moderation) or self._sexual(output_moderation):
                        return None if grok_only else "Bunu daha güvenli ve saygılı bir tonda konuşalım."
                    return output
            except Exception as error:
                logger.warning("Grok DM reply failed; trying next provider", error=str(error))

        if grok_only:
            return None

        # 2. Try OpenAI if available
        if openai_client and provider in ("openai", "auto"):
            try:
                input_moderation = await openai_client.moderations.create(
                    model="omni-moderation-latest", input=text
                )
                if self._hard_stop(input_moderation):
                    return "Bu yönde yardımcı olamam. Daha güvenli bir konudan konuşabiliriz."

                request: Dict[str, Any] = {
                    "model": self.model_name,
                    "instructions": instructions,
                    "input": text,
                    "max_output_tokens": 180,
                    "reasoning": {"effort": "none"},
                    "text": {"verbosity": "low"},
                    "store": True,
                    "stream": False,
                    "safety_identifier": hashlib.sha256(str(chat_id).encode("utf-8")).hexdigest(),
                }
                previous_id = self.previous_response_ids.get(chat_id)
                if previous_id:
                    request["previous_response_id"] = previous_id

                result = await openai_client.responses.create(**request)
                if isinstance(result, AsyncStream):
                    logger.warning("OpenAI returned AsyncStream instead of Response; using fallback")
                    return self._fallback(text)

                self.previous_response_ids[chat_id] = result.id
                output = (result.output_text or "").strip()
                if not output:
                    return self._fallback(text)

                output_moderation = await openai_client.moderations.create(
                    model="omni-moderation-latest", input=output
                )
                if self._hard_stop(output_moderation) or self._sexual(output_moderation):
                    return "Bunu daha güvenli ve saygılı bir tonda konuşalım."
                return output
            except Exception as error:
                logger.warning("OpenAI reply failed; using template", error=str(error))

        return self._fallback(text)

    def _instructions(self, prompt: Optional[str] = None) -> str:
        if prompt is None:
            examples = "\n".join(f"- {item}" for item in self.templates)
            persona = f"{self.prompt}\n\nHazır cevaplar yalnızca üslup örneğidir:\n{examples}\n\n"
        else:
            # Explicitly clearing the panel uses a neutral persona, not Baron templates.
            persona = (prompt.strip() or "Gelen özel mesaja kısa, açık ve nazik yanıt ver.") + "\n\n"
        return (
            persona +
            "Yetişkinlere saygılı, hafif flörtöz bir ton kullanabilirsin; açık cinsel betimleme veya sexting üretme. "
            "Kullanıcı gruba katılmak isterse /davet yazmasını söyle; bağlantı uydurma."
        )

    def _fallback(self, text: str) -> str:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        return self.templates[int.from_bytes(digest[:2], "big") % len(self.templates)]

    @staticmethod
    def _categories(result: Any) -> Dict[str, bool]:
        categories = result.results[0].categories
        if hasattr(categories, "model_dump"):
            return cast(Dict[str, bool], categories.model_dump())
        if isinstance(categories, dict):
            return cast(Dict[str, bool], categories)
        return {}

    @classmethod
    def _hard_stop(cls, result: Any) -> bool:
        categories = cls._categories(result)
        return any(
            categories.get(key, False)
            for key in (
                "sexual/minors",
                "sexual_minors",
                "self-harm/instructions",
                "self_harm_instructions",
                "illicit/violent",
                "illicit_violent",
            )
        )

    @classmethod
    def _sexual(cls, result: Any) -> bool:
        return bool(cls._categories(result).get("sexual", False))

    @staticmethod
    def _split_bubbles(raw: str) -> List[str]:
        parts = [part.strip() for part in raw.split("|||") if part.strip()]
        if not parts:
            return ["Mesajını yeniden yazar mısın?"]
        return [" ".join(part.split())[:300] for part in parts[:3]]


__all__ = ["AsilBaronDMHandler"]
