# GawatBaba: yerel özel sohbet CRM pilotu

**Hedef:** Aynı müşterinin önceki konularını hatırlatmak ve gerektiğinde
temsilciye açık konuları gösteren bir kart vermek. Model eğitimi, Telegram
bağlantısı ve gerçek müşteri arşivlerinin aktarımı bu pilotta yapılmaz.

## Akış

1. Host, doğrulanmış Telegram hesabını müşteri UUID'sine ve sohbeti oturum
   UUID'sine eşler. Bu değerler mesaj metninden alınmaz. Bir oturum ikinci
   müşteriye bağlanamaz. Her kuruluş ve bot/persona için ayrı özel SQLite
   dosyası kullanılır.
2. Otomasyon ilk temasta açıklanır. Özel sohbet kişiselleştirmesi varsayılan
   kapalıdır. Host müşteriye saklanan alanları ve süreleri **önceden** açıklar;
   `/hatirla` açık seçimle, `/unut` silme isteğiyle çalışır. Özel yanıtın mevcut
   yaş ve izin denetimleri geçerlidir.
3. Sisteme kabul edilen özel mesaj yerelde konu ve niyet sinyalleri çıkarır.
   Duygu sinyali sadece o yanıtın tonunu etkiler; kalıcı kişi puanı, satış
   baskısı veya psikolojik profil üretilmez. Destek, iade, sipariş, fiyat ve
   başvuru gibi konular küçük bir kartta görülür. Bunlar tahmindir; sipariş veya
   iade işleminin tamamlandığına kanıt değildir.
4. Yerel model yalnızca son 12 temizlenmiş mesaj ve açık konu başlıklarını alır.
   Aynı makinedeki OpenAI-uyumlu servis `127.0.0.1` üzerinden çağrılır; internet
   vekili ve yönlendirme yoktur. **Model sunucusunun kendisi de** telemetrisiz,
   erişim kontrollü ve çıkış ağı kapalı çalıştırılmalıdır. Yerel servis
   yanıt vermezse buluta düşmez. Normal ve özel kanallar arasında geçmiş taşınmaz.
5. `/ekip` veya açık temsilci isteğinde otomasyon bekler. Görüşmeyi devralan
   yetkili, sadece doğru müşterinin konu başlıklarını görür; ham sohbet
   tüm ekibe veya analize açılmaz. Devir sırasında üretilen hazır bot yanıtı
   atılır. Canlı host teslim öncesi son durum kontrolü ve oturum olay sırası
   sağlamalıdır.

## Önceki sohbetlerden kontrollü aktarım

`CustomerStore.import_history` yalnız o müşteriye ait, operatörce seçilmiş ve
aktarımı ayrıca onaylanmış olayları kabul eden yerel bir giriş noktasıdır.
Ham sohbetleri Telegram'dan kendi başına toplamaz. Her olayın sabit rastgele
UUID'si ve orijinal zamanı vardır; tekrar yüklemek kopya üretmez. Önceki açık/kapalı
konu yeni olayların üzerine yazılmaz. Bir olay 14 günden eskiyse mesaj metni
aktarılmaz; 30 güne kadar yalnız uygun konu başlığı değerlendirilir. 30 günü
aşan olaylar atlanır. Doğrulanmamış hesabın arşivi aktarılmaz.

Mesaj metni en çok 14 gün, konular en çok 30 gün sorgulara dahil edilir. Fiziksel
temizlik için host düzenli `prune()` çalıştırmalı. SQLite kendi başına şifreli
değildir; özel dizin, şifreli disk ve yedek saklama politikası gerekir.
Yaygın e-posta/telefon/IBAN/şifre kalıpları maskelenir, ancak bu bütün kişisel
bilgileri tespit eden bir garanti değildir. Kayıtları genel loga, başka sağlayıcıya
veya model eğitimi dışa aktarımına koyma.

Hasta profili ya da duygu sınıflandırma gibi özellikler yoktur; bu modül bir
servis bağlamı hafızasıdır. Onaylı kurmaca düzeltmelerin aday LoRA eğitimine
gönderilmesi önceki ayrı akışta kalır. Uygulama bot seviyesinde yeni bir yanıtı
hatırlar; model ağırlıklarını özel görüşmelerden güncellemez.

## Doğrulama

```sh
python -m unittest discover -s tests/unit -p 'test_gawatbaba_*.py'
```

Testler iki farklı müşteri, aynı müşterinin yeni oturumu, izinsiz hafıza,
sonradan silme, devir ve kart erişimi, kontrollü arşiv aktarımı ve ağ hedefi
ayrımını kurmaca verilerle kontrol eder. Gerçek Qwen servisi ve Telegram
yetkilendirmesi henüz bu testin kapsamı dışında.
