#!/usr/bin/env python3
"""Baron — geriye dönük uyumluluk; final launcher'a yönlendirir."""

import json
import logging
import os
import runpy
import sys
from pathlib import Path
from typing import Any, cast

from telethon import TelegramClient, events

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
reconfigure = getattr(sys.stdout, "reconfigure", None)
if callable(reconfigure):
    try:
        reconfigure(line_buffering=True)
    except Exception:
        pass
# Telethon iç güncellemelerini ve bağlantı INFO loglarını sessize al (sadece önemli uyarı ve hatalar)
for logger_name in (
    "telethon",
    "telethon.client.updates",
    "telethon.network.mtprotosender",
    "telethon.network.connection",
):
    logging.getLogger(logger_name).setLevel(logging.WARNING)

from config import TELEGRAM_API_ID, TELEGRAM_API_HASH
from services.telegram.asil_baron.announcements import ApprovedAnnouncementService

PERSONA_FILE = "data/personas/baron.json"
DEFAULT_PHONE = "+905325566496"


class BaronSimpleLauncher:
    def __init__(self):
        self.client = None
        self.display_name = "Baron"
        self.username = "@siyahkare"
        self.phone = DEFAULT_PHONE
        self.services_menu = ""
        self.reply_messages = []
        self.gpt_enhanced = False

    def load_persona(self) -> None:
        if os.path.exists(PERSONA_FILE):
            with open(PERSONA_FILE, "r", encoding="utf-8") as f:
                persona = json.load(f)
            self.phone = persona.get("phone", DEFAULT_PHONE)
            self.display_name = persona.get("display_name", "Baron")
            self.username = persona.get("telegram_handle", "@siyahkare")
            self.services_menu = persona.get("services_menu", "")
            self.reply_messages = persona.get("reply_messages", [])
            self.gpt_enhanced = persona.get("gpt_enhanced", False)

    async def start(self):
        self.load_persona()
        print(f"👑 {self.display_name} ({self.username}) başlatılıyor...")

        clean_phone = self.phone.replace("+", "")
        session_path = f"sessions/_{clean_phone}"

        print(f"📱 Telefon: {self.phone}")
        print(f"👤 Kullanıcı Adı: {self.username}")
        print(f"💾 Session: {session_path}")

        self.client = TelegramClient(
            session_path,
            TELEGRAM_API_ID,
            TELEGRAM_API_HASH,
            device_model=f"{self.display_name} Bot",
            system_version="GAVATCore v2.1",
        )

        login_code = os.getenv("TELEGRAM_LOGIN_CODE")
        twofa = os.getenv("TELEGRAM_2FA_PASSWORD")

        print("🔄 Telegram bağlantısı kuruluyor...")
        await self.client.connect()

        if not await self.client.is_user_authorized():
            print(f"⚠️ {self.display_name} ({self.phone}) henüz yetkilendirilmemiş.")
            print(f"📨 Doğrulama kodu {self.phone} numarasına/Telegram uygulamasına gönderiliyor...")
            await cast(Any, self.client.start)(
                phone=self.phone,
                code_callback=lambda: login_code or input("🔢 Telegram doğrulama kodunu girin: "),
                password=twofa if twofa else lambda: __import__("getpass").getpass(
                    "🔐 İki adımlı doğrulama (2FA) şifrenizi girin: "
                ),
            )
        else:
            print("🔑 Kayıtlı oturum doğrulandı.")

        me: Any = await self.client.get_me()
        print("=" * 50)
        print(f"✅ {self.display_name} başarıyla bağlandı!")
        print(f"👤 Username: @{getattr(me, 'username', None) or '—'}")
        print(f"🆔 User ID: {getattr(me, 'id', '—')}")
        print(f"📝 İsim: {getattr(me, 'first_name', '')} {getattr(me, 'last_name', '') or ''}".strip())
        print(f"📞 Telefon: {getattr(me, 'phone', None) or self.phone}")
        print("=" * 50)

        @self.client.on(events.NewMessage(incoming=True))
        async def handler(event):
            if event.is_private:
                sender = await event.get_sender()
                if sender and not getattr(sender, "bot", False):
                    sender_name = getattr(sender, "first_name", "Kullanıcı")
                    text = event.raw_text.strip()
                    print(f"💬 [DM] {sender_name} (@{getattr(sender, 'username', '—')}): {text}")

                    # Menü veya başlangıç komutları
                    if text.lower() in ["/start", "/menu", "/vip", "/yardim", "menu", "vip"]:
                        if self.services_menu:
                            await event.reply(self.services_menu)
                            print(f"📤 [DM Yanıtı] {self.display_name} -> {sender_name}: Menü gönderildi.")

        announcements = ApprovedAnnouncementService(self.client)
        announcements.start()

        print(f"🔥 {self.display_name} hazır — Telegram üzerinden mesajları dinliyor ve duyuruları yönetiyor!")
        try:
            await cast(Any, self.client).run_until_disconnected()
        finally:
            if announcements:
                await announcements.stop()

if __name__ == "__main__":
    target = Path(__file__).resolve().parent / "baron_bot_launcher.py"
    sys.argv[0] = str(target)
    if len(sys.argv) == 1:
        sys.argv.append("menu")
    runpy.run_path(str(target), run_name="__main__")
