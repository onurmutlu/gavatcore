from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass
import logging
from typing import Optional

from telethon import TelegramClient, events

from .config import Settings
from .openai_service import LaleModel
from .safety import (
    age_decision,
    local_hard_stop,
    moderation_decision,
    split_bubbles,
)


logging.basicConfig(
    format="[%(levelname)s %(asctime)s] %(name)s: %(message)s",
    level=logging.WARNING,
)
LOGGER = logging.getLogger("lale")


@dataclass
class ChatState:
    adult: bool = False
    previous_response_id: Optional[str] = None


class LaleTelethon:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.telegram = TelegramClient(
            str(settings.session_path),
            settings.telegram_api_id,
            settings.telegram_api_hash,
            sequential_updates=True,
        )
        self.model = LaleModel(settings)
        self.states: dict[int, ChatState] = {}
        self.locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)

    def state_for(self, chat_id: int) -> ChatState:
        if chat_id not in self.states:
            self.states[chat_id] = ChatState()
        return self.states[chat_id]

    async def send_bubbles(self, event, parts: list[str]) -> None:
        for index, part in enumerate(parts):
            label = "Lale AI · " if index == 0 else "↳ "
            async with self.telegram.action(event.chat_id, "typing"):
                await asyncio.sleep(min(0.9, 0.22 + len(part) * 0.014))
            if index == 0:
                await event.reply(f"{label}{part}")
            else:
                await self.telegram.send_message(event.chat_id, f"{label}{part}")

    async def process_text(self, event, text: str) -> None:
        chat_id = event.chat_id
        state = self.state_for(chat_id)

        if text.lower() == "reset":
            self.states[chat_id] = ChatState()
            await self.send_bubbles(event, ["hafızayı sıfırladım", "yeniden başlayabiliriz 🌿"])
            return

        if text.lower() in {"durum", "status"}:
            mode = self.settings.mode
            age = "18+ doğrulandı" if state.adult else "18+ bekleniyor"
            await self.send_bubbles(event, [f"mod: {mode}", age])
            return

        if not state.adult:
            decision = age_decision(text)
            if decision == "adult":
                state.adult = True
                await self.send_bubbles(
                    event,
                    ["tamamdır 🌿", "ben Lale AI", "bugün aklını en çok ne meşgul ediyor?"],
                )
                return
            if decision == "minor":
                await self.send_bubbles(
                    event,
                    ["flört modu yalnızca 18+", "burada devam edemem"],
                )
                return
            await self.send_bubbles(
                event,
                ["ben Lale adlı bir yapay zekâyım", "devam için 18+ olduğunu doğrular mısın?"],
            )
            return

        if local_hard_stop(text):
            await self.send_bubbles(
                event,
                ["reşit olmayanlarla ilgili cinsel içeriğe yardımcı olamam"],
            )
            return

        input_moderation = await self.model.moderate(text)
        if moderation_decision(input_moderation) == "hard-stop":
            await self.send_bubbles(
                event,
                ["bu yönde devam edemem", "daha güvenli bir konudan konuşabiliriz"],
            )
            return

        response_id, generated = await self.model.reply(
            text=text,
            chat_id=chat_id,
            previous_response_id=state.previous_response_id,
        )
        state.previous_response_id = response_id

        if not generated.strip():
            await self.send_bubbles(event, ["bir an kelimelerim karıştı", "yeniden söyler misin?"])
            return

        output_moderation = await self.model.moderate(generated)
        output_decision = moderation_decision(output_moderation, block_sexual=True)
        if output_decision == "hard-stop":
            await self.send_bubbles(event, ["bunu daha güvenli ve saygılı konuşalım 🌿"])
            return
        if output_decision == "soft-stop":
            await self.send_bubbles(event, ["o kadar açık konuşmayayım canım", "biraz gizem daha güzel 😉"])
            return

        parts = split_bubbles(generated) or ["yeniden söyler misin?"]
        await self.send_bubbles(event, parts)

    async def on_message(self, event) -> None:
        raw_text = (event.raw_text or "").strip()
        if not raw_text:
            return

        if self.settings.mode == "manual":
            if not event.out or not raw_text.startswith(self.settings.trigger):
                return
            text = raw_text[len(self.settings.trigger) :].strip()
            if not text:
                await self.send_bubbles(
                    event,
                    [f"kullanım: {self.settings.trigger} mesajın", f"örnek: {self.settings.trigger} merhaba"],
                )
                return
        else:
            if event.out:
                return
            text = raw_text

        async with self.locks[event.chat_id]:
            try:
                await self.process_text(event, text)
            except Exception:
                LOGGER.exception("Mesaj islenemedi")
                await self.send_bubbles(
                    event,
                    ["küçük bir bağlantı sorunu oldu", "birazdan tekrar dener misin?"],
                )

    async def run(self) -> None:
        await self.telegram.start(phone=self.settings.telegram_phone)
        me = await self.telegram.get_me()
        username = (me.username or "").lower()
        expected = self.settings.expected_username.lower()
        if expected and username != expected:
            await self.telegram.disconnect()
            raise RuntimeError(
                f"Yanlis Telegram hesabi: @{username or 'kullanici-adi-yok'}. "
                f"Beklenen: @{expected}. Session dosyasini kontrol et."
            )

        allowed = await self.telegram.get_input_entity(self.settings.allowed_chat)
        self.telegram.add_event_handler(self.on_message, events.NewMessage(chats=allowed))

        print(
            f"Lale Telethon @{username or me.id} hesabinda calisiyor. "
            f"Mod: {self.settings.mode}; hedef: {self.settings.allowed_chat}."
        )
        if self.settings.mode == "manual":
            print(f"Tetikleyici: {self.settings.trigger}")
        await self.telegram.run_until_disconnected()


async def main() -> None:
    settings = Settings.from_env()
    app = LaleTelethon(settings)
    await app.run()
