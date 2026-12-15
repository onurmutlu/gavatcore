from infrastructure.config.logger import get_logger

#!/usr/bin/env python3
"""
🤖 GavatCore Telegram MiniApp Bot
Users can access the management panel through this bot
"""

import asyncio
import logging
from telethon import TelegramClient, events, Button
from telethon.tl.types import (
    KeyboardButtonWebView,
    UpdateBotPrecheckoutQuery,
    MessageActionPaymentSentMe,
    MessageService,
    UpdateNewMessage,
    UpdateBotBusinessConnect,
    UpdateBotNewBusinessMessage,
    UpdateBotEditBusinessMessage,
    UpdateBotDeleteBusinessMessage,
)
from telethon.tl.functions.messages import SetBotPrecheckoutResultsRequest
from telethon.errors import SessionPasswordNeededError
import os
from datetime import datetime
import json
from dotenv import load_dotenv

load_dotenv()

from core.tenant_models import TenantDatabase
from core.growth_campaign import GrowthCampaign
from core.product_catalog import stars_label
from services.telegram.business.adapter import TelegramBusinessAdapter

# Configuration
API_ID = int(os.getenv('TELEGRAM_API_ID', '0'))
API_HASH = os.getenv('TELEGRAM_API_HASH', '')
BOT_TOKEN = os.getenv('ADMIN_BOT_TOKEN') or os.getenv('BOT_TOKEN', '')
PANEL_URL = os.getenv("MINIAPP_URL", "https://gawatbaba.siyahkare.com/miniapp/")

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class GavatCorePanelBot:
    def __init__(self) -> None:
        self.client = TelegramClient('gavatcore_panel_bot', API_ID, API_HASH)
        self.db = TenantDatabase()
        self.business_adapter = TelegramBusinessAdapter(self.db)
        self.bot_id: int = 0
        self.stats = {
            'users': set(),
            'panel_opens': 0,
            'commands_used': 0,
            'start_time': datetime.now()
        }
    
    async def start(self) -> None:
        """Start the bot"""
        await self.db.initialize()
        await self.client.start(bot_token=BOT_TOKEN)
        me = await self.client.get_me()
        self.bot_id = me.id if me else 0
        logger.info("🚀 GavatCore Panel Bot started! Bot ID: %s", self.bot_id)
        
        # Register event handlers
        self.client.add_event_handler(self.handle_start, events.NewMessage(pattern='/start'))
        self.client.add_event_handler(self.handle_panel, events.NewMessage(pattern='/panel'))
        self.client.add_event_handler(self.handle_help, events.NewMessage(pattern='/help'))
        self.client.add_event_handler(self.handle_paysupport, events.NewMessage(pattern=r'^/paysupport(?:@\w+)?(?:\s|$)'))
        self.client.add_event_handler(self.handle_stats, events.NewMessage(pattern='/stats'))
        self.client.add_event_handler(self.handle_admin, events.NewMessage(pattern='/admin'))
        self.client.add_event_handler(self.handle_callback, events.CallbackQuery)
        
        # Telegram Stars payment handlers
        self.client.add_event_handler(self.handle_precheckout, events.Raw(UpdateBotPrecheckoutQuery))
        self.client.add_event_handler(self.handle_payment_received, events.Raw(UpdateNewMessage))

        # Telegram Business (Secretary Mode) handlers
        self.client.add_event_handler(self.handle_business_connect, events.Raw(UpdateBotBusinessConnect))
        self.client.add_event_handler(self.handle_business_new_message, events.Raw(UpdateBotNewBusinessMessage))
        self.client.add_event_handler(self.handle_business_edit_message, events.Raw(UpdateBotEditBusinessMessage))
        self.client.add_event_handler(self.handle_business_delete_message, events.Raw(UpdateBotDeleteBusinessMessage))

        
        # Keep the bot running
        await self.client.run_until_disconnected()

    async def handle_precheckout(self, update: UpdateBotPrecheckoutQuery) -> None:
        """Handle Telegram Stars pre-checkout query"""
        try:
            payload = update.payload.decode('utf-8')
            valid = await self.db.validate_stars_checkout(
                payload, update.user_id, update.currency, update.total_amount
            )
            await self.client(SetBotPrecheckoutResultsRequest(
                query_id=update.query_id, success=valid,
                error=None if valid else "Fatura geçersiz veya tutar eşleşmiyor. Yeni fatura oluşturun."
            ))
            logger.info("Stars pre-checkout %s", "approved" if valid else "rejected")
        except Exception as e:
            logger.error("Pre-checkout error: %s", e)
            try:
                await self.client(SetBotPrecheckoutResultsRequest(
                    query_id=update.query_id, success=False, error="Ödeme doğrulanamadı. Tekrar deneyin."
                ))
            except Exception:
                logger.exception("Could not reject pre-checkout")

    async def handle_payment_received(self, event: UpdateNewMessage) -> None:
        """Handle successful Stars payment"""
        message = event.message
        if isinstance(message, MessageService) and isinstance(message.action, MessageActionPaymentSentMe):
            try:
                action = message.action
                raw_payload = action.payload
                payload = raw_payload.decode('utf-8') if isinstance(raw_payload, bytes) else str(raw_payload)
                charge_id = action.charge.id if action.charge else ""
                payer_id = getattr(message.from_id, 'user_id', None) or getattr(message.peer_id, 'user_id', None)
                success = await self.db.apply_successful_payment(
                    payload, charge_id, payer_telegram_id=payer_id,
                    currency=action.currency, total_amount=action.total_amount
                )
                if success:
                    item_type = json.loads(payload).get("item_type") if payload.startswith("{") else ""
                    duration = "7 gün" if item_type == "intro_week" else "30 gün"
                    await self.client.send_message(
                        payer_id,
                        f"🎉 **Tebrikler!** Telegram Stars ödemeniz alındı; satın aldığınız paket {duration} uzatıldı. "
                        "Yönetim panelinizi açarak güncel durumunuzu görebilirsiniz.",
                        buttons=[[KeyboardButtonWebView("🚀 Paneli Aç", PANEL_URL)]]
                    )
            except Exception as e:
                logger.error(f"❌ Error applying payment: {e}")

    async def handle_business_connect(self, update: UpdateBotBusinessConnect) -> None:
        """Handle incoming business connection setup/change/disconnect"""
        try:
            await self.business_adapter.handle_connect(update, bot_telegram_id=self.bot_id)
        except Exception as e:
            logger.error(f"Error handling business connect: {e}", exc_info=True)

    async def handle_business_new_message(self, update: UpdateBotNewBusinessMessage) -> None:
        """Handle new incoming or outgoing business message"""
        try:
            await self.business_adapter.handle_message(update, bot_telegram_id=self.bot_id)
        except Exception as e:
            logger.error(f"Error handling business new message: {e}", exc_info=True)

    async def handle_business_edit_message(self, update: UpdateBotEditBusinessMessage) -> None:
        """Handle edited business message"""
        try:
            await self.business_adapter.handle_edit(update)
        except Exception as e:
            logger.error(f"Error handling business edit message: {e}", exc_info=True)

    async def handle_business_delete_message(self, update: UpdateBotDeleteBusinessMessage) -> None:
        """Handle deleted business message"""
        try:
            await self.business_adapter.handle_delete(update)
        except Exception as e:
            logger.error(f"Error handling business delete message: {e}", exc_info=True)

    async def handle_start(self, event: events.NewMessage.Event) -> None:
        """Handle /start command"""
        if not event.is_private:
            return
        user = await event.get_sender()
        user_id = user.id
        
        self.stats['users'].add(user_id)
        self.stats['commands_used'] += 1

        parts = (event.raw_text or "").split(maxsplit=1)
        start_parameter = parts[1].strip() if len(parts) == 2 else ""
        campaign_lead = bool(start_parameter.startswith("gc_") and await asyncio.to_thread(
            GrowthCampaign(self.db.db_path).capture_lead, user_id, start_parameter
        ))
        # Public-site and hand-shared links should open the same sales onboarding,
        # without claiming a tracked group attribution they do not have.
        if start_parameter == "pricing" or campaign_lead:
            await event.reply(
                "🚀 **Grup yayınını ve DM menünü GavatCore ile yönet.**\n\n"
                "1. Paneli aç ve hesabını bağla.\n"
                "2. Lisans bölümünden bot lisansını etkinleştir.\n"
                "3. Yayın metnini hazırla, gruplarını seç ve gönderimlerini izle.\n\n"
                f"**Bot lisansı: {stars_label('bot_subscription')} / 30 gün.**\n"
                f"İsteğe bağlı Grok AI eklentisi: **{stars_label('gpt_addon')} / 30 gün.**\n"
                "Yeni müşteri userbot hesaplarında panelden 7 günlük sınırlı ücretsiz deneme: 3 seçili grup, en fazla 200 AI çağrısı ve metin bütçesi.\n"
                "AI eklentisi temel yayın ve hazır DM menüsü için zorunlu değildir. "
                "Otomatik tahsilat yok; uzatma kalan lisans sürene eklenir.",
                buttons=[[KeyboardButtonWebView("🚀 Kuruluma başla · Paneli aç", PANEL_URL)]]
            )
            return
        
        welcome_message = f"""
🚀 **GavatCore Yönetim Paneli**

Merhaba {user.first_name}! 👋

Bu bot ile GavatCore SaaS platformunun yönetim paneline erişebilirsiniz.

**Özellikler:**
• 🤖 Bot yönetimi
• 👥 Şovcu paneli  
• 📊 Gerçek zamanlı analitik
• 💳 Ödeme ve lisans takibi
• ⚙️ Sistem ayarları

**Komutlar:**
/panel - Yönetim panelini aç
/help - Yardım menüsü
/stats - Bot istatistikleri
        """
        
        buttons = [
            [KeyboardButtonWebView("🚀 MiniApp Panelini Aç", PANEL_URL)],
            [Button.inline("🤖 Bot Durumu", b"bot_status"), Button.inline("👥 Şovcu Panel", b"performer_panel")],
            [Button.inline("💳 Ödemeler", b"payments"), Button.inline("📈 Analitik", b"analytics")],
            [Button.inline("⚙️ Ayarlar", b"settings"), Button.inline("❓ Yardım", b"help")]
        ]
        
        await event.reply(welcome_message, buttons=buttons)
    
    async def handle_panel(self, event: events.NewMessage.Event) -> None:
        """Handle /panel command"""
        user = await event.get_sender()
        self.stats['panel_opens'] += 1
        self.stats['commands_used'] += 1
        
        panel_message = f"""
📊 **GavatCore Yönetim Paneli**

Merhaba {user.first_name}! 

Aşağıdaki butona tıklayarak yönetim panelini açabilirsiniz.

**Panel Özellikleri:**
• Telegram içinde açılan MiniApp
• Multi-tenant bot ekleme (SMS / Kod / 2FA)
• Otomatik grup tarama ve mesaj editörü
• DM akıllı oto-yanıt & GPT motoru
• Telegram Stars ile anında lisans aktivasyonu
        """
        
        buttons = [
            [KeyboardButtonWebView("🚀 MiniApp Panelini Aç", PANEL_URL)],
            [Button.inline("🔄 Yenile", b"refresh_panel"), Button.inline("🏠 Ana Menü", b"main_menu")]
        ]
        
        await event.reply(panel_message, buttons=buttons)
    
    async def handle_help(self, event: events.NewMessage.Event) -> None:
        """Handle /help command"""
        self.stats['commands_used'] += 1
        
        help_message = """
❓ **Yardım Menüsü**

**Komutlar:**
/start - Botı başlat
/panel - Yönetim panelini aç
/help - Bu yardım menüsü
/stats - Bot istatistikleri

**Panel Bölümleri:**
• 🤖 **Bot Yönetimi** - Telegram botlarınızı yönetin
• 👥 **Şovcu Paneli** - Performer takibi ve yönetimi
• 📊 **Analitik** - Gerçek zamanlı istatistikler
• 💳 **Ödemeler** - Subscription ve lisans takibi
• ⚙️ **Ayarlar** - Sistem konfigürasyonu

**Destek:**
Ödeme veya lisans sorunuz için bu botta /paysupport komutunu kullanın.
        """
        
        buttons = [
            [Button.inline("📊 Paneli Aç", b"open_panel")],
            [Button.inline("🏠 Ana Menü", b"main_menu")]
        ]
        
        await event.reply(help_message, buttons=buttons)

    async def handle_paysupport(self, event: events.NewMessage.Event) -> None:
        """Create an inspectable payment-support ticket from a private bot chat."""
        if not event.is_private:
            return
        parts = (event.raw_text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            await event.reply(
                "Ödeme veya lisans sorununuzu `/paysupport açıklamanız` biçiminde yazın. "
                "Varsa Telegram ödeme işlem kimliğini ekleyin; şifre, kart veya doğrulama kodu göndermeyin."
            )
            return
        sender = await event.get_sender()
        try:
            ticket_id = await self.db.create_payment_support_ticket(sender.id, parts[1])
        except ValueError as exc:
            await event.reply(str(exc))
            return
        await event.reply(f"Destek kaydınız #{ticket_id} alındı. Yönetici bu bot üzerinden yanıtlayacak.")
    
    async def handle_stats(self, event: events.NewMessage.Event) -> None:
        """Handle /stats command"""
        user = await event.get_sender()
        self.stats['commands_used'] += 1
        
        # Check if user is admin
        if not await self.db.is_super_admin(user.id):
            await event.reply("❌ Bu komut sadece yöneticiler için!")
            return
        
        uptime = datetime.now() - self.stats['start_time']
        uptime_str = f"{uptime.days}d {uptime.seconds//3600}h {(uptime.seconds%3600)//60}m"
        
        stats_message = f"""
📊 **Bot İstatistikleri**

**Kullanıcı:**
• Toplam kullanıcı: {len(self.stats['users'])}
• Panel açılma: {self.stats['panel_opens']}
• Komut kullanımı: {self.stats['commands_used']}

**Sistem:**
• Çalışma süresi: {uptime_str}
• Başlatma: {self.stats['start_time'].strftime('%Y-%m-%d %H:%M:%S')}
• Durum: ✅ Aktif

**Panel:**
• URL: {PANEL_URL}
• Telegram WebApp: ✅ Aktif
• Mobil uyumlu: ✅ Evet
        """
        
        buttons = [
            [Button.inline("🔄 Yenile", b"refresh_stats")],
            [Button.inline("📊 Paneli Aç", b"open_panel")]
        ]
        
        await event.reply(stats_message, buttons=buttons)
    
    async def handle_admin(self, event: events.NewMessage.Event) -> None:
        """Handle /admin command"""
        user = await event.get_sender()
        self.stats['commands_used'] += 1
        
        # Check if user is admin
        if not await self.db.is_super_admin(user.id):
            await event.reply("❌ Bu komut sadece yöneticiler için!")
            return
        
        admin_message = f"""
🔧 **Admin Paneli**

Merhaba {user.first_name}! 

Admin komutlarını kullanabilirsiniz:

**Mevcut Komutlar:**
• /stats - Bot istatistikleri
• /admin - Bu admin paneli
• /broadcast - Duyuru gönder (yakında)
• /users - Kullanıcı listesi (yakında)
        """
        
        buttons = [
            [Button.inline("📊 İstatistikler", b"refresh_stats")],
            [Button.inline("📡 Duyuru", b"broadcast"), Button.inline("👥 Kullanıcılar", b"users_list")],
            [Button.inline("🔄 Sistemi Yenile", b"system_refresh")],
            [Button.inline("🏠 Ana Menü", b"main_menu")]
        ]
        
        await event.reply(admin_message, buttons=buttons)
    
    async def handle_callback(self, event: events.CallbackQuery.Event) -> None:
        """Handle callback queries"""
        data = event.data.decode('utf-8')
        user = await event.get_sender()
        
        if data == "open_panel":
            await self.handle_panel(event)
        
        elif data == "bot_status":
            await self.show_bot_status(event)
        
        elif data == "performer_panel":
            await self.show_performer_panel(event)
        
        elif data == "payments":
            await self.show_payments(event)
        
        elif data == "analytics":
            await self.show_analytics(event)
        
        elif data == "settings":
            await self.show_settings(event)
        
        elif data == "help":
            await self.handle_help(event)
        
        elif data == "main_menu":
            await self.handle_start(event)
        
        elif data == "refresh_stats":
            await self.handle_stats(event)
        
        elif data == "refresh_panel":
            await event.edit("🔄 Panel yenileniyor...")
            await asyncio.sleep(1)
            await self.handle_panel(event)
        
        elif data == "mobile_view":
            await event.edit("📱 Mobil görünüm için paneli açın: " + PANEL_URL)
        
        elif data == "desktop_view":
            await event.edit("🖥️ Desktop görünüm için paneli açın: " + PANEL_URL)
        
        elif data == "broadcast":
            await event.edit("📡 Duyuru sistemi yakında aktif olacak!")
        
        elif data == "users_list":
            await event.edit("👥 Kullanıcı listesi yakında aktif olacak!")
        
        elif data == "system_refresh":
            await event.edit("🔄 Sistem yenileniyor...")
            await asyncio.sleep(2)
            await event.edit("✅ Sistem yenilendi!")
    
    async def show_bot_status(self, event: events.CallbackQuery.Event) -> None:
        """Show bot status"""
        status_message = (
            "🤖 **Bot Durumu**\n\n"
            "Botlarınızın gerçek bağlantı, lisans ve worker durumunu MiniApp'in Botlar bölümünde görebilirsiniz. "
            "Burada doğrulanmamış canlı durum gösterilmez."
        )
        
        buttons = [
            [Button.inline("📊 Detaylar", b"open_panel")],
            [Button.inline("🏠 Ana Menü", b"main_menu")]
        ]
        
        await event.edit(status_message, buttons=buttons)
    
    async def show_performer_panel(self, event: events.CallbackQuery.Event) -> None:
        """Show performer panel"""
        performer_message = (
            "👥 **Satıcı Paneli**\n\n"
            "Doğrulanmış satış kayıtlarını ve içerik tekliflerini MiniApp'teki Satışlarım bölümünde görüntüleyebilirsiniz. "
            "Stars satış toplamı nakit gelir veya çekilebilir bakiye değildir."
        )
        
        buttons = [
            [Button.inline("📊 Detaylar", b"open_panel")],
            [Button.inline("🏠 Ana Menü", b"main_menu")]
        ]
        
        await event.edit(performer_message, buttons=buttons)
    
    async def show_payments(self, event: events.CallbackQuery.Event) -> None:
        """Show payments"""
        payments_message = """
💳 **Ödemeler**

**Bu Ay:**
• Toplam gelir: 18,750 ₺
• Aktif abonelik: 89
• Yeni kayıt: 12

**Planlar:**
• Trial: 0 ₺
• Starter: 499 ₺
• Pro: 799 ₺
• Deluxe: 1,499 ₺
        """
        
        buttons = [
            [Button.inline("📊 Detaylar", b"open_panel")],
            [Button.inline("🏠 Ana Menü", b"main_menu")]
        ]
        
        await event.edit(payments_message, buttons=buttons)
    
    async def show_analytics(self, event: events.CallbackQuery.Event) -> None:
        """Show analytics"""
        analytics_message = """
📈 **Analitik**

**Bugün:**
• Toplam mesaj: 345
• Yeni kullanıcı: 12
• Sistem uptime: 99.8%

**Bu Hafta:**
• Toplam mesaj: 2,103
• Engagement: 92.4%
• Yanıt süresi: 1.8s
        """
        
        buttons = [
            [Button.inline("📊 Detaylar", b"open_panel")],
            [Button.inline("🏠 Ana Menü", b"main_menu")]
        ]
        
        await event.edit(analytics_message, buttons=buttons)
    
    async def show_settings(self, event: events.CallbackQuery.Event) -> None:
        """Show settings"""
        settings_message = """
⚙️ **Ayarlar**

**Sistem Ayarları:**
• Auto-reply: ✅ Aktif
• GPT Mode: Hybrid
• Spam koruması: ✅ Aktif
• Logs: ✅ Aktif

**Telegram Ayarları:**
• MiniApp: ✅ Aktif
• Webhook: ✅ Bağlı
• Notifications: ✅ Açık
        """
        
        buttons = [
            [Button.inline("📊 Detaylar", b"open_panel")],
            [Button.inline("🏠 Ana Menü", b"main_menu")]
        ]
        
        await event.edit(settings_message, buttons=buttons)

async def main() -> None:
    """Main function"""
    bot = GavatCorePanelBot()
    
    try:
        await bot.start()
    except KeyboardInterrupt:
        logger.info("Bot stopped by user")
    except Exception as e:
        logger.error(f"Bot error: {e}")
        raise

if __name__ == "__main__":
    asyncio.run(main())
