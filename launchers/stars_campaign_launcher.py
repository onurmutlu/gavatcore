#!/usr/bin/env python3
"""
Launchers / Stars Campaign Launcher
Direct standalone launcher for the Telegram Stars Migration Campaign.

- Broadcasts exact Turkish Stars mandate message to Turkish groups.
- Broadcasts exact English Stars mandate message to English/International groups.
- Discovers group & channel creators/admins and sends them the pitch via DM.
- Full SQLite persistence, deduplication, and safe rate limiting.
"""

import argparse
import asyncio
import logging
import random
import sys
from pathlib import Path

# Add project root to path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from config import TELEGRAM_API_ID, TELEGRAM_API_HASH
from launchers.global_launcher import BotRegistry
from services.telegram.stars_migration_campaign import (
    STARS_CAMPAIGN_TR,
    STARS_CAMPAIGN_EN,
    detect_language,
    get_campaign_message,
    get_outreach_stats,
    harvest_group_admins,
    is_already_contacted,
    record_outreach,
    send_stars_admin_dm,
    send_stars_group_broadcast,
    init_db,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("gavatcore.stars_launcher")


async def run_stars_campaign(
    bot_keys: list[str],
    broadcast_groups: bool = True,
    outreach_admins: bool = True,
    dry_run: bool = False,
    max_dms_per_bot: int = 25,
) -> None:
    init_db()
    registry = BotRegistry()

    print("\n" + "=" * 80)
    print("⭐ TELEGRAM STARS GÖÇ KAMPANYASI BAŞLATILIYOR ⭐")
    print("=" * 80)
    print("📢 Türkçe Gruplar & Adminler:")
    print(f"   \"{STARS_CAMPAIGN_TR[:90]}...\"\n")
    print("📢 İngilizce Gruplar & Adminler:")
    print(f"   \"{STARS_CAMPAIGN_EN[:90]}...\"\n")
    print(f"⚙️ Ayarlar: Grup Yayını={broadcast_groups}, Admin DM={outreach_admins}, DryRun={dry_run}")
    print(f"🔒 Bot Başına Güvenli Günlük DM Kotası: {max_dms_per_bot}")
    print("=" * 80 + "\n")

    clients = []
    try:
        for key in bot_keys:
            bot_info = registry.get(key)
            if not bot_info:
                print(f"⚠️ Bot bulunamadı: {key}")
                continue

            session_file = bot_info.session_path
            if not session_file or not session_file.exists():
                print(f"⚠️ Session dosyası yok: {key} ({session_file})")
                continue

            from telethon import TelegramClient

            client = TelegramClient(str(session_file), TELEGRAM_API_ID, TELEGRAM_API_HASH)
            await client.connect()

            if not await client.is_user_authorized():
                print(f"⚠️ Bot oturumu yetkisiz/oturum kapalı: {key}")
                await client.disconnect()
                continue

            me = await client.get_me()
            print(f"✅ Bot bağlandı: {bot_info.display_name} (@{me.username}) [ID: {me.id}]")
            clients.append({"key": key, "info": bot_info, "client": client, "me": me, "dm_count": 0})

        if not clients:
            print("❌ Aktif ve yetkili bot bulunamadı. Lütfen bot session'larını kontrol edin.")
            return

        # Toplu grup ve kanal taraması
        for bot_entry in clients:
            bot_key = bot_entry["key"]
            client = bot_entry["client"]
            display_name = bot_entry["info"].display_name

            print(f"\n🔍 [{display_name}] Gruplar ve Kanallar Taranıyor...")
            dialogs = await client.get_dialogs()
            target_dialogs = [
                d for d in dialogs 
                if (d.is_group or d.is_channel) and not getattr(d.entity, "broadcast", False)
            ]
            print(f"📊 [{display_name}] Toplam {len(target_dialogs)} grup/kanal tespit edildi.")

            # Karıştırarak doğal dağılım sağla
            random.shuffle(target_dialogs)

            for d in target_dialogs:
                chat_id = d.id
                chat_title = d.title or f"Chat {chat_id}"
                chat_username = getattr(d.entity, "username", "") or ""
                lang = detect_language(title=chat_title, username=chat_username)

                print(f"\n📌 Hedef: \"{chat_title}\" (ID: {chat_id}) | Dil: {lang.upper()}")

                # 1. Grup Yayını
                if broadcast_groups:
                    if is_already_contacted(chat_id, target_type="group", cooldown_hours=24):
                        print(f"  ℹ️ Grup zaten son 24 saat içinde bilgilendirildi -> Atlanıyor.")
                    elif dry_run:
                        print(f"  [DRY-RUN] Grup yayını simüle edildi ({lang.upper()}).")
                    else:
                        success, lang_used, status = await send_stars_group_broadcast(
                            client=client,
                            chat_id=chat_id,
                            chat_title=chat_title,
                            chat_username=chat_username,
                            bot_key=bot_key,
                        )
                        if success:
                            print(f"  📢 Grup yayını gönderildi ({lang_used.upper()})! ✅")
                        else:
                            print(f"  ⚠️ Grup yayını gönderilemedi: {status}")

                # 2. Grup/Kanal Sahipleri ve Adminleri Bul & DM Gönder
                if outreach_admins and bot_entry["dm_count"] < max_dms_per_bot:
                    try:
                        admins = await harvest_group_admins(client, d.entity)
                        print(f"  👥 Bulunan yönetici sayısı: {len(admins)}")

                        for admin in admins:
                            if bot_entry["dm_count"] >= max_dms_per_bot:
                                print(f"  🛑 [{display_name}] Günlük güvenli DM kotasına ulaşıldı ({max_dms_per_bot}).")
                                break

                            admin_id = admin["id"]
                            admin_user = admin.get("username")
                            admin_name = admin.get("name")

                            if is_already_contacted(admin_id, target_type="admin_dm", cooldown_hours=72):
                                continue

                            admin_lang = detect_language(
                                title=chat_title,
                                username=admin_user or "",
                                sample_texts=[admin_name or ""],
                            )

                            if dry_run:
                                print(f"    [DRY-RUN] DM -> @{admin_user or admin_id} ({admin_name}) [{admin_lang.upper()}]")
                                bot_entry["dm_count"] += 1
                            else:
                                success, dm_status = await send_stars_admin_dm(
                                    client=client,
                                    admin_info=admin,
                                    source_group_id=chat_id,
                                    source_group_title=chat_title,
                                    bot_key=bot_key,
                                    lang=admin_lang,
                                )
                                if success:
                                    bot_entry["dm_count"] += 1
                                    print(f"    📩 DM Gönderildi: @{admin_user or admin_id} ({admin_name}) [{admin_lang.upper()}] ({bot_entry['dm_count']}/{max_dms_per_bot}) ✅")
                                    # Güvenli bekleme: 25 - 40 saniye
                                    delay = random.uniform(25.0, 40.0)
                                    print(f"    ⏱️ Sonraki DM için {int(delay)}s güvenli soğutma...")
                                    await asyncio.sleep(delay)
                                elif dm_status == "peer_flood":
                                    print(f"    ⚠️ Telegram PeerFlood: Bu bot için DM gönderimi durduruldu.")
                                    break
                                else:
                                    print(f"    ℹ️ DM atlanıyor / engelli: {dm_status}")

                    except Exception as adm_err:
                        logger.debug("Admin harvest error for %s: %s", chat_title, adm_err)

                # Gruplar arası güvenli soğutma
                if broadcast_groups:
                    group_delay = random.uniform(60.0, 120.0)
                    print(f"⏱️ Sonraki grup yayını için {int(group_delay)}s bekleniyor...")
                    await asyncio.sleep(group_delay)

        # İstatistikleri yazdır
        stats = get_outreach_stats()
        print("\n" + "=" * 80)
        print("📊 STARS KAMPANYASI GÜNCEL İSTATİSTİKLERİ:")
        print(f" - Toplam Başarılı Gönderim: {stats['total_sent']}")
        print(f" - Grup Yayınları: {stats['group_broadcasts']}")
        print(f" - Admin / Kanal Sahibi DM'leri: {stats['admin_dms']}")
        print(f" - Dil Dağılımı: Türkçe={stats['language_distribution']['tr']}, İngilizce={stats['language_distribution']['en']}")
        print(f" - Atlanan / İzin Engeli: {stats['failures']}")
        print("=" * 80 + "\n")

    finally:
        for bot_entry in clients:
            try:
                await bot_entry["client"].disconnect()
            except Exception:
                pass


def main():
    parser = argparse.ArgumentParser(description="Telegram Stars Migration Campaign Launcher")
    parser.add_argument(
        "--bots",
        "-b",
        default="yayincilaraniz,gawatbaba",
        help="Çalıştırılacak botlar (virgülle ayrılmış, örn: yayincilaraniz,gawatbaba)",
    )
    parser.add_argument("--no-broadcast", action="store_true", help="Grup yayınını devre dışı bırak, sadece admin DM at")
    parser.add_argument("--no-dm", action="store_true", help="Admin DM'lerini devre dışı bırak, sadece grup yayını yap")
    parser.add_argument("--dry-run", action="store_true", help="Mesaj göndermeden simüle et")
    parser.add_argument("--max-dms", type=int, default=25, help="Bot başına maksimum günlük DM (varsayılan: 25)")

    args = parser.parse_args()
    bot_keys = [k.strip() for k in args.bots.split(",") if k.strip()]

    asyncio.run(
        run_stars_campaign(
            bot_keys=bot_keys,
            broadcast_groups=not args.no_broadcast,
            outreach_admins=not args.no_dm,
            dry_run=args.dry_run,
            max_dms_per_bot=args.max_dms,
        )
    )


if __name__ == "__main__":
    main()
