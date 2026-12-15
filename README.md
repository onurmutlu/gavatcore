# GAVATCore

GAVATCore, Telethon tabanlı Telegram istemcileri ve AI destekli gelen-DM
yanıtları için geliştirilmiş bir Python projesidir. Güncel ve desteklenen çalışma
yolu ASİL BARON servisidir; eski deneyler ve launcher'lar geriye dönük inceleme
için depoda tutulur, üretim giriş noktası değildir.

## Desteklenen giriş noktası

```bash
./scripts/start_baron.sh
```

Bu komut `asil_baron_launcher.py` üzerinden yalnızca `@SiyahKare` hesabını
başlatır. Session içindeki kullanıcı adı beklenen hesapla eşleşmezse servis
handler kaydetmeden kapanır. Aynı session'ı ikinci bir GavatCore sürecinin
açmasını önleyen süreç kilidi vardır.

Önce salt-okunur doğrulama yapmak için:

```bash
.venv/bin/python asil_baron_launcher.py --verify-only
```

Telegram gruplarını mesaj göndermeden tarayıp `.env` dosyasına yazmak için:

```bash
.venv/bin/python asil_baron_launcher.py --sync-groups
```

İlk Telegram girişi gerekiyorsa:

```bash
.venv/bin/python asil_baron_launcher.py --login-only
```

Telegram doğrulama kodu ve 2FA parolası yalnızca yerel terminale girilmelidir.

## Kurulum

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
```

En az `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `OPENAI_API_KEY`,
`ASILBARON_PHONE` ve `ASILBARON_EXPECTED_USERNAME` alanlarını yerel `.env`
dosyasında yapılandırın. `.env` ve Telegram session dosyaları Git'e alınmaz.

## DM davranışı

- Yalnızca kullanıcı tarafından başlatılmış özel mesajlar işlenir.
- İlk mesajda AI kullanımı açıklanır; kullanıcı `/ai_on` ile onay verir.
- `/ai_off` otomatik yanıtları kalıcı olarak kapatır.
- `/davet`, yalnızca `ASILBARON_INVITE_URL` ayarlıysa grup bağlantısını döndürür.
- Bot hesapları, boş/aşırı uzun mesajlar ve saatlik sınırı aşan istekler atlanır.
- OpenAI erişilemezse persona dosyasındaki 30 yerel yanıttan biri kullanılır.
- Girdi ve çıktı moderasyondan geçirilir.

## Grup dizini ve duyurular

`--sync-groups` şu alanları günceller:

- `ARAYIS_SOURCE_GROUP_IDS`: adı ARAYIŞ desenleriyle eşleşen gruplar.
- `INVITE_DESTINATION_GROUP_IDS`: açıkça yapılandırılmış davet hedefleri.
- `ADMINISTERED_GROUP_IDS`: hesabın yönetici/kurucu olduğu gruplar.

Keşif, gönderim izni değildir. Duyuru servisi varsayılan olarak kapalıdır ve
yalnızca grup yöneticilerinin izin verdiği ID'ler
`ANNOUNCEMENT_APPROVED_GROUP_IDS` alanına elle yazıldığında çalışır. Ayrıca:

- hedefin keşfedilmiş bir ARAYIŞ grubu olması gerekir;
- en fazla 10 grup kabul edilir;
- aynı gruba en fazla 24 saatte bir mesaj gönderilir;
- gruplar arasında en az 120 saniye vardır;
- Telegram `FloodWait` döndürürse tüm duyuru döngüsü durur.

Bu sınırlar spam filtresi aşmak için değil, izinli duyuruları düşük hacimde
tutmak içindir. İzinsiz toplu mesaj ve kullanıcıları gruplardan çekip DM atma
akışları desteklenmez.

## Proje yapısı

```text
asil_baron_launcher.py                  # Güncel CLI giriş noktası
services/telegram/asil_baron/           # DM, grup dizini ve duyuru servisi
data/personas/asil_baron.json           # Persona ve 30 fallback yanıt
data/runtime/                            # Git dışı çalışma durumu ve kilitler
sessions/                                # Git dışı Telethon session dosyaları
scripts/start_baron.sh                   # Tek hesap başlatma komutu
tests/test_asil_baron_dm_handler.py      # Odaklı güvenlik ve davranış testleri
docs/asil_baron_dm.md                    # Ayrıntılı kullanım notları
```

Diğer ana dizinler:

- `core/`, `services/`, `character_engine/`: mevcut uygulama modülleri.
- `gavatcore-api/`: ayrı FastAPI uygulaması.
- `gavatcore_panel/`: Flutter yönetim paneli.
- `archives/`, `archive_old_launchers/`, `launchers/`, `utilities/`: eski veya
  deneysel akışlar; yeni Telegram servisini başlatmak için kullanılmamalıdır.
- `b/`: bağımsız analiz çıktıları; ana uygulamanın parçası değildir.

## Test

```bash
.venv/bin/python -m pytest tests/test_asil_baron_dm_handler.py -q
```

Tüm depo tarihsel modüller de içerdiği için, üretim öncesinde önce odaklı test
paketi çalıştırılmalıdır. Eski modüllerin kademeli ayrıştırılması için `docs/`
altındaki mimari raporlar referans olarak kalır.
