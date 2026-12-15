# Telegram Stars test ortamı

Bu kontrol, canlı `@GawatBabaBot` üzerinde Stars harcamadan XTR fatura,
`pre_checkout_query`, `successful_payment` ve lisans etkinleşmesini Telegram'ın
ayrı test ortamında doğrular. Yerel birim testleri bu kontrolün yerine geçmez.

1. Telegram test sunucusunda ayrı kullanıcı hesabı açın ve test `@BotFather`
   üzerinden yeni bir bot oluşturun. Canlı bot token'ı testte kullanılamaz.
2. Test hesabının sayısal Telegram ID'sini edinin. Test bot token'ını yalnızca
   yerel `.env` dosyasına `TELEGRAM_TEST_BOT_TOKEN` olarak, ID'yi
   `TELEGRAM_TEST_PAYER_ID` olarak ekleyin. Token'ı sohbet mesajına, Git'e veya
   ekran görüntüsüne koymayın.
3. Test hesabı Telegram test sunucusunda açıkken proje kökünden çalıştırın:

   ```sh
   .venv/bin/python scripts/payments/telegram_stars_test.py
   ```

4. Konsolda verilen fatura bağlantısını **test hesabında** açıp test Stars
   ödemesini tamamlayın. Çalıştırıcı ön ödemeyi gerçek tutar, kullanıcı ve
   `XTR` ile doğrular; yalnızca `successful_payment` sonrasında lisansı açar.
   Sonuç `data/runtime/telegram_stars_test.sqlite` içinde tutulur; canlı
   `gavatcore_v2.db` veritabanına yazılmaz.

Başarılı sonucun ölçütü: konsolda test botunun adı, test fatura bağlantısı,
ön ödeme onayı, başarılı ödeme bildirimi ve lisans bitiş tarihi görünmelidir.
Süre dolarsa veya bu adımlardan biri eksikse kontrol geçmemiş sayılır.

Bu araç müşteri bulmaz, gerçek ödeme almaz ve kampanya mesajı göndermez.
Gerçek satış öncesinde canlı ödeme akışı ayrıca kontrollü olarak doğrulanmalı;
tanıtım yalnızca sahip olunan kanalda veya açıkça izin verilmiş toplulukta
yapılmalıdır. Fatura niyeti ve deneme paketi satış olarak sayılmaz; satış
yalnızca doğrulanmış `successful_payment` kaydıyla sayılır.

Kaynak: https://core.telegram.org/bots/features#testing-your-bot
