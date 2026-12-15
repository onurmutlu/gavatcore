# GavatCore TDLib geçişi — güvenli ilk aşama

TDLib, Telegram istemci bağlantısı, yerel veri ve sıralı güncellemeler için
resmî kütüphanedir. Yeni katman `services/telegram/tdlib/` altında güncel
`td_create_client_id` / `td_send` / `td_receive` JSON C arayüzünü kullanır.
Tek alım döngüsü birden çok TDLib istemcisinin yanıtlarını `@client_id` ve
`@extra` ile ayırır. Her tenant/hesap kendi şifreli TDLib veritabanına sahiptir.

Bu aşama **varsayılan Telegram taşıyıcısını değiştirmez**. Canlı Telethon
worker'ları, MiniApp kimlik doğrulaması, Business bağlantısı, Stars ödeme ve
yayın akışı olduğu gibi kalır. TDLib, Telethon `StringSession` dosyasını
doğrudan okuyamaz; her hesap yeni TDLib oturumu için Telegram'da yeniden
yetkilendirilmelidir. Aynı hesabın iki taşıyıcıda eşzamanlı otomasyona
alınması için henüz geçiş kilidi yoktur; canlı hesaba TDLib worker açmayın.

## Kurulum ve yoklama

1. TDLib'in resmî yönergeleriyle platformunuza uygun `libtdjson` kütüphanesini
   kurun. Gerekirse mutlak yolunu `TDLIB_LIBRARY_PATH` olarak tanımlayın.
2. Yerel, Git'e eklenmeyen `.env` içinde `TELEGRAM_API_ID`,
   `TELEGRAM_API_HASH` ve en az 32 karakter rastgele
   `TDLIB_DATABASE_MASTER_KEY` tanımlayın. Anahtarı kaybederseniz şifreli
   TDLib veritabanını yeniden yetkilendirmeniz gerekir.
3. Önce yalnızca durumu yoklayın:

   ```sh
   .venv/bin/python scripts/tdlib_account.py --tenant-id 1 --account-id 1
   ```

4. Yeni veya özellikle geçişe ayrılmış hesapta etkileşimli giriş için aynı
   komuta `--login` ekleyin. Giriş kodu ve 2FA parolası ekranda gizli alınır;
   komut satırı argümanına yazılmaz. Bu işlem eski worker'ı durdurmaz ve
   mesaj göndermez.

Bu makinede Homebrew ile TDLib `1.8.71` kuruldu. Gerçek native JSON arayüzünde
`getAuthorizationState` ve temiz kapanış doğrulandı. Hesap girişine
geçilmedi: `.env` içinde `TDLIB_DATABASE_MASTER_KEY` henüz yok. Kurulum
`ca-certificates` paketini yükseltti ve `openssl@4` bağlantısını etkinleştirdi;
diğer yerel uygulamalar için bu Homebrew değişikliğini ayrıca izleyin.

`data/runtime/tdlib/tenant-<id>/account-<id>` dizinleri tenant izolasyonunu
sağlar. Bu yol `.gitignore` kapsamındadır. Telefon/e-posta gibi yeni Telegram
yetkilendirme durumları gerekirse ayrıca ele alınmalıdır; desteklenmeyen
durumda işlem durur.

## Geri alınabilir eski dosya yedeği

11 Aralık 2026'da yalnızca zaten `archive_old_launchers/`,
`archives/old_bot_systems/` ve `archives/old_dashboards/` altında olan,
çalışan worker'larca çağrılmayan 19 takipli dosyanın mevcut çalışma kopyası
`backups/tdlib_legacy_20261211.tar.gz` içine alındı. SHA-256:

`be00d01a49cf247862d695cf6d5b3f2cababf85ea2bb4a37202887feced8f61d`

Yedek yereldir ve Git tarafından yok sayılır. Dosyalar **silinmedi veya
taşınmadı**; belirsiz kullanım durumundaki diğer eski kod korunmuştur.
Geri yüklemeden önce arşivi `tar -tzf backups/tdlib_legacy_20261211.tar.gz`
ile inceleyin; geri yükleme mevcut dosyaların üzerine yazabileceğinden ayrı
bir boş dizine açın.

## Sonraki geçiş kapıları

1. `libtdjson` kurulumu ve yeni test hesabında yetkilendirme.
2. TDLib güncellemelerini mevcut inbound-DM işleyicisinin arayüzüne uyarlama;
   Telethon ile eşdeğer davranışı test etme.
3. Tenant başına tek aktif taşıyıcı kilidi, durdur/devret/geri dön akışı ve
   ayrı TDLib worker yaşam döngüsü.
4. Gruptaki yazma yetkileri, Business olayları ve Stars ödeme eşdeğerliği
   doğrulanmadan bu yolları TDLib'e taşıma. Özellikle Stars lisansı yalnızca
   doğrulanmış ödeme bildirimiyle açılmaya devam etmelidir.

Kaynaklar: [TDLib başlangıç](https://core.telegram.org/tdlib/getting-started),
[TDLib JSON C arayüzü](https://core.telegram.org/tdlib/docs/td__json__client_8h.html).
