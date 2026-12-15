# Lale AI — Telethon user-client

Bu sürüm Bot API kullanmaz. Telethon üzerinden kendi Telegram kullanıcı hesabınızla oturum açar. İlk test için **SiyahKare hesabı + Kayıtlı Mesajlar + manuel `!lale` tetikleyicisi** şeklinde sınırlandırılmıştır.

Python 3.9 veya üzeri gerekir.

Lale her cevabın ilk balonunu `Lale AI ·` etiketiyle gönderir. Bu etiket, kullanıcı hesabından yazsa bile mesajın yapay zekâ tarafından üretildiğini görünür tutar.

## 1. Telegram API bilgileri

1. [my.telegram.org](https://my.telegram.org) adresinde SiyahKare hesabının telefon numarasıyla giriş yapın.
2. **API development tools** bölümünden bir uygulama oluşturun.
3. `api_id` ve `api_hash` değerlerini alın. `api_hash` ve Telethon `.session` dosyası hesap erişimi sağlayabilen sırlardır; kimseyle paylaşmayın.

## 2. Kurulum

```bash
cd "/Users/onurmutlu/Documents/Codex/2026-09-02/b/outputs/lale-telethon"
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Bu uygulama `.env` dosyasını otomatik okumaz. Değerleri terminale güvenli biçimde aktarmanın basit yolu:

```bash
set -a
source .env
set +a
python run.py
```

İlk çalıştırmada Telethon, Telegram doğrulama kodunu ve hesabınızda açıksa iki aşamalı doğrulama parolasını terminalde ister. Oturum daha sonra `.sessions/lale_siyahkare.session` dosyasında saklanır.

## 3. İlk güvenli test

`.env` içinde bunları koruyun:

```text
TELEGRAM_EXPECTED_USERNAME=siyahkare
TELEGRAM_ALLOWED_CHAT=me
LALE_MODE=manual
LALE_TRIGGER=!lale
```

Telegram’da SiyahKare hesabının **Kayıtlı Mesajlar** sohbetine sırayla şunları yazın:

```text
!lale merhaba
!lale evet, 18 yaşındayım
!lale bugün biraz yoruldum
!lale durum
!lale reset
```

Manual mod yalnızca `!lale` ile başlayan, sizin gönderdiğiniz mesajları işler. Diğer sohbetleri ve normal mesajları görmezden gelir.

## Tek bir gerçek sohbette test

Önce manuel modda kalın. `TELEGRAM_ALLOWED_CHAT` değerini karşı tarafın kullanıcı adı veya sayısal sohbet kimliği yapın:

```text
TELEGRAM_ALLOWED_CHAT=@izin_verilen_kullanici
LALE_MODE=manual
```

O sohbette gönderdiğiniz `!lale ...` mesajları Lale’ye gider. Cevaplar aynı kullanıcı hesabından, açık `Lale AI ·` etiketiyle gönderilir.

## Otomatik mod

Otomatik mod izinli sohbette gelen her metin mesajına cevap verir. Yanlışlıkla etkinleşmemesi için iki ayrı ayar gerekir:

```text
LALE_MODE=auto
LALE_AUTO_MODE_CONFIRM=I_UNDERSTAND
```

İlk testte otomatik modu kullanmayın. Etkinleştirirseniz yalnızca karşı tarafın bunu bildiği ve onayladığı bir test sohbetinde kullanın. Uygulama kendiliğinden yeni sohbet başlatmaz ve izinli sohbet dışında hiçbir mesaja cevap vermez.

## Kontroller

```bash
python -m unittest discover -s tests -v
python -m py_compile run.py lale_telethon/*.py
```

## Önemli güvenlik notları

- `.session`, `TELEGRAM_API_HASH`, doğrulama kodu, iki aşamalı doğrulama parolası ve `OPENAI_API_KEY` değerlerini paylaşmayın.
- Session dosyasını Git’e, buluta veya mesajlaşma uygulamasına yüklemeyin.
- Otomasyonu yüksek hacimli mesaj, istenmeyen ileti veya insan taklidi için kullanmayın.
- User-client otomasyonu Telegram hesabınız açısından risk taşıyabilir; Telegram API koşullarına ve alıcıların rızasına uyun.
- Hafıza uygulama belleğindedir ve yeniden başlatıldığında sıfırlanır. OpenAI Responses API’deki saklama davranışı ayrıca geçerlidir.
