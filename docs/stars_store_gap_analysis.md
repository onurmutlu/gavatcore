# Telegram Stars mağazası: uygulama durumu ve yayın kontrolü

## Uygulanan akış

- Her satıcı hesabına ait public mağaza ve MiniApp bağlantısı:
  `/miniapp/shop.html?store=<slug>`.
- Ürün kataloğu: Stars fiyatlı dijital metin/dosya ürünleri ve 30 günlük VIP
  üyelikler. Satıcı ürünleri düzenleyebilir, satışını durdurabilir ve opsiyonel
  stok adedi tanımlayabilir; sınırlı stok sipariş sırasında atomik rezerve edilir.
  Yalnızca aktif ve stokta olan ürünler public katalogda listelenir.
- Alıcı checkout kimliği Telegram MiniApp `initData` üzerinden backend'de
  doğrulanır. Fiyat ve ürün bilgisi istemciden kabul edilmez.
- Sipariş, XTR Stars faturası ve başarılı ödeme doğrulaması; tekrar gelen ödeme
  güncellemelerinde idempotent işleme.
- Başarılı ödeme sonrası dijital teslimat veya tek kullanımlık, süreli VIP daveti.
  VIP yenilemesi yeni, tek seferlik satın almadır; süre mevcut üyeliğin sonuna
  eklenir ve otomatik tahsilat yapılmaz.
- Üyelik bitişinden üç gün önce, alıcıya tek seferlik Stars yenileme faturası
  gönderilir. Başarısız gönderimler yeniden denenir; fatura bağlantısı tekrar
  kullanılır ve eskiyen faturanın yerine yenisi oluşturulur.
- Alıcı sipariş geçmişi Telegram `initData` ile doğrulanarak birden fazla
  oturum/cihazdan görüntülenir. VIP davet bağlantısı ve üyelik bitişi gösterilir.
  Tekil sipariş erişim token'ı query string yerine
  `X-Order-Access-Token` başlığında taşınır.
- Satıcı panelinde ürün/mağaza yönetimi, sipariş listesi, iade başlatma ve audit
  kaydı. Telegram iadesi sonrası VIP erişimini geri alma denenir.
- Teslimat hataları kaydedilir ve worker tarafından yeniden denenir. Süresi biten
  VIP erişimleri worker tarafından geri alınır; başarısız işlemler yeniden
  denenmek üzere saklanır.
- Destek iletişimi, iade politikası ve kullanım koşulları mağaza bazında
  yapılandırılır. Bu alanlar checkout ön koşuludur.

## Henüz çözülmemiş / canlı öncesi gerekenler

1. **Yasal sayfalar:** Satıcının iade/kullanım metinleri gösterilir. Ayrı gizlilik
   bildirimi, işletme/itiraz bilgileri ve metinlerin hukuki uygunluğu satıcı
   tarafından tamamlanmalıdır.
2. **Satıcı altyapısı:** Her satıcı için ayrı sekreter bot tokenı,
   kullanılabilir Business bağlantısı, VIP kanalında yönetici/davet yetkisi,
   kalıcı veritabanı ve sürekli çalışan, hesap kapsamı kısıtlı worker gerekir.
3. **Telegram update dağıtımı:** Worker `getUpdates` ile ödeme güncellemelerini
   alır. Aynı botta webhook etkinse çakışma olabileceği için dağıtım öncesi
   webhook/polling ayarı doğrulanmalıdır.
4. **Üretim testi:** Telegram Stars ile gerçek düşük tutarlı test alımı, teslimat,
   VIP erişim süresi/geri alma ve iade akışı gerçek bot ve kanal üzerinde
   doğrulanmadı. Otomasyon testleri gerçek tahsilat veya üretim yapılandırması
   yerine geçmez.
5. **İşletim:** Yedekleme/geri yükleme, log ve başarısız teslimat/iade
   alarmları, destek ve itirazların yanıtlanacağı süreç üretimde tanımlanmalıdır.

## Yayın kararı

Otomasyon testi geçen kod canlı Telegram'a henüz yayınlanmış değildir. Canlıya
geçmeden önce hedef bot, public HTTPS URL/hosting, worker ve veritabanı ortamı,
satıcı bot tokenı ve Telegram update yöntemi netleştirilmeli; gerçek ödeme/iade
senaryoları kontrollü biçimde test edilmelidir. Bot tokenı veya müşteri verisini
değişiklik/test için üçüncü taraflara aktarmayın. Telegram'da yayın ancak
kullanıcının açık son onayıyla yapılmalıdır.

## Odaklı doğrulama

```bash
.venv/bin/python -m pytest \
  tests/test_creator_store.py \
  tests/test_seller_secretary.py \
  tests/test_product_catalog.py \
  tests/test_telegram_business.py \
  tests/test_account_dm_api.py -q
```
