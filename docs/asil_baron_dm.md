# ASİL BARON Telethon servisi

## Panelden persona yönetimi

Özel Baron worker paneldeki `is_enabled` ve `gpt_enabled` anahtarlarını canlı
okur. AI yanıtı için ikisi de açık olmalıdır. Kontrol mesaj alınırken, model
çağrısından önce ve her yanıt parçası gönderilmeden önce tekrarlanır. Ayarlar
okunamazsa yanıt engellenir. Gelen veya hesap sahibinin yazdığı `/ai_off`, o
sohbetin bekleyen görevini iptal edip kalıcı kapatma tercihini kaydeder.
`/ai_on` paneldeki genel kapatmayı geçersiz kılamaz. Komut onayları AI yanıtı
değildir; `/ai_off` için tek kapatma onayı gönderilebilir. Telegram'a zaten
teslim edilmiş bir mesaj bu işlemle geri alınmaz. Grup yayını ayrı kalır.

`launchers/asil_baron_dm_worker.py` ile çalışan özel Baron hesabı, her AI
yanıtından önce kendi bot/tenant kaydının `tenant_bot_dm_settings.custom_prompt`
alanını okur. MiniApp → AI/DM → Asil Baron → Kendi persona promptun alanından
değiştirilebilir; kayıt sonrası yeniden başlatma gerekmez. Eski JSON promptu ve
hazır üslup örnekleri bu metne eklenmez. Alan boşaltılırsa nötr persona kullanılır;
veritabanı okunamıyorsa eski personaya dönmek yerine o AI yanıtı atlanır.

İlk yayınlanan 3.770 karakterlik metnin kaynak kopyası
`data/personas/baron_panel_prompt.txt` dosyasındadır. Canlı kaynak veritabanıdır;
bu dosya paneldeki sonraki düzenlemeleri otomatik olarak ezmez.

Metin; `data/personas/{baron,asil_baron}.json`,
`data/profiles/{baron,asil_baron}.json`,
`character_engine/character_config/baron.json`, `config/baron_messages.json`
ve eski Baron handler talimatlarındaki üslup bilgileri birleştirilerek hazırlandı.
Eski ödeme bilgileri, doğrulanmamış biyografi, aldatıcı kimlik ve güncel olmayan
satış vaatleri aktarılmadı. Grup yayın mesajları ve diğer tenantların ayarları
değiştirilmedi. Mevcut sağlayıcı/moderasyon davranışı korunur.

Servis yalnızca gelen özel mesajları işler. Kullanıcıları grup katılımcı
listelerinden çekmez, kendiliğinden DM başlatmaz ve keşfedilen grupları otomatik
duyuru listesine eklemez.

## Komutlar

```bash
# Hesabı ve grupları salt-okunur doğrula
.venv/bin/python asil_baron_launcher.py --verify-only

# Session yoksa yerel terminalde giriş yap
.venv/bin/python asil_baron_launcher.py --login-only

# ARAYIŞ, davet hedefi ve yönetilen grup ID'lerini .env'e yaz
.venv/bin/python asil_baron_launcher.py --sync-groups

# Canlı gelen-DM servisi
./scripts/start_baron.sh
```

Bakım komutları, çalışan bot SQLite session dosyasını kilitliyor olsa bile
session'ın geçici bellek kopyasını kullanır. Canlı servis ise aynı session için
ikinci GavatCore sürecini süreç kilidiyle reddeder.

## DM izni ve davet

Varsayılan `ASILBARON_DM_REQUIRE_OPT_IN=true` değeridir. İlk gelen mesajda
kullanıcıya AI destekli yanıt bilgisi bir kez gösterilir. `/ai_on` onayı yerel
`data/runtime/asil_baron_dm_state.json` dosyasında kalıcı tutulur; `/ai_off`
yanıtları kapatır.

Grup bağlantısı konuşmanın arasına otomatik serpiştirilmez. Kullanıcı `/davet`
yazarsa `ASILBARON_INVITE_URL` değeri gönderilir. Davet grubu özel ise geçerli
bir yönetici davet bağlantısı bu alana elle yazılmalıdır.

## Grup senkronizasyonu

`--sync-groups` mevcut Telegram oturumundan aşağıdaki alanları günceller:

```text
ARAYIS_SOURCE_GROUP_IDS=
ARAYIS_SOURCE_GROUP_USERNAMES=
INVITE_DESTINATION_GROUP_IDS=
INVITE_DESTINATION_GROUP_USERNAMES=
ADMINISTERED_GROUP_IDS=
ADMINISTERED_GROUP_USERNAMES=
```

Başlık eşleşmeleri `ARAYIS_SOURCE_PATTERNS` ve
`INVITE_DESTINATION_PATTERNS` ile kontrol edilir. Güncel davet kullanıcı adı
veya ID'si `INVITE_DESTINATION_IDENTIFIERS` üzerinden ayrıca çözümlenir.
Telegram'da bulunmayan bir kullanıcı adı için ID uydurulmaz; uyarı yazılır ve
değer boş bırakılır.

## İzinli duyurular

Duyurular varsayılan olarak kapalıdır. Yalnızca grup yöneticisi izni alınmış
gruplar için aşağıdaki iki ayar birlikte yapılmalıdır:

```text
ANNOUNCEMENT_ENABLED=true
ANNOUNCEMENT_APPROVED_GROUP_IDS=-100...
```

Onaylı ID'nin ayrıca `ARAYIS_SOURCE_GROUP_IDS` içinde olması zorunludur. Servis
en fazla 10 hedefe, grup başına 24 saatte en fazla bir kez ve gruplar arasında
en az 120 saniye bırakarak gönderir. `FloodWait` tüm döngüyü durdurur.

## Test

```bash
.venv/bin/python -m pytest tests/test_asil_baron_dm_handler.py -q
```
