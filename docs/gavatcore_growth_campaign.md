# GavatCore: günlük 5 yeni ücretli müşteri kampanyası

## Teklif ve satış akışı

Ana teklif: bot lisansı 2.990 Telegram Stars / 30 gün. Hazır grup mesajları,
seçili gruplara yayın, DM ilk yanıtı ve hizmet menüsü. İsteğe bağlı Grok AI
yanıt eklentisi 14.990 Stars / 30 gün. ChatGPT şu an etkin olmadığı için kampanya
çalışan bir özellik olarak ChatGPT vaat etmez. Kazanç garantisi veya yapay kıtlık yok.

Baron'un mevcut seçili, izinli ve yazılabilir grubu → dokuz değer önerisinden biri →
gruba ve mesaja özel `t.me/GawatBabaBot?start=gc_...` bağlantısı → kullanıcı botu
başlatır → fiyat ve üç adımlı kurulum yanıtı → MiniApp hesap bağlantısı → lisans
seçimi → Telegram tarafından doğrulanmış Stars ödemesi → 30 günlük etkinleştirme.

Ürün tanıtım kampanyası kurulduğunda Baron'un bu yayın akışı satış metinlerini
kullanır; persona bankası ve müşterilerin şablonları değiştirilmez. Kampanya
duraklatıldığında bu akış persona mesajlarına kendiliğinden geri dönmez.
MiniApp: **Baron → GavatCore Satış Kampanyası**.

## İlk uygulama

- Günlük hedef: **5 yeni ücretli müşteri**, Europe/Istanbul takvimi.
- Başlangıç penceresi: 00:00–24:00; saat kaynaklı duraklama yoktur.
- Grup başına asgari aralık: 240 dakika; günlük en fazla 1 tanıtım.
- Baron'un kendi JSON mesajları “Kızlar DM” bitişiyle satış metinleri arasında
  grup bazında dönüşümlü kullanılır; aynı günlük gönderim hakkını paylaşırlar.
  Hazır mesajdan kaynaklanan DM, takipli satış bağlantısı başlangıcı sayılmaz.
- Farklı uygun gruplar arası boşluk 240 saniyedir; yeni bir paralel gönderici açılmaz.
- Zamanı en önce gelmiş grup önce işlenir; uzun listenin sonundaki gruplar
  listedeki ilk grupların tekrarları yüzünden sürekli geride kalmaz.
- Baron panelinde daha uzun süre ayarlıysa uzun süre uygulanır. Sırayla gönderim
  nedeniyle gerçek grup aralığı daha uzun olabilir; bu bir dakiklik garantisi değildir.
- Kampanya dokuz mesajı grup bazında döndürür: deneme, zaman kazanma, DM menüsü,
  yayın kontrolü, müşteri/ekip ayrımı, AI seçeneği, kurulum kolaylığı ve şovcu/
  grup yöneticisi odaklı iki varyant. Başarı elde edilmeden bir
  varyantın daha iyi olduğu iddia edilmez.
- FloodWait geldiğinde Telegram'ın bekleme süresi uygulanır. Gönderim öncesi
  ayrılmış kayıtlar ağ sonucu belirsizse yeniden gönderilmez ve günlük limite sayılır.
- Hedef geride kalınca sıklık veya hedef gruplar kendiliğinden artırılmaz.

## Satış hedefinin hesabı

5 satış için gereken ilgili bot başlangıcı = `5 / dönüşüm oranı`.
%2 varsayımında 250, %5 varsayımında 100, %10 varsayımında 50 başlangıç gerekir.
Bunlar ölçülmüş oran değildir. Başlangıç verisinde 3 tenant, 2 bot ve sıfır
doğrulanmış ödeme vardı; günde 5 satışın elde edileceği henüz kanıtlanmış değildir.
5 temel lisans 14.950 brüt Stars eder; çekilebilir net gelir olarak sunulmaz.

İlk 72 saat: kaynak başına gönderim, bot başlangıcı, fatura denemesi ve doğrulanmış
satışı karşılaştır. Başlangıç azsa hedef kitlenin uygunluğunu ve ilk cümleyi;
başlangıç var fatura yoksa hesap bağlama adımını; fatura var ödeme yoksa ödeme
hatalarını ve teklifi iyileştir. Aynı anda tek değişken değiştir. Düşük örneklemde
otomatik kazanan seçme. Bu değerlendirme planıdır; ayrıca zamanlanmış analiz görevi kurulmamıştır.

## Ölçüm kuralları

- Bot başlangıcı yalnızca gerçek Telegram özel `/start` olayıyla kaydedilir;
  link görüntülenmesi veya tıklanması ölçülmez.
- İlk kaynak 7 gün korunur. Fatura oluşturulduğunda kaynak faturaya sabitlenir;
  sonraki ziyaret mevcut faturayı başka gruba taşımaz.
- Yeni müşteri: tenant'ın ilk başarılı `bot_subscription` Stars ödemesi. Aynı
  müşterinin yenilemesi veya ikinci botu hedefi yeniden artırmaz. AI alımı sipariş
  ve brüt Stars toplamına eklenir; yeni müşteri hedefine eklenmez.
- Platform kredisi ve manuel lisans uzatmaları satış değildir.
- Fatura denemesi ödeme değildir. Telegram fatura bağlantısı üretilemezse de
  girişim kaydı bulunduğundan panel özellikle **fatura denemesi** yazar.
- Ödemeler, fatura ve alıcı doğrulanarak mevcut ödeme işleminden sayılır.
  Tekrarlanan/eşzamanlı ödeme bildirimi bir kez işlenir.
- Günlük başlangıç ve günlük ödeme farklı müşteri kohortları içerebilir; bunların
  oranı otomatik olarak dönüşüm oranı diye etiketlenmez.
- Stars rakamı brüttür. Otomatik iade mutabakatı henüz yoktur; iadeler için net
  gelir veya kâr raporu iddia edilmez.
- Kampanya raporu/yönetimi canlı veritabanı `super_admin` rolü ister; müşteri
  alanlarına başka grupların veya kişilerin bilgisi açılmaz.

## İncelemeye dayanan sonraki geliştirme sırası

1. **Müşteri için düzenli yayın:** `launchers/tenant_bot_worker.py` şu anda
   tek seferlik yayın işleri işler. Şablonlarda süre bulunması tek başına düzenli
   yayın anlamına gelmez. Baron dışındaki müşteriler için açık etkinleştirmeli,
   kalıcı takvim ve tenant bazlı günlük limit eklemek ürünün ilk önceliğidir.
2. **Kurulum darboğazı:** satın alma bağlı bot gerektiriyor. Telefon → kod → 2FA
   aşamalarının tamamlanma/terk olaylarını sır içermeden ölç; kurulumun hangi
   adımında kayıp olduğunu görünür yap. Bu değişiklikte basit sonraki-adım kartı eklendi.
3. **Ödeme operasyonu:** `/paysupport`, iade defteri ve Telegram Stars mutabakatı;
   ödeme durumu ile lisans/iadeyi birlikte yönet. Gelir raporunu sonra netleştir.
4. **Tek ürün kataloğu:** fiyat ve özellikleri API, bot metni, MiniApp ve kampanya
   için tek kaynaktan üret. Bugün fiyatlar birden çok dosyada bulunuyor.
5. **Tek yayın mimarisi:** Baron SQLite/JSON, tenant iş kuyruğu ve eski announcement
   servislerini tek tenant kapsamlı iş kuyruğuna taşı; çift worker kilidi ve
   hatayla biten kampanya görevi için yeniden başlatma/uyarı ekle.
6. **İşletim güvenilirliği:** şifreli oturum saklama, otomatik yedekleme ve geri
   yükleme denemesi, PostgreSQL geçiş planı, bağımlılık sürümlerinin sabitlenmesi.
   Testlerde mevcut Starlette TestClient / httpx sürüm uyuşmazlığı görüldü;
   kampanya API testleri desteklenen ASGITransport ile çalıştırılıyor.

Bu belge canlı MiniApp/API, lisans veritabanı, ödeme botu, Baron ve müşteri worker
akışlarının incelemesidir; eski arşivlerdeki tüm projelerin tam denetimi değildir.

Telegram kaynakları:
- https://core.telegram.org/bots/features#deep-linking
- https://core.telegram.org/bots/payments-stars
