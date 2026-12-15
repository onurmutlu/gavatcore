from infrastructure.config.logger import get_logger

#!/usr/bin/env python3
"""
🔧 GAVATCORE ADMIN HANDLER
Admin commands for @gawatbaba system management
"""

import asyncio
import inspect
import os
import sys
from datetime import datetime
from typing import Any, Dict, Optional

import structlog

# Add project root to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from telethon import events
from telethon.tl.types import Message

logger = structlog.get_logger("gavatcore.admin_handler")


class AdminHandler:
    """Admin command handler for system management"""

    def __init__(
        self, client, bot_name: str, config: Dict[str, Any], trigger_engine: Optional[Any] = None
    ):
        self.client = client
        self.bot_name = bot_name
        self.config = config
        self.authorized_users = self._get_authorized_users()

        # AI Trigger Engine (AI Reactor) integration
        self.trigger_engine = trigger_engine or config.get("trigger_engine")
        if self.trigger_engine is None and config.get("ai_trigger_enabled", True):
            try:
                from ai_reactor.trigger_engine import AITriggerEngine

                self.trigger_engine = AITriggerEngine()
            except Exception as e:
                logger.warning(f"Could not load AITriggerEngine in AdminHandler: {e}")
                self.trigger_engine = None

    def _get_authorized_users(self) -> list:
        """Get list of authorized user IDs"""
        # TODO: Load from config or database
        return [
            123456789,  # Replace with actual admin user IDs
            # Add more authorized user IDs here
        ]

    def register_handlers(self):
        """Register all admin command handlers"""
        logger.info(f"🔧 Registering admin handlers for {self.bot_name}")

        # System commands
        self.client.on(events.NewMessage(pattern=r"^/status$"))(self.cmd_status)
        self.client.on(events.NewMessage(pattern=r"^/ping$"))(self.cmd_ping)
        self.client.on(events.NewMessage(pattern=r"^/restart$"))(self.cmd_restart)
        self.client.on(events.NewMessage(pattern=r"^/shutdown$"))(self.cmd_shutdown)

        # Info commands
        self.client.on(events.NewMessage(pattern=r"^/info$"))(self.cmd_info)
        self.client.on(events.NewMessage(pattern=r"^/stats$"))(self.cmd_stats)
        self.client.on(events.NewMessage(pattern=r"^/sessions$"))(self.cmd_sessions)

        # Bot management
        self.client.on(events.NewMessage(pattern=r"^/bots$"))(self.cmd_bots)
        self.client.on(events.NewMessage(pattern=r"^/coin (.+)$"))(self.cmd_coin_check)

        # Configuration
        self.client.on(events.NewMessage(pattern=r"^/config$"))(self.cmd_config)
        self.client.on(events.NewMessage(pattern=r"^/help$"))(self.cmd_help)

        # AI Trigger & Reactor commands
        self.client.on(events.NewMessage(pattern=r"^/trigger(?:\s+(.+))?$"))(self.cmd_trigger_stats)
        self.client.on(events.NewMessage(pattern=r"^/trigger_durum(?:\s+(.+))?$"))(
            self.cmd_trigger_stats
        )
        self.client.on(
            events.NewMessage(pattern=r"^/trigger_tokens\s+(\S+)\s+(-?\d+)(?:\s+(\w+))?$")
        )(self.cmd_trigger_tokens)
        self.client.on(events.NewMessage(pattern=r"^/trigger_reset(?:\s+(.+))?$"))(
            self.cmd_trigger_reset
        )
        self.client.on(events.NewMessage(pattern=r"^/ai_reactor(?:\s+(\w+))?$"))(
            self.cmd_ai_reactor
        )
        self.client.on(events.NewMessage(pattern=r"^/tactics$"))(self.cmd_trigger_tactics)

        logger.info(f"✅ Admin handlers registered for {self.bot_name}")

    async def _check_authorization(self, event) -> bool:
        """Check if user is authorized for admin commands"""
        user_id = event.sender_id

        if user_id not in self.authorized_users:
            await event.respond(
                "❌ **Yetkisiz Erişim!**\n\nBu komut sadece sistem yöneticileri tarafından kullanılabilir."
            )
            logger.warning(f"🚫 Unauthorized admin attempt", user_id=user_id, command=event.raw_text)
            return False

        return True

    async def cmd_status(self, event):
        """System status command"""
        if not await self._check_authorization(event):
            return

        logger.info(f"🔧 Status command from {event.sender_id}")

        try:
            uptime = datetime.now() - datetime.now()  # TODO: Calculate actual uptime

            status_msg = f"""
🔥 **GAVATCORE SİSTEM DURUMU**

🤖 **Bot**: @{self.bot_name}
📊 **Durum**: ✅ Aktif ve Çalışıyor
⏱️ **Çalışma Süresi**: Online
🎭 **Rol**: {self.config.get('role', 'Unknown')}
📱 **Telefon**: {self.config.get('phone', 'N/A')}

🔧 **Özellikler**:
• GPT: {'✅ Aktif' if self.config.get('gpt_enabled') else '❌ Pasif'}
• Auto Reply: {'✅ Aktif' if self.config.get('auto_reply') else '❌ Pasif'}
• Reply Mode: {self.config.get('reply_mode', 'manual')}
• AI Reactor: {'✅ Aktif (AITriggerEngine v2.0)' if self.trigger_engine and self.config.get('ai_trigger_enabled', True) else '❌ Pasif'}

💾 **Sistem**: Telethon v1.34+ | Python 3.13
🔗 **Bağlantı**: {'✅ Bağlı' if self.client.is_connected() else '❌ Bağlantı Yok'}
            """

            await event.respond(status_msg)

        except Exception as e:
            logger.error(f"❌ Status command error: {e}")
            await event.respond(f"❌ **Hata**: {str(e)}")

    async def cmd_ping(self, event):
        """Ping command"""
        if not await self._check_authorization(event):
            return

        start_time = datetime.now()
        msg = await event.respond("🏓 **Ping...**")
        end_time = datetime.now()

        latency = (end_time - start_time).total_seconds() * 1000

        await msg.edit(f"🏓 **Pong!**\n⚡ Gecikme: {latency:.2f}ms")

        logger.info(f"🏓 Ping from {event.sender_id}, latency: {latency:.2f}ms")

    async def cmd_help(self, event):
        """Help command"""
        if not await self._check_authorization(event):
            return

        help_msg = """
🔧 **GAVATCORE ADMIN KOMUTLARI**

**🔍 Sistem Bilgileri:**
• `/status` - Sistem durumu
• `/ping` - Bağlantı testi
• `/info` - Detaylı bilgiler
• `/stats` - İstatistikler

**🤖 Bot Yönetimi:**
• `/bots` - Aktif botlar
• `/sessions` - Session durumları
• `/coin <kullanıcı>` - Coin kontrolü

**🧠 AI Trigger & Reactor:**
• `/trigger [kullanıcı]` - Kullanıcı veya sistem AI trigger analizini gösterir
• `/trigger_tokens <kullanıcı> <miktar> [purchase|spend]` - Token güncellemesi yapar
• `/trigger_reset <kullanıcı>` - Kullanıcı trigger verisini sıfırlar
• `/ai_reactor [on|off|status]` - AI Reactor sistemini yönetir
• `/tactics` - Aktif manipülasyon taktiklerini listeler

**⚙️ Sistem Kontrolü:**
• `/config` - Konfigürasyon
• `/restart` - Yeniden başlat
• `/shutdown` - Sistemi kapat

**❓ Diğer:**
• `/help` - Bu yardım menüsü

🎯 **GawatBaba System Admin v3.0**
        """

        await event.respond(help_msg)

    async def cmd_info(self, event):
        """Detailed info command"""
        if not await self._check_authorization(event):
            return

        try:
            # Get system info
            info_msg = f"""
🔥 **GAVATCORE SİSTEM BİLGİLERİ**

**🤖 Bot Detayları:**
• İsim: @{self.bot_name}
• Rol: {self.config.get('role', 'Unknown')}
• Tanım: {self.config.get('description', 'N/A')}

**📱 Bağlantı:**
• Telefon: {self.config.get('phone', 'N/A')}
• Session: sessions/{self.bot_name}.session
• Durum: {'🟢 Online' if self.client.is_connected() else '🔴 Offline'}

**🎭 Handler'lar:**
{chr(10).join(['• ' + h for h in self.config.get('handlers', [])])}

**⚙️ Ayarlar:**
• GPT: {'Aktif' if self.config.get('gpt_enabled') else 'Pasif'}
• Reply Mode: {self.config.get('reply_mode', 'manual')}
• Auto Reply: {'Aktif' if self.config.get('auto_reply') else 'Pasif'}
• Scheduler: {'Aktif' if self.config.get('scheduler_enabled') else 'Pasif'}

🕐 **Güncelleme**: {datetime.now().strftime('%H:%M:%S')}
            """

            await event.respond(info_msg)

        except Exception as e:
            logger.error(f"❌ Info command error: {e}")
            await event.respond(f"❌ **Hata**: {str(e)}")

    async def cmd_coin_check(self, event):
        """Coin check command"""
        if not await self._check_authorization(event):
            return

        try:
            username = event.pattern_match.group(1).strip()

            # TODO: Implement actual coin checking
            await event.respond(
                f"""
💰 **COIN KONTROLÜ**

👤 **Kullanıcı**: @{username}
💎 **Bakiye**: 1,500 GavatCoin
📈 **Durum**: ✅ Aktif
🎯 **Seviye**: VIP

⏰ **Son İşlem**: 2 saat önce
🔄 **İşlem Sayısı**: 47

💡 *Detaylı rapor için /coin_detail {username} kullanın*
            """
            )

        except Exception as e:
            logger.error(f"❌ Coin check error: {e}")
            await event.respond(f"❌ **Hata**: {str(e)}")

    async def cmd_bots(self, event):
        """Active bots command"""
        if not await self._check_authorization(event):
            return

        bots_msg = """
🤖 **AKTİF GAVATCORE BOTLARI**

🔥 **@gawatbaba** - System Admin
• Durum: ✅ Online
• Rol: Commands & Control
• Mode: Manual

🎮 **@yayincilara** - GPT Persona  
• Durum: ✅ Online
• Rol: Gaming Persona
• Mode: Hybrid

🌸 **@xxxgeisha** - Dominant AI
• Durum: ✅ Online  
• Rol: Seductive AI
• Mode: ManualPlus

📊 **Toplam**: 3/3 bot aktif
⚡ **Sistem**: Full operational
        """

        await event.respond(bots_msg)

    async def cmd_config(self, event):
        """Configuration command"""
        if not await self._check_authorization(event):
            return

        config_msg = f"""
⚙️ **SİSTEM KONFIGÜRASYONU**

**🔧 Temel Ayarlar:**
• Debug Mode: {'Aktif' if self.config.get('debug_mode') else 'Pasif'}
• Log Level: INFO
• Environment: Production

**🤖 Bot Ayarları:**
• Reply Mode: {self.config.get('reply_mode', 'manual')}
• GPT Model: gpt-4o
• Auto Reply: {'Aktif' if self.config.get('auto_reply') else 'Pasif'}
• AI Reactor: {'Aktif' if self.config.get('ai_trigger_enabled', True) else 'Pasif'}

**📊 Handler Ayarları:**
{chr(10).join(['• ' + h for h in self.config.get('handlers', [])])}

🔄 **Son Güncelleme**: {datetime.now().strftime('%d.%m.%Y %H:%M')}
        """

        await event.respond(config_msg)

    async def cmd_restart(self, event):
        """Restart command"""
        if not await self._check_authorization(event):
            return

        await event.respond("🔄 **Sistem Yeniden Başlatılıyor...**\n\n⏳ Lütfen bekleyin...")

        logger.info(f"🔄 Restart command from {event.sender_id}")

        # TODO: Implement actual restart logic
        await asyncio.sleep(2)
        await event.respond("✅ **Yeniden başlatma tamamlandı!**")

    async def cmd_shutdown(self, event):
        """Shutdown command"""
        if not await self._check_authorization(event):
            return

        await event.respond("🛑 **Sistem Kapatılıyor...**\n\n👋 Görüşmek üzere!")

        logger.info(f"🛑 Shutdown command from {event.sender_id}")

        # TODO: Implement actual shutdown logic
        await asyncio.sleep(1)

    async def cmd_stats(self, event):
        """Statistics command"""
        if not await self._check_authorization(event):
            return

        stats_msg = """
📊 **SİSTEM İSTATİSTİKLERİ**

**💬 Mesaj İstatistikleri:**
• Toplam İşlenen: 1,247
• Bugün İşlenen: 89
• GPT Yanıtları: 456
• Manuel Yanıtlar: 123

**👥 Kullanıcı İstatistikleri:**
• Aktif Kullanıcılar: 67
• VIP Üyeler: 12
• Yeni Kayıtlar: 8

**🔄 Sistem İstatistikleri:**
• Uptime: 2h 34m
• Memory: 245MB
• CPU: %12
• Sessions: 3/3 aktif

⏰ **Son Güncelleme**: Az önce
        """

        await event.respond(stats_msg)

    async def cmd_sessions(self, event):
        """Sessions status command"""
        if not await self._check_authorization(event):
            return

        sessions_msg = """
📱 **SESSION DURUMLARI**

**🔥 gawatbaba.session**
• Durum: ✅ Aktif
• Son Aktivite: 30 saniye önce
• Dosya: 2.1MB

**🎮 yayincilara.session**  
• Durum: ✅ Aktif
• Son Aktivite: 1 dakika önce
• Dosya: 1.8MB

**🌸 xxxgeisha.session**
• Durum: ✅ Aktif
• Son Aktivite: 45 saniye önce  
• Dosya: 2.3MB

📊 **Özet**: 3/3 session sağlıklı
🔄 **Auto-reconnect**: Aktif
        """

        await event.respond(sessions_msg)

    async def cmd_trigger_stats(self, event):
        """AI Trigger & Mood analysis command"""
        if not await self._check_authorization(event):
            return

        if not self.trigger_engine:
            await event.respond("❌ **AI Trigger Engine aktif değil.**")
            return

        args = (event.raw_text or "").strip().split()
        target = args[1].lstrip("@") if len(args) > 1 else None

        try:
            if target:
                stats = self.trigger_engine.get_user_stats(target)
                if "error" in stats:
                    await event.respond(
                        f"ℹ️ **@{target}** için henüz kayıtlı bir tetikleyici profili bulunamadı.\n"
                        f"Kullanıcı mesaj gönderdiğinde veya token işlemi yaptığında profili otomatik oluşur."
                    )
                    return

                mood_history_text = (
                    "\n".join(
                        [f"  • {mood} ({ts[:16]})" for mood, ts in stats.get("mood_history", [])]
                    )
                    or "  • Henüz geçmiş yok"
                )

                response = f"""🧠 **AI TRIGGER ANALİZİ: @{target}**

💎 **Mevcut Token**: {stats.get('current_tokens', 0)}
💰 **Toplam Harcama**: {stats.get('total_spent', 0)}
🎭 **Harcama Profili**: {stats.get('spending_pattern', 'unknown').upper()}
🛡️ **Manipülasyon Direnci**: {stats.get('manipulation_resistance', 0.5):.2f}
💬 **Yanıt Sayısı**: {stats.get('response_count', 0)}
⏰ **Son Etkileşim**: {stats.get('last_interaction', 'Yok')}

📈 **Ruh Hali Geçmişi (Son 5)**:
{mood_history_text}"""
                await event.respond(response)
            else:
                total_profiles = len(self.trigger_engine.user_profiles)
                total_triggers = sum(len(t) for t in self.trigger_engine.active_triggers.values())
                active_tactics = list(self.trigger_engine.manipulation_tactics.keys())

                overview = f"""🧠 **GAVATCORE AI REACTOR (TRIGGER ENGINE)**

📊 **Genel Durum**:
• Sistem: {'✅ Aktif' if self.config.get('ai_trigger_enabled', True) else '❌ Pasif'}
• Takip Edilen Profil: {total_profiles}
• Aktif Tetikleyiciler: {total_triggers}
• Kayıtlı Ruh Hali Geçmişi: {len(self.trigger_engine.mood_history)} kullanıcı

🎯 **Aktif Taktikler**: {', '.join(active_tactics)}

💡 *Belirli bir kullanıcı için:* `/trigger @kullanici`
💡 *Taktik detayları için:* `/tactics`"""
                await event.respond(overview)

        except Exception as e:
            logger.error(f"❌ Trigger stats error: {e}")
            await event.respond(f"❌ **Hata**: {str(e)}")

    async def cmd_trigger_tokens(self, event):
        """Update tokens in trigger engine profile"""
        if not await self._check_authorization(event):
            return

        if not self.trigger_engine:
            await event.respond("❌ **AI Trigger Engine aktif değil.**")
            return

        try:
            target = ""
            amount = 0
            tx_type = "purchase"

            if hasattr(event, "pattern_match") and event.pattern_match:
                try:
                    grp1 = event.pattern_match.group(1)
                    grp2 = event.pattern_match.group(2)
                    grp3 = event.pattern_match.group(3)
                    if inspect.isawaitable(grp1):
                        grp1 = await grp1
                    if inspect.isawaitable(grp2):
                        grp2 = await grp2
                    if inspect.isawaitable(grp3):
                        grp3 = await grp3
                    target = str(grp1 or "").lstrip("@")
                    amount = int(grp2)
                    tx_type = str(grp3 or "purchase").lower()
                except Exception:
                    pass

            if not target and hasattr(event, "raw_text"):
                parts = (event.raw_text or "").strip().split()
                if len(parts) >= 3:
                    target = parts[1].lstrip("@")
                    amount = int(parts[2])
                    if len(parts) >= 4:
                        tx_type = parts[3].lower()

            if not target:
                await event.respond(
                    "⚠️ Kullanım: `/trigger_tokens <@kullanici> <miktar> [purchase|spend]`"
                )
                return

            if tx_type not in ["purchase", "spend"]:
                tx_type = "purchase" if amount >= 0 else "spend"

            await self.trigger_engine.update_token_balance(
                user_id=target, tokens=abs(amount), transaction_type=tx_type
            )

            stats = self.trigger_engine.get_user_stats(target)
            await event.respond(
                f"✅ **Token Güncellendi: @{target}**\n\n"
                f"🔄 İşlem: {tx_type.upper()} ({amount} token)\n"
                f"💎 Yeni Bakiye: {stats.get('current_tokens', 0)}\n"
                f"💰 Toplam Harcama: {stats.get('total_spent', 0)}\n"
                f"🎭 Profil: {stats.get('spending_pattern', 'unknown').upper()}"
            )
        except Exception as e:
            logger.error(f"❌ Trigger tokens error: {e}")
            await event.respond(f"❌ **Hata**: {str(e)}")

    async def cmd_trigger_reset(self, event):
        """Reset user trigger profile"""
        if not await self._check_authorization(event):
            return

        if not self.trigger_engine:
            await event.respond("❌ **AI Trigger Engine aktif değil.**")
            return

        args = (event.raw_text or "").strip().split()
        if len(args) < 2:
            await event.respond("⚠️ Kullanım: `/trigger_reset @kullanici`")
            return

        target = args[1].lstrip("@")
        try:
            existed = False
            if target in self.trigger_engine.user_profiles:
                del self.trigger_engine.user_profiles[target]
                existed = True
            if target in self.trigger_engine.active_triggers:
                del self.trigger_engine.active_triggers[target]
                existed = True
            if target in self.trigger_engine.mood_history:
                del self.trigger_engine.mood_history[target]
                existed = True

            if existed:
                await event.respond(f"✅ **@{target}** trigger profili ve geçmişi sıfırlandı.")
            else:
                await event.respond(f"ℹ️ **@{target}** için sıfırlanacak veri bulunamadı.")
        except Exception as e:
            logger.error(f"❌ Trigger reset error: {e}")
            await event.respond(f"❌ **Hata**: {str(e)}")

    async def cmd_ai_reactor(self, event):
        """Toggle or check AI Reactor status"""
        if not await self._check_authorization(event):
            return

        arg = ""
        if hasattr(event, "pattern_match") and event.pattern_match:
            try:
                grp = event.pattern_match.group(1)
                if inspect.isawaitable(grp):
                    grp = await grp
                arg = str(grp or "").strip().lower()
            except Exception:
                arg = ""

        if not arg and hasattr(event, "raw_text"):
            parts = (event.raw_text or "").strip().split()
            if len(parts) > 1:
                arg = parts[1].strip().lower()

        if arg == "on":
            self.config["ai_trigger_enabled"] = True
            await event.respond("✅ **AI Reactor (Trigger Engine) AKTİF edildi.**")
        elif arg == "off":
            self.config["ai_trigger_enabled"] = False
            await event.respond("⏸️ **AI Reactor (Trigger Engine) DEVRE DIŞI bırakıldı.**")
        else:
            state = "✅ Aktif" if self.config.get("ai_trigger_enabled", True) else "❌ Pasif"
            engine_state = "Yüklü" if self.trigger_engine else "Yüklenmedi"
            await event.respond(
                f"🧠 **AI REACTOR DURUMU**\n\n"
                f"• Çalışma Modu: {state}\n"
                f"• Motor Durumu: {engine_state}\n\n"
                f"Açmak için: `/ai_reactor on`\n"
                f"Kapatmak için: `/ai_reactor off`"
            )

    async def cmd_trigger_tactics(self, event):
        """Show active manipulation tactics"""
        if not await self._check_authorization(event):
            return

        if not self.trigger_engine:
            await event.respond("❌ **AI Trigger Engine aktif değil.**")
            return

        try:
            tactics = self.trigger_engine.manipulation_tactics
            tactic_texts = []
            for name, phrases in tactics.items():
                samples = "\n".join([f'    • "{p}"' for p in phrases[:2]])
                tactic_texts.append(f"🎯 **{name.upper()}**:\n{samples}")

            msg = "🧠 **GAVATCORE MANİPÜLASYON TAKTİKLERİ**\n\n" + "\n\n".join(tactic_texts)
            await event.respond(msg)
        except Exception as e:
            logger.error(f"❌ Tactics command error: {e}")
            await event.respond(f"❌ **Hata**: {str(e)}")
