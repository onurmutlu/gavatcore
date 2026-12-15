# GavatCore SaaS satış ve duyuru paketi

## Satılan ürün

Fiyatların çalışan sistemdeki tek kaynağı `core/product_catalog.py` dosyasıdır.
MiniApp, bot karşılama mesajı ve kampanya metinleri bu katalogdan fiyat alır.
Fiyat değişikliği gerçek ödeme alacak bot yeniden yayımlanmadan canlı teklif olarak
kabul edilmemelidir.

| Ürün | Süre | Stars | Koşul |
| --- | ---: | ---: | --- |
| Giriş denemesi | 7 gün | Ücretsiz | Uygun bağımsız hesapta bir kez |
| Bot lisansı | 30 gün | 2.990 | Bağlı hesap için temel lisans |
| Grok AI eklentisi | 30 gün | 14.990 | Temel lisansa ek; ChatGPT etkin değil |

Ücretli lisanslar otomatik yenilenmez. Ödeme yalnızca Telegram Stars (`XTR`)
faturası, eşleşen ödeyen/tutar ve Telegram `successful_payment` sonrasında lisansı
etkinleştirir. Platform kredisi Stars veya satış değildir. İçerik üreticisinin
ücretli medya gelirleri kendi botunda kalır; bu SaaS lisans gelirine karıştırılmaz.

## Satış hunisi

1. İzinli hedef kitle GavatCore tanıtımını görür.
2. Kullanıcı `@GawatBabaBot` bağlantısını açar. Grup kampanyası kendi kaynak
   bağlantısını üretir; manuel duyuru genel `start=pricing` bağlantısını kullanır.
3. MiniApp'te kapsam ve uygun deneme koşulu görülür; hesap bağlanır.
4. Sahip/yönetici Stars faturasını açar. Fatura denemesi ödeme sayılmaz.
5. Telegram ödeme bildirimi doğrulanır; lisans bitişi mevcut kalan süreden sonra
   uzatılır. Yenileme yeni müşteri satışına tekrar sayılmaz.
6. Panelde başlangıç, fatura denemesi, doğrulanmış ödeme ve iadeler ayrı izlenir.

## Kampanya ve duyuru ilkeleri

`core/growth_campaign.py` içindeki dokuz kampanya metni otomatik akışın
varyantlarıdır. Yönetim panelinde ayrıca üç **kopyalanabilir** duyuru bulunur:
lansman, kısa iş akışı, isteğe bağlı Grok AI. Kopyalama hiçbir gruba mesaj
göndermez. Genel duyurular yalnızca müşterinin kendi kanalında veya açıkça
duyuru izni verdiği toplulukta kullanılmalıdır; yeni hedefler kendiliğinden
eklenmez. Kazanç garantisi, gerçek olmayan indirim, sahte kıtlık veya etkin
olmayan ChatGPT vaadi kullanılmaz.

Önerilen ilk test: tek izinli kanalda lansman duyurusu; 72 saat boyunca bot
başlangıcı → fatura denemesi → doğrulanmış ilk bot lisansı ölçümü. Satış yoksa
önce teklif ve kurulum sürtünmesi incelenir, mesaj sıklığı artırılmaz. Stars
toplamı brüttür; Telegram çekilebilir bakiyesi veya nakit kârı değildir.

## Yayına geçiş kontrolü

- MiniApp `GET /api/catalog` ile güncel fiyatları gösteriyor mu?
- `@GawatBabaBot` canlı botunda `XTR` fatura, ön ödeme ve başarılı ödeme
  bildirimi test ortamında doğrulandı mı?
- Lisans açılması, yenileme ve iade kayıtları test edildi mi?
- Kampanyanın hedef grupları, izinleri, gerçek aralığı ve günlük sınırı panelde
  ayrıca incelendi mi? Veritabanında etkin olması tek başına yayın kanıtı değildir.
- `/paysupport` için gerçek destek ve itiraz akışı işletime alındı mı?

Bu dosya duyuru göndermez, kampanyayı açıp kapatmaz ve canlı ödeme oluşturmaz.
Telegram kaynağı: https://core.telegram.org/bots/payments-stars
