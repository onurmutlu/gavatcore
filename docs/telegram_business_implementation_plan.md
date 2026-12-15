# GavatCore Telegram Business / Secretary entegrasyon planı

> Ücretli medya gelir modeli bu eski kanal tasarımından satıcı başına ayrı
> sekreter botuna çevrildi. Güncel uygulama ve pilot adımları için
> [satıcı sekreter belgesine](seller_secretary_paid_media.md) bakın.

Tarih: 5 Ekim 2026. Durum: tasarım; bu doküman Business entegrasyonunu etkinleştirmez.

Kapsam güncellemesi: ücretli fotoğraf/video satışı Lara ve Geisha pilotunun
**ilk fazına dahildir**. Pilot yalnızca DM yanıtı çalışınca tamamlanmış sayılmaz.

## Önerilen karar

GawatBaba, müşterilerin Telegram hesaplarına bağlanan ortak DM asistanı olsun.
Grup yayını mevcut userbot taşıyıcısıyla devam etsin. Aynı yönetilen hesaba iki
bağlantı eklenebilsin; DM için aynı anda yalnızca bir taşıyıcı seçilsin.

Resmî doküman güncel akışı Secretary Mode adıyla anlatıyor. Kullanıcı erişilecek
sohbetleri Telegram'dan seçer. Bu bağlantı, kullanıcının üye olduğu tüm gruplara
onun adına yayın yapma yetkisi olarak yorumlanmamalıdır.
[Kaynak: Business Bots](https://core.telegram.org/bots/features#business-bots).

Güncel bağlantı dokümanına göre Premium zorunlu değil; bir kullanıcı hesabında
aynı anda tek Business bot bağlantısı bulunabiliyor. Başka asistandan geçişi panel
bu nedenle açıkça anlatmalı.
[Kaynak: Connected business bots](https://core.telegram.org/api/bots/connected-business-bots).

## Depodaki mevcut durum

- `telegram_miniapp_bot.py`: ortak bot Telethon ile çalışıyor; komutlar, kampanya
  başlangıcı ve Stars ödeme olayları burada. Business Raw handler kayıtları yok.
- `launchers/tenant_bot_worker.py`: telefon/session ile bağlı hesap için DM,
  ilk yanıt, hizmet menüsü, Grok ve tek seferlik grup yayını mevcut.
- `core/tenant_models.py`: `tenant_bots.phone` zorunlu; lisans süreleri, DM
  ayarları ve ödemeler `bot_id` ile bağlı. Business bağlantısını sahte telefon
  numarasıyla bu tabloya yerleştirmemeliyiz.
- `apis/miniapp_api.py`: hesap bağlama, rol kontrolü, lisans ve audit API'leri
  yeniden kullanılabilir; fatura hedefi şu anda bağlı bot gerektiriyor.
- `web/miniapp/index.html`: bağlantı sihirbazı ve AI/DM ekranı genişletilecek.
- Ortamdaki Telethon 1.43.2, `UpdateBotBusinessConnect`,
  `UpdateBotNewBusinessMessage`, `UpdateBotEditBusinessMessage`,
  `UpdateBotDeleteBusinessMessage`, `GetBotBusinessConnectionRequest` ve
  `InvokeWithBusinessConnectionRequest` tiplerini içeriyor. Bu, mevcut botu
  bütünüyle webhook mimarisine taşımadan pilot yapmamıza olanak veriyor.

## Müşteri deneyimi

1. MiniApp → Hesap bağla → **DM asistanını Telegram'dan bağla**.
2. Kısa yönerge: Telegram hesap ayarlarından GawatBaba'yı asistan olarak seç;
   erişeceği sohbetleri ve cevap yetkisini belirle. İstemci sürümüne göre menü adı
   değişebilir; desteklenmeyen bir ayarlar deep link'i uydurulmayacak.
3. Telegram bağlantı olayı geldikten sonra MiniApp **Bağlandı** gösterir.
4. Kullanıcı karşılama, hizmetler/fiyatlar, davet metni ve AI ayarını düzenler.
5. Mevcut lisans geçerliyse aynı hesapla kullanır; değilse 5000 Stars / 30 gün
   lisansı seçer. Grok AI 20000 Stars / 30 gün isteğe bağlı eklenti olarak kalır.
6. Grup yayını isteyen müşteri aynı hesap için mevcut userbot bağlantısını ekler.

DM-only bağlantıda GavatCore telefon doğrulama kodu veya 2FA parolası almaz.
Bu, bağlantı yönteminin ürün açısından en önemli kazanımıdır; dönüşümde ne kadar
artış sağlayacağını ölçmeden oran veya satış garantisi vermeyiz.

## Mimari ve veri modeli

İlk sürümde tek Telethon bot okuyucusuna Raw event adaptörü ekle. Mesajları mevcut
`events.NewMessage` ile alınmış gibi varsayma. İş mantığını taşıyıcıdan ayır:

`Telegram olayı → kalıcı inbox → tenant/hesap eşleştirme → DM işi → yanıt servisi → Business taşıyıcısı`

Önerilen tablolar:

| Tablo | Görev |
|---|---|
| `tenant_accounts` | Tenant, doğrulanmış hesap sahibi Telegram ID, görünen ad, seçili DM taşıyıcısı |
| `tenant_business_connections` | Hesap, ortak bot ID, bağlantı ID, DC, etkinlik, yetkiler, bağlantı nesli |
| `account_licenses` | Yönetilen hesap için temel/AI lisans hakları ve bitişleri |
| `business_update_inbox` | Tekrarlı olayları ayıklayan, işlenme durumunu koruyan olay kuyruğu |
| `account_dm_threads` | Sohbet kapsamı, son gelen mesaj, insan devralma, menü gönderilme durumu |
| `account_dm_jobs` | Kalıcı 30 saniyelik bekleme, bağlantı nesli, durum ve yeniden deneme zamanı |
| `creator_media` | Tenant/hesap sahibi, fotoğraf/video, özel depolama referansı, başlık, taslak/yayında durumu |
| `creator_offers` | İçerik sürümü, değişmez satış fiyatı, satıcı ve gelir alıcısı |
| `paid_media_publications` | Tekil gönderim isteği, teklif, hedef kanal/sohbet ve Telegram mesaj ID'si |
| `creator_sales_ledger` | Doğrulanmış işlem ve iade kayıtları; lisans/kredi defterinden ayrı |

Sohbet ve hafıza anahtarı `(tenant_id, account_id, connection_id, chat_id)` olsun.
Aynı ziyaretçinin Lara ve Geisha'ya yazması iki ayrı sohbet üretmeli. Yeni bağlantı
nesli eski bekleyen işlerin yanlış bağlantı üzerinden gönderilmesini engellemeli.

Sahiplik yalnızca Telegram'ın bildirdiği hesap sahibiyle, MiniApp'teki doğrulanmış
kullanıcı ve açık bağlantı talebi eşleştirilerek kurulmalı. İstemciden gönderilen
`tenant_id` veya bağlantı ID'si sahiplik kanıtı değildir. Kullanıcı birkaç çalışma
alanına üyeyse hedef alan bağlantı başlamadan seçilir; ilk üyeliğe otomatik atanmaz.
Henüz panel kaydı olmayan bağlantı sahibi doğrulanana kadar bekler.

Mevcut `tenant_bots` kayıtlarına `account_id` eklenir; şablonlar ve eski finansal
defterler yerinde kalır. Geçerli lisanslar kalan süre korunarak idempotent aktarılır.
Fatura API'si yeni hesap hedefini desteklerken bekleyen eski `bot_id` faturalarını
da çözmeye devam eder. Hem eski hem yeni yol aynı hak kaydını uzatır; çift hak veya
çift ücret üretmez. Süper yönetici kredi işlemleri aynı hesap katmanını kullanır.

## Telegram adaptörü

Bağlantı değişimlerini kaydet; bilinmeyen bağlantıyı resmî bağlantı sorgusuyla çöz.
MTProto gönderiminde `invokeWithBusinessConnection` ve bağlantının `dc_id` yönlendirmesi
gerekiyor. DC gönderimini ayrı taşıyıcı modülünde kapsülle ve pilotta doğrula.
Kurulu SDK tip desteği tek başına uçtan uca gönderim testi değildir.
[Kaynak: MTProto Business akışı](https://core.telegram.org/api/bots/connected-business-bots).

İç modelde yetkiyi `can_reply` olarak standartlaştır; Telethon `rights.reply`
alanını buna çevir. Eksik haklar kapalı kabul edilir. Bağlantı kapandığında işleri
iptal et; izin verilmemiş başka taşıyıcıya otomatik geçme.

Telegram'ın yanıt hakkı yakın zamanda gelen mesajı bulunan özel sohbetlerle
sınırlıdır; güncel dokümanda pencere 24 saattir. `can_read_messages` okundu
işaretleme hakkıdır. Gönderim öncesinde pencere ve güncel haklar tekrar kontrol edilir.
[Kaynak: BusinessBotRights](https://core.telegram.org/bots/api#businessbotrights).

## DM davranışı

- Varsayılan bekleme 30 saniye. Aynı sohbetteki gelen mesajlar tek bekleyen işte
  toplanır; yeniden başlatma işi kaybettirmez.
- Hesap sahibi kendisi yanıtladıysa bekleyen otomatik cevap iptal edilir. Botun
  kendi gönderdiği mesajlar insan yanıtı veya yeni müşteri mesajı olarak işlenmez.
- İlk uygun yanıtta tenant'ın hazır hizmet menüsü; devamında etkin ve lisanslıysa
  Grok. OpenAI şu an etkinleştirilmez.
- Düzenlenen mesaj, henüz gönderilmemiş işin bağlamını günceller. Silinen kaynak
  mesaj işten ve kullanılacak bağlamdan çıkarılır.
- Telegram'ın kendi karşılama/uzaktayım mesajları ile GavatCore karşılama menüsü
  pilotta birlikte denenir; kullanıcı tek bir karşılama sahibi seçer.
- Gönderim kararı bağlantı durumu, lisans, sohbet duraklatması ve insan devralmayı
  birlikte kontrol eder. API kaynaklı beklemeler kalıcı iş zamanına işlenir.

## MiniApp ve operasyon

Hesap kartı: Business bağlantı durumu, mevcut yetkiler, temel/AI lisansı,
DM taşıyıcısı, son başarılı işlem, son hata. AI/DM ekranı mevcut hizmet menüsünü
hesap bazında kullanır; sohbeti duraklat/devral kontrolleri eklenir.

`owner`: hesap eşleştirme/taşıyıcı seçimi; `admin`: otomasyon ve lisans yönetimi;
`editor`: mesaj/menü düzenleme; `viewer`: erişimine izin verilen özetler.
Mevcut audit defterine bağlantı, izin, devralma ve yanıt sonucu yazılır. Varsayılan
işletim logları DM metni, doğrulama kodu veya session içeriği tutmaz.

Önerilen modüller: `services/telegram/business/adapter.py`, `transport.py`,
`router.py`; `services/dm/reply_service.py`; `launchers/business_dm_worker.py`.
API ve veri geçişleri mevcut modüllerde sürümlü migration olarak tutulur.
İleride Bot API webhook tercih edilirse aynı normalize olay/yanıt arayüzü korunur;
iki alıcı aynı sohbet için otomatik cevap üretmez.

## Uygulama sırası ve kabul ölçütleri

1. **Bağlantı iskeleti:** BotFather Secretary Mode ve gerçek bağlantı alımı;
   feature flag kapalı varsayılan. Lara pilot hesabı doğru tenant'a bağlanır.
2. **Hesap/lisans geçişi:** eski bot ve yeni Business aynı lisans doğrulamasını
   kullanır; eski ödeme tekrarında ikinci uzatma olmaz, kalan günler korunur.
3. **Hazır DM:** menü, 30 saniye, insan devralma, iptal ve kalıcı kuyruk. Sadece
   pilot hesaplarda etkinleştir; aynı Telegram hesabındaki userbot DM yanıtını kapat.
4. **AI ve panel:** mevcut Grok servisi, müşteri ayarları, rol testleri ve log ekranı.
5. **Ücretli içerik modülü:** aşağıdaki kanal üzerinden doğrudan satıcıya gelir
   modeliyle içerik yükleme, fiyatlama, Telegram kilitli medya ve satış raporu.
   Business DM menüsü satıcının ücretli gönderisine yönlendirir.
6. **Lara + Geisha kabul testi:** aynı kişi ikisine yazdığında bağlam/menü karışmaz;
   koparma, hak değişimi, tekrar olay, yeniden başlatma, silme/düzenleme, süresi
   dolmuş lisans ve yanıt penceresi dışında gönderim senaryoları doğrulanır.
   Her satıcı için ödeme öncesi kilit, ödeme sonrası açılma ve doğru gelir alıcısı
   gerçek küçük tutarlı pilot işlemle ayrıca doğrulanır; test ödemesi ayrı onaylıdır.
7. **Kademeli açılım:** pilot başarısından sonra Balkız/Karamel ve yeni müşteriler.
   Geri dönüşte bekleyen Business işleri durdurulur; userbot DM ancak açık seçimle açılır.

MVP'nin bitiş ölçütü: kod/2FA paylaşmadan bağlanan iki ayrı tenant hesabının,
birbirinden bağımsız menü ve lisansla gelen DM'ye cevap vermesi; hesap sahibi
devraldığında veya bağlantıyı kapattığında otomasyonun durması; ayrıca Lara ve
Geisha'nın kendi içeriklerini ayrı fiyatlarla satabilmesi, alıcının ödeme sonrası
medyayı açabilmesi ve gelirin doğru satıcının Telegram gelir hesabında görülmesi.

## Satış kampanyasına bağlama

Pilot tamamlanınca yeni değer önerisi: **“Telegram hesabına DM asistanı bağla;
hizmet menün ve yanıtların tek panelden yönetilsin.”** Mevcut kampanyadaki ilk
kaynak korunur. `business_connected`, `dm_configured`, `first_auto_reply_sent`
olayları ölçülür; lisans dönüşümü mevcut doğrulanmış ödeme kaynağından sayılır.
Business-only müşterinin fatura oluşturmak için userbot açmak zorunda kalmaması
bu aşamanın zorunlu kabul ölçütüdür.

## İlk faz: Lara ve Geisha için ücretli fotoğraf/video

### Gelir alıcısı ve yayın yolu

Önerilen ilk sürüm: her satıcının kendi sahip olduğu satış kanalı. Teyit/sohbet
grupları ve Business DM menüsü bu kanaldaki kilitli içeriğe yönlendirir. Mevcut
grup kanal kabul edilmez; panel hedef türünü ve kanal sahipliğini doğrular.
GawatBaba, satıcının verdiği kanal yayın yetkisiyle içeriği yayımlar.

Bot API dokümanı kanala gönderilen ücretli medyanın Stars gelirini kanal
bakiyesine, diğer hedeflerin gelirini bot bakiyesine yönlendiriyor. Ortak botla DM
satışı bu yüzden kendiliğinden Lara/Geisha hesabına ödeme demek değildir.
[Kaynak: sendPaidMedia](https://core.telegram.org/bots/api#sendpaidmedia).

Bu fazın doğrudan gelir yolu **Lara kanalı → Lara kanal bakiyesi**,
**Geisha kanalı → Geisha kanal bakiyesi** olacak. GavatCore lisans geliri ayrı
kalır. İlk sürüm için öneri mevcut lisans ücretini korumak; içerik satışına yeni
komisyon eklememek. Bu öneri finansal ayar değişikliği veya transfer yetkisi değildir.
Stars bakiyesi ile çekilebilir para farklı gösterilir; para çekme uygunluğu ve
tutarı Telegram'ın gerçek durumundan alınır, sabit TL karşılığı vaat edilmez.

Doğrudan DM içinde kilitli satış ayrıca açılacaksa satıcıya ait satış botu veya
onaylanmış tahsilat/ödeme modeli gerekir. Ortak GawatBaba bakiyesinden otomatik
satıcı ödemesi varmış gibi bir arayüz oluşturulmaz. Kanal üzerinden kilitli
satış ve DM'den satışa yönlendirme ilk fazın zorunlu teslimidir.

### Satıcının panel akışı

1. **İçeriklerim → Fotoğraf/video ekle:** dosya, başlık, açıklama ve içerik türü.
2. **Stars fiyatı belirle:** tekli içerik veya paket; fiyatı satıcı seçer.
3. **Yayın önizlemesi:** sahibi, gelir alıcısı kanal, fiyat ve açıklama görünür.
4. **Satışa aç:** Telegram'ın yerleşik kilitli medya mesajı yayımlanır; kaynak
   dosya normal ücretsiz grup/DM mesajı olarak gönderilmez.
5. **DM menüsüne ekle:** “Fotoğraflarım / Videolarım” ilgili satış gönderisini açar.
6. **Satışlarım:** içerik bazında doğrulanabilen satış/Stars, iade ve güncellik
   bilgisi. Panelde ölçülemeyen veri sıfırmış gibi sunulmaz.

Fotoğraf/video ve paketler için Telegram'ın yerleşik ücretli medya mekanizması
kullanılır. Kilit açma Telegram tarafından yönetilir; GavatCore özel bir bulanık
görselin altına ücretsiz dosya bağlantısı koymaz.
[Kaynak: Paid media](https://core.telegram.org/api/paid-media).

### İçerik ve işlem ayrımı

- Medya erişimi ve her yayın isteği tenant/hesap sahibiyle doğrulanır. Lara'nın
  dosyası Geisha katalog ve önerilerinde kullanılamaz.
- Asıl dosyalar genel MiniApp statik dizininde tutulmaz. Kimlik doğrulamalı yükleme,
  özel depolama ve yalnızca sahibine önizleme erişimi kullanılır.
- Telegram medya referansları gönderici bot kimliğiyle saklanır; farklı bota ait
  dosya referanslarının çalışacağı varsayılmaz.
- Teklif sürümü ve fiyat yayın anında sabitlenir. Fiyat değişimi yeni teklif üretir;
  eski satın almalar geriye dönük değiştirilmez.
- Yayın isteği tekildir; zaman aşımında sonucu belirsiz gönderi otomatik yeniden
  yayımlanmaz. İçeriği katalogdan kaldırmak satın alınmış Telegram medyasına erişimi
  geri alma veya otomatik iade anlamına gelmez.
- AI yalnızca satıcının yayındaki katalog ürününü ve kayıtlı fiyatını önerebilir;
  kendi fiyatını, indirimini veya satıcılar arası paketini üretemez.

### Satış doğrulama ve rapor

Lisans `successful_payment` akışından ayrı ücretli medya olay adaptörü eklenir.
`purchased_paid_media` kanal satışları için genel bir bildirim değildir; kanal
mutabakatı ayrıca ele alınır. [Kaynak: Update](https://core.telegram.org/bots/api#update).

Her yayın için satıcı, hedef, mesaj ID'si, teklif ve tahsilat hesabı kaydedilir.
Kanal kazancı için erişilebilir resmî gelir/istatistik arayüzü pilotta doğrulanır.
Ortak botun bu verilere erişemediği durumda kanal sahibinin yetkili bağlantısı
gereken kısım açıkça belirtilir; görünmeyen alıcıları veya satışları tahmin ederek
deftere yazma. Panel doğrulanmış toplamı ve son eşitleme zamanını gösterebilir;
satır bazlı alıcı bilgisi yoksa “alıcı bilgisi mevcut değil” gösterir.

Gerçek para hareketi yalnızca doğrulanmış Telegram işlem kimliğiyle deftere
eklenir; yinelenen olaylar ikinci satış yaratmaz. İadeler eski kayıtları silmeden
ters kayıtla işlenir. Her hedef türü için desteklenen iade yolu ayrı doğrulanır;
lisans iade yönteminin tüm ücretli medya satışlarına uyacağı varsayılmaz.

### Ek modüller ve pilot kabul testi

Planlanan modüller: `services/telegram/paid_media.py`,
`services/creators/catalog.py`, `services/creators/revenue.py` ve MiniApp'te
**İçeriklerim / Satışlarım**. Teknik fiyat/adet sınırları Telegram adaptöründe
doğrulanır; ürün ekranında yalnızca kullanıcıya gerekli açıklamalar gösterilir.

Pilotun zorunlu kontrolleri:

- Lara fotoğraf, Geisha video yükler; ikisi de ayrı fiyat ve kanal seçer.
- Ödeme yapmamış hesap kilitli önizleme, ödeme yapan hesap açılmış medya görür.
- Stars doğru kanal bakiyesine ulaşır ve GavatCore lisans satışı olarak sayılmaz.
- Aynı alıcının iki satıcıdan satın alması katalog, hak ve gelir kayıtlarını karıştırmaz.
- Tekrarlı olay, ağ kesintisi ve yeniden başlatma çift yayın/çift gelir üretmez.
- Botun kanal yetkisi kaldırılırsa yeni yayın durur ve panel nedeni gösterir.
- Satıcının gelir ekranı gerçek Telegram bakiyesi/işlemiyle karşılaştırılır;
  doğrulanamayan bakiye “çekilebilir kazanç” olarak gösterilmez.
