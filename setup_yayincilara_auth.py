#!/usr/bin/env python3
"""
🔐 Interactive Telegram Authentication for Yayıncı Lara (@yayincilaraniz)
========================================================================

Bu betik Yayıncı Lara user botunun (+15157448533) ilk Telegram oturumunu (session)
oluşturur ve profilleri (@yayincilaraniz) günceller.

Kullanım:
    python setup_yayincilara_auth.py
"""

import os
import sys
from pathlib import Path

# Auto-switch to workspace .venv if current interpreter lacks telethon
ROOT_DIR = Path(__file__).parent.resolve()
venv_python = ROOT_DIR / ".venv" / "bin" / "python"
if venv_python.exists() and sys.executable != str(venv_python):
    try:
        import telethon  # noqa: F401
    except ImportError:
        os.execv(str(venv_python), [str(venv_python)] + sys.argv)

import asyncio
import getpass
import json
import shutil
from typing import Any

from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.errors import (
    FloodWaitError,
    PhoneCodeInvalidError,
    PhoneNumberInvalidError,
    SessionPasswordNeededError,
)

# Root directory setup
ROOT_DIR = Path(__file__).parent.resolve()
sys.path.insert(0, str(ROOT_DIR))

load_dotenv(ROOT_DIR / ".env")

try:
    from core.theme_config import (
        print_banner,
        print_error,
        print_info_row,
        print_success,
        print_warning,
    )
except ImportError:

    def print_banner(
        title: str,
        subtitle: str = "",
        icon: str = "🚀",
        width: int = 60,
        theme_name: str = "violet",
    ) -> None:
        print(f"\n{icon} {title}\n" + "=" * 50)

    def print_info_row(label: str, value: Any, icon: str = "•") -> None:
        print(f"{icon} {label}: {value}")

    def print_success(message: str) -> None:
        print(f"✅ {message}")

    def print_warning(message: str) -> None:
        print(f"⚠️ {message}")

    def print_error(message: str) -> None:
        print(f"❌ {message}")


API_ID_STR = os.getenv("TELEGRAM_API_ID", "22526488")
API_HASH = os.getenv("TELEGRAM_API_HASH", "69924629dedc1034559fb4527238212a")
API_ID = int(API_ID_STR)

PHONE = os.getenv("YAYINCILARA_PHONE", "+15157448533")
CLEAN_PHONE = PHONE.replace("+", "").replace(" ", "").replace("-", "")
TARGET_USERNAME = os.getenv("YAYINCILARA_USERNAME", "yayincilaraniz").lstrip("@")

SESSION_DIR = ROOT_DIR / "sessions"
SESSION_DIR.mkdir(parents=True, exist_ok=True)
MAIN_SESSION_PATH = SESSION_DIR / f"_{CLEAN_PHONE}"
ALIAS_SESSION_PATH = SESSION_DIR / f"{TARGET_USERNAME}"


def update_persona_files(user_id: int, username: str, first_name: str, last_name: str = "") -> None:
    """Persona ve profil JSON dosyalarını günceller"""
    files_to_update = [
        ROOT_DIR / "data/personas/yayincilara.json",
        ROOT_DIR / "data/personas/yayincilaraniz.json",
        ROOT_DIR / "data/profiles/baron.json",
        ROOT_DIR / "data/profiles/yayincilaraniz.json",
    ]

    for fpath in files_to_update:
        if fpath.exists():
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    data = json.load(f)

                data["user_id"] = user_id
                data["username"] = username or TARGET_USERNAME
                data["telegram_handle"] = f"@{username or TARGET_USERNAME}"
                data["telegram_username"] = username or TARGET_USERNAME
                data["phone"] = PHONE
                if first_name:
                    data["telegram_first_name"] = first_name
                if last_name:
                    data["telegram_last_name"] = last_name

                with open(fpath, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2, ensure_ascii=False)
                print_success(f"Güncellendi: {fpath.name}")
            except Exception as e:
                print_warning(f"{fpath.name} güncellenirken hata: {e}")


async def authenticate_lara() -> bool:
    print_banner(
        title="YAYINCI LARA (@yayincilaraniz) TELEGRAM KURULUMU",
        subtitle="Userbot Telethon Oturum ve Profil Senkronizasyonu",
        icon="💋",
    )
    print_info_row("Telefon Numarası", PHONE, icon="📱")
    print_info_row("Hedef Kullanıcı Adı", f"@{TARGET_USERNAME}", icon="👤")
    print_info_row("Oturum Dosyası", f"{MAIN_SESSION_PATH}.session", icon="💾")
    print()

    client = TelegramClient(
        str(MAIN_SESSION_PATH),
        API_ID,
        API_HASH,
        device_model="Yayıncı Lara Bot",
        system_version="GAVATCore v2.1",
        app_version="2.1.0",
        lang_code="tr",
        system_lang_code="tr",
    )

    try:
        print_info_row("Durum", "Telegram sunucularına bağlanılıyor...", icon="🔄")
        await client.connect()

        if await client.is_user_authorized():
            print_success("Oturum zaten aktif ve yetkilendirilmiş!")
        else:
            print_info_row(
                "Doğrulama", f"{PHONE} numarasına doğrulama kodu gönderiliyor...", icon="📞"
            )
            try:
                await client.send_code_request(PHONE)
                print_success(f"Doğrulama kodu {PHONE} numarasına iletildi.")
                print_info_row(
                    "İpucu", "Telegram uygulaması bildirimini veya SMS'i kontrol edin.", icon="💡"
                )
            except FloodWaitError as e:
                print_error(f"Telegram FloodWait kısıtı uyguladı: {e.seconds} saniye bekleyin.")
                return False
            except PhoneNumberInvalidError:
                print_error(f"Telefon numarası geçersiz: {PHONE}")
                return False
            except Exception as e:
                print_error(f"Kod gönderilirken hata oluştu: {e}")
                return False

            code = input(f"\n🔢 {PHONE} için gelen kodu girin: ").strip()
            try:
                await client.sign_in(PHONE, code)
            except SessionPasswordNeededError:
                pw = getpass.getpass("🔒 İki Adımlı Doğrulama (2FA) şifresini girin: ").strip()
                await client.sign_in(password=pw)
            except PhoneCodeInvalidError:
                print_error("Girilen kod hatalı!")
                return False

        if await client.is_user_authorized():
            me = await client.get_me()
            print()
            print_success("Giriş Başarılı!")
            print_info_row("User ID", me.id, icon="🆔")
            print_info_row("İsim", f"{me.first_name} {me.last_name or ''}".strip(), icon="👤")
            print_info_row("Username", f"@{me.username or 'YOK'}", icon="🏷️")
            print_info_row("Telefon", f"+{me.phone}", icon="📞")

            # Alias session dosyası kopyalama
            session_file = MAIN_SESSION_PATH.with_suffix(".session")
            alias_file = ALIAS_SESSION_PATH.with_suffix(".session")
            if session_file.exists():
                try:
                    shutil.copyfile(session_file, alias_file)
                    print_success(f"Session kopyası oluşturuldu: {alias_file.name}")
                except Exception as e:
                    print_warning(f"Alias kopyalanırken hata: {e}")

            # Persona ve profil dosyalarını güncelle
            update_persona_files(
                user_id=me.id,
                username=me.username or TARGET_USERNAME,
                first_name=me.first_name or "YayınCı-Lara",
                last_name=me.last_name or "🦋",
            )

            print()
            print_banner(title="KURULUM TAMAMLANDI!", icon="🚀")
            print("Artık Yayıncı Lara botunu şu komutla çalıştırabilirsiniz:")
            print("   python launchers/lara_bot_launcher.py\n")
            return True
        else:
            print_error("Yetkilendirme tamamlanamadı.")
            return False

    except Exception as e:
        print_error(f"Beklenmeyen hata: {e}")
        return False
    finally:
        await client.disconnect()


if __name__ == "__main__":
    try:
        success = asyncio.run(authenticate_lara())
        sys.exit(0 if success else 1)
    except KeyboardInterrupt:
        print("\n⏹️ İşlem kullanıcı tarafından iptal edildi.")
        sys.exit(130)
