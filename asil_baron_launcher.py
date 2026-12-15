#!/usr/bin/env python3
"""Launch the ASİL BARON Telethon session with an explicit terminal console."""

import argparse
import asyncio
from datetime import datetime
import getpass
import logging
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, cast

# Telethon iç güncellemelerini ve bağlantı INFO loglarını sessize al (sadece önemli uyarı ve hatalar)
for logger_name in (
    "telethon",
    "telethon.client.updates",
    "telethon.network.mtprotosender",
    "telethon.network.connection",
):
    logging.getLogger(logger_name).setLevel(logging.WARNING)

from telethon import events
from telethon.errors import (
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    SessionPasswordNeededError,
)

from userbot_session import UserbotSession
from services.telegram.asil_baron.announcements import ApprovedAnnouncementService
from services.telegram.asil_baron.groups import (
    discover_joined_groups,
    parse_csv,
    resolve_group_identifiers,
    sync_group_environment,
    unique_groups,
)
from utils.config_manager import ConfigManager
from utils.health_monitor import HealthMonitor


def build_config(config: ConfigManager):
    return {
        "username": "SiyahKare",
        "expected_username": config.get("ASILBARON_EXPECTED_USERNAME", "SiyahKare"),
        "phone": config.get("ASILBARON_PHONE", ""),
        "session_path": config.get("ASILBARON_SESSION_PATH", "sessions/asilbaron.session"),
        "persona_file": "data/personas/asil_baron.json",
        "role": "inbound_dm_ai",
        "handlers": ["asil_baron_dm_handler", "asil_baron_group_handler"],
        "gpt_enabled": True,
        "reply_mode": "hybrid",
        "auto_reply": config.get("ASILBARON_DM_ENABLED", True),
        "group_reply_enabled": config.get("ASILBARON_GROUP_REPLY_ENABLED", True),
        "ai_provider": config.get("ASILBARON_AI_PROVIDER", "auto"),
        "require_opt_in": config.get("ASILBARON_DM_REQUIRE_OPT_IN", False),
        "hybrid_mode": config.get("ASILBARON_HYBRID_MODE", True),
        "scheduler_enabled": False,
    }


def print_banner() -> None:
    print("\n" + "=" * 58)
    print("  ASİL BARON · TELEGRAM USERBOT KONSOLU")
    print("=" * 58)


def message_preview(event: Any, limit: int = 180) -> str:
    text = " ".join((getattr(event, "raw_text", "") or "").split())
    if not text:
        text = "[medya/dosya]"
    return text if len(text) <= limit else text[: limit - 1] + "…"


async def verify_account(client: Any, config: Dict[str, Any]) -> Any:
    me = await client.get_me()
    actual = (getattr(me, "username", None) or "").lower()
    expected = (config.get("expected_username") or "").lstrip("@").lower()
    if expected and actual != expected:
        raise RuntimeError(
            f"Session hesabı uyuşmuyor: beklenen @{expected}, bulunan @{actual or 'yok'}"
        )
    return me


async def authorize_interactively(
    client: Any,
    phone: str,
    input_func: Callable[[str], str] = input,
    password_func: Callable[[str], str] = getpass.getpass,
) -> None:
    """Authorize without ever printing or persisting the code/password."""
    if await client.is_user_authorized():
        print("[GİRİŞ] Kayıtlı Telegram oturumu bulundu.")
        return
    if not phone:
        raise RuntimeError("ASILBARON_PHONE ayarlı değil.")

    print("[GİRİŞ 1/2] Telegram doğrulama kodu isteniyor…")
    sent = await client.send_code_request(phone)
    for attempt in range(3):
        code = input_func("[GİRİŞ 1/2] Telegram kodu: ").strip().replace(" ", "")
        if not code:
            print("Kod boş olamaz.")
            continue
        try:
            await client.sign_in(
                phone=phone,
                code=code,
                phone_code_hash=getattr(sent, "phone_code_hash", None),
            )
            print("[GİRİŞ] Kod doğrulandı.")
            return
        except SessionPasswordNeededError:
            print("[GİRİŞ] Kod doğrulandı; hesapta 2FA etkin.")
            break
        except PhoneCodeInvalidError:
            print(f"Kod geçersiz. Kalan deneme: {2 - attempt}")
        except PhoneCodeExpiredError as error:
            raise RuntimeError("Telegram kodunun süresi doldu; programı yeniden başlat.") from error
    else:
        raise RuntimeError("Telegram kodu üç kez doğrulanamadı.")

    for attempt in range(3):
        password = password_func("[GİRİŞ 2/2] Telegram 2FA parolası: ")
        try:
            await client.sign_in(password=password)
            print("[GİRİŞ] 2FA doğrulandı.")
            return
        except PasswordHashInvalidError:
            print(f"2FA parolası yanlış. Kalan deneme: {2 - attempt}")
    raise RuntimeError("2FA parolası üç kez doğrulanamadı.")


async def list_joined_groups(client: Any) -> List[Dict[str, Any]]:
    discovered = await discover_joined_groups(client)
    groups = [
        {"title": group.title, "id": group.id, "username": group.username or None}
        for group in discovered
    ]

    print("\n" + "-" * 58)
    print(f"ÜYE OLUNAN GRUPLAR · {len(groups)} adet")
    print("-" * 58)
    if not groups:
        print("Grup bulunamadı.")
    for index, group in enumerate(groups, start=1):
        username = f" · @{group['username']}" if group["username"] else ""
        print(f"{index:>3}. {group['title']} · ID {group['id']}{username}")
    return groups


async def sync_groups_to_env(client: Any, env_path: Path) -> Dict[str, List[Any]]:
    groups = await discover_joined_groups(client)
    source_patterns = parse_csv(os.getenv("ARAYIS_SOURCE_PATTERNS", "arayış,arayis"))
    invite_patterns = parse_csv(os.getenv("INVITE_DESTINATION_PATTERNS", "arayisvips,onlyvips"))
    invite_identifiers = parse_csv(os.getenv("INVITE_DESTINATION_IDENTIFIERS", ""))
    resolved_destinations = []
    for identifier in invite_identifiers:
        try:
            resolved_destinations.extend(await resolve_group_identifiers(client, [identifier]))
        except Exception as error:
            print(f"[ENV UYARI] Davet hedefi çözülemedi ({identifier}): {error}")
    result = sync_group_environment(
        env_path=env_path,
        groups=unique_groups([*groups, *resolved_destinations]),
        source_patterns=source_patterns,
        invite_patterns=invite_patterns,
    )
    print(f"[ENV] {len(result['sources'])} ARAYIŞ grup ID'si yazıldı.")
    print(f"[ENV] {len(result['destinations'])} davet hedefi ID'si yazıldı.")
    print(f"[ENV] {len(result['administered'])} yönetilen grup ID'si yazıldı.")
    print("[ENV] Keşfedilen gruplar duyuru için otomatik onaylanmadı.")
    return result


def register_sent_message_console(client: Any) -> None:
    @client.on(events.NewMessage(outgoing=True))
    async def show_sent_message(event):
        try:
            chat = await event.get_chat()
            title = (
                getattr(chat, "title", None)
                or getattr(chat, "username", None)
                or getattr(chat, "first_name", None)
                or str(event.chat_id)
            )
            stamp = datetime.now().astimezone().strftime("%H:%M:%S")
            print(
                f"\n[GÖNDERİLDİ {stamp}] {title}: {message_preview(event)}",
                flush=True,
            )
        except Exception as error:
            print(
                f"\n[KONSOL UYARISI] Gönderilen mesaj gösterilemedi: {error}",
                flush=True,
            )


async def prepare_session(
    session: UserbotSession,
    config: Dict[str, Any],
    transient_session: bool = False,
    show_groups: bool = True,
) -> Any:
    await session.initialize(transient_session=transient_session)
    if not session.client:
        raise RuntimeError("Telegram client başlatılamadı.")
    await session.client.connect()
    await authorize_interactively(session.client, config.get("phone") or "")
    me = await verify_account(session.client, config)
    username = getattr(me, "username", None) or "kullanıcı adı yok"
    print(f"[HESAP] Doğrulandı: @{username}")
    if show_groups:
        await list_joined_groups(session.client)
    return me


async def verify_only(session: UserbotSession, config):
    await session.initialize(transient_session=True)
    if not session.client:
        raise RuntimeError("Telegram client başlatılamadı.")
    await session.client.connect()
    try:
        if not await session.client.is_user_authorized():
            raise RuntimeError("Session yetkilendirilmemiş; önce Telegram girişi gerekli.")
        me = await verify_account(session.client, config)
        actual = getattr(me, "username", None) or "kullanıcı adı yok"
        print(f"Session doğrulandı: @{actual}. DM handler açılmadı.")
        await list_joined_groups(session.client)
    finally:
        await session.disconnect()


async def login_only(session: UserbotSession, config):
    try:
        await prepare_session(session, config)
        print("\n[GİRİŞ TAMAM] Session kaydedildi. DM handler açılmadı.")
    finally:
        await session.disconnect()
        session.release_process_lock()


async def main(
    verify: bool = False,
    login: bool = False,
    sync_groups: bool = False,
    with_lara: bool = False,
):
    print_banner()
    config_manager = ConfigManager()
    config_manager.validate_required()
    config = build_config(config_manager)
    session = UserbotSession(
        bot_name="asilbaron",
        config=config,
        health_monitor=HealthMonitor(),
    )
    if verify:
        await verify_only(session, config)
        return
    if login:
        await login_only(session, config)
        return
    if sync_groups:
        try:
            await prepare_session(session, config, transient_session=True, show_groups=False)
            await sync_groups_to_env(session.client, Path(__file__).resolve().parent / ".env")
        finally:
            await session.disconnect()
            session.release_process_lock()
        return

    lara_launcher = None
    if with_lara:
        print("\n[LARA] Yayıncı Lara (@yayincilaraniz) başlatılıyor…")
        try:
            from launchers.lara_bot_launcher import LaraBotLauncher
            lara_launcher = LaraBotLauncher()
            if await lara_launcher.initialize():
                print("[LARA] ✅ Yayıncı Lara aktif ve dinlemede (@yayincilaraniz).")
            else:
                print("[LARA] ⚠️ Yayıncı Lara başlatılamadı; Baron tek başına devam ediyor.")
                lara_launcher = None
        except Exception as exc:
            print(f"[LARA] ⚠️ Hata: {exc}")
            lara_launcher = None

    announcements = None
    try:
        await prepare_session(session, config)
        register_sent_message_console(session.client)
        session._setup_handlers()
        session.is_running = True
        announcements = ApprovedAnnouncementService(session.client)
        announcements.start()
        print("\n[CANLI] DM yanıtlayıcısı çalışıyor.")
        print("[CANLI] Grup sohbet ve mention yanıtlayıcısı (Grok/AI) çalışıyor.")
        print("[CANLI] Grup duyuruları yalnızca açık ve izin listesi doluysa çalışır.")
        print("[CANLI] Bundan sonra gönderilen mesajlar bu terminalde görünecek.")
        print("[CANLI] Durdurmak için Ctrl+C.\n")

        if lara_launcher and lara_launcher.client:
            print("[CANLI] Baron ve Yayıncı Lara eşzamanlı çalışıyor.\n")
            await asyncio.gather(
                cast(Any, session.client).run_until_disconnected(),
                cast(Any, lara_launcher.client).run_until_disconnected(),
                return_exceptions=True,
            )
        else:
            await cast(Any, session.client).run_until_disconnected()
    finally:
        if lara_launcher:
            try:
                await lara_launcher.cleanup()
            except Exception:
                pass
        if announcements:
            await announcements.stop()
        await session.disconnect()
        session.release_process_lock()
        session.is_running = False


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--verify-only",
        action="store_true",
        help="Session kimliğini kontrol et; DM handler başlatma.",
    )
    modes.add_argument(
        "--login-only",
        action="store_true",
        help="Etkileşimli Telegram girişi yap, grupları listele; DM handler başlatma.",
    )
    modes.add_argument(
        "--sync-groups",
        action="store_true",
        help="Telegram gruplarını tara ve keşfedilen ID'leri .env dosyasına yaz.",
    )
    parser.add_argument(
        "--with-lara",
        action="store_true",
        default=os.getenv("BARON_WITH_LARA", "").lower() in ("1", "true", "yes"),
        help="Baron ile birlikte Yayıncı Lara (@yayincilaraniz) botunu da başlat.",
    )
    arguments = parser.parse_args()
    try:
        asyncio.run(
            main(
                verify=arguments.verify_only,
                login=arguments.login_only,
                sync_groups=arguments.sync_groups,
                with_lara=arguments.with_lara,
            )
        )
    except RuntimeError as error:
        parser.exit(2, f"[HATA] {error}\n")
