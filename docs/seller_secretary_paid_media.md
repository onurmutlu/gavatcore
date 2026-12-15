# Satıcı başına sekreter botu ile ücretli medya

Bu belge önceki **kanal bakiyesi** pilotunun yerini alır. GawatBaba ortak botu
MiniApp ve lisans ödemeleri içindir; içerik satışında gönderici/tahsilatçı değildir.
Telegram `sendPaidMedia` özel görüşmeye gönderildiğinde Stars bot bakiyesine,
kanala gönderildiğinde kanal bakiyesine gider. Bu nedenle Lara ve Geisha için
farklı Telegram botları gerekir.

## Kurulum

1. Her satıcı için BotFather'da ayrı bot oluşturun. Tokenları Git'e, panel
   yanıtına veya loglara koymayın.
2. Satıcı hesabının MiniApp'teki `account_id` değerini belirleyin. Çalışma
   ortamına `GAVATCORE_SELLER_BOT_<account_id>_TOKEN` değişkenini tanımlayın.
   Örneğin Lara'nın hesabı 12 ise ad `GAVATCORE_SELLER_BOT_12_TOKEN` olur;
   gerçek token bu belgede yer almaz. Geisha için farklı bot ve farklı ad kullanın.
3. Satıcı Telegram ayarlarından **kendi** botunu Business/Secretary bağlantısı
   olarak yetkilendirsin; DM cevap hakkı açık olsun. Kullanıcı kimliği hesap
   sahibiyle eşleşmelidir.
4. `python -m launchers.seller_secretary_supervisor` sürecini veya
   `deploy/com.gawatbaba.seller-secretaries.plist` servisinin bir kopyasını
   başlatın. Yeni token eklendiğinde ortamı yeniden yükleyip servisi yeniden
   başlatın. Süpervizör token tanımlı her hesap için ayrı worker açar.
5. MiniApp → **İçeriklerim / Satışlarım** ekranında hesap ve `@sekreterbot`
   durumunu doğrulayın. Hazır görünmüyorsa yayın kapalı kalır.

## Yayın ve tahsilat

- Satıcı dosyayı yükler, fiyatı 1–25000 Stars seçer, yalnızca kendi hesabına
  son 24 saatte yazmış mevcut DM alıcısının Telegram ID'sini girer.
- Teklif önce oluşturulur; ayrı bir gönderim isteği o satıcının doğrulanmış
  bot tokenıyla ve Business bağlantısıyla `sendPaidMedia` çağırır. Grup/kanal
  hedefi kabul edilmez. Eski kanal teklifleri yeniden gönderilemez.
- İstek ID'si Telegram çağrısından **önce** veritabanında ayrılır. Ağ sonucunun
  belirsiz olduğu durumda aynı ID ile tekrar gönderilmez; Telegram mesajı ve
  işlemleri kontrol edilir.
- `purchased_paid_media` yalnızca eşitlemeyi tetikler. Satış tutarı ve gerçek
  işlem kimliği satıcının botu üzerinden `getStarTransactions` ile alınır.
  Teklif, gönderim ID'si, alıcı, fiyat ve bot kimliği eşleşmedikçe satış defterine
  eklenmez. İade ters kayıt olarak tutulur; tekrar gelen olay ikinci satış/iade
  yaratmaz. Her satıcının bot işlemleri ve tenant/hesap raporu ayrıdır.
- Paneldeki toplam yalnızca **doğrulanmış satış işlemleri** toplamıdır; Telegram
  botunun kullanılabilir/çekilebilir bakiyesi değildir. Satışlar 5 dakikada bir
  ve satın alma bildiriminde eşitlenir; panelde manuel eşitleme de vardır.

## Pilot kabul kontrolü

- Lara ve Geisha bot kimlikleri farklı; Business bağlantıları kendi hesaplarına
  ait; ortak GawatBaba tokenı hiçbir içerik teklifinde kullanılmıyor.
- Her iki botla ayrı test alıcısına ücretli medya gönderilip açılma ve Telegram
  bot Stars bakiyesi BotFather/Telegram resmî ekranında karşılaştırılmalı.
- Aynı istek ID'si ikinci mesaj yaratmamalı; yanlış bot, alıcı, fiyat veya
  süresi dolmuş Business görüşmesi gönderimi engellemeli.
- İade senaryosu ve ağ kopması gerçek Telegram testinde doğrulanmalı.

Kod testleri Telegram'ın gerçek tahsilatını ispatlamaz. Ayrı bot tokenları ve
gerçek satın alma olmadan “canlı ödeme alıyor” denmez.

Kaynaklar: [sendPaidMedia](https://core.telegram.org/bots/api#sendpaidmedia),
[getStarTransactions](https://core.telegram.org/bots/api#getstartransactions),
[StarTransaction](https://core.telegram.org/bots/api#startransaction).
