# Lisans ve platform kredisi

## Ücretsiz deneme (7 gün)

Lisans ekranında hesap sahibi tarafından açıkça başlatılır. Yeni panel
bağlantıları otomatik 3 günlük hak vermez; daha önce verilmiş süreler korunur.
Aktif lisansı olmayan bağımsız müşteri userbot hesabı, müşteri sahibi ve bağlı
Telegram kimliği başına bir kez kullanabilir. Business ve sistem Baron hesabı
bu pilot kapsamına dahil değildir. Deneme otomasyonu kendiliğinden açmaz.

7 gün bot erişimi, hazır DM menüsü, en fazla 3 seçili grup ve 200 AI çağrı
hakkı verir. Ayrıca toplam 1.000.000 birim ihtiyatlı token rezervi vardır:
girdi UTF-8 baytları + azami çıktı tokenı + 256 mesaj çerçevesi payı çağrı
öncesi ayrılır. Bu gerçek sağlayıcı token ölçümü veya para bakiyesi değildir.
Önce dolan sınır AI denemesini bitirir. Başarısız, belirsiz veya iptal edilmiş
isteğin rezervi geri verilmez; gizli SDK tekrarları kapalıdır. Bu sınırlar
aylık ücretli müşterilere geriye dönük uygulanmaz. Yeni ücretli AI kotaları veya daha
ucuz AI paketi, gerçek kullanım maliyeti ölçülmeden satışa açılmamıştır.

Başlatma ve kotalar SQLite işlemleriyle kalıcıdır; yeniden başlatma hakları
sıfırlamaz. Süre bitince worker lisans kontrolü erişimi durdurur. Ücretli bot
uzatması deneme grup sınırını kaldırır; ücretli AI lisansı deneme AI sınırından
bağımsızdır. Aylık bot paketi kalan bot süresine 30 gün ekler. Denemeye
başlamak mevcut aktif lisansları, AI anahtarını ve otomasyon anahtarını değiştirmez.

## Hızlı kullanım

1. MiniApp'in **Botlar** bölümünden Telegram hesabınızı bağlayın.
2. **Lisans** bölümünde işlem yapılacak botu seçin.
3. Uygunsanız 7 günlük ücretsiz giriş denemesini başlatın; devam etmek istediğinizde Telegram Stars ile ödeme yapın veya hesabınıza ücretsiz tanımlanmış platform kredilerini kullanın.
4. Bot ve DM ayarlarını ilgili bölümlerde yönetin; bitiş tarihlerini ve kredi hareketlerini **Lisans** bölümünden izleyin.
5. Süper yöneticiler **Aboneler** bölümünde müşteri listesini, bakiyeleri ve lisansları görür; gerekçe yazarak kredi ekler veya lisansı uzatır.

## Paket ve işlem kuralları

- Giriş denemesi: uygun bağımsız müşteri userbot hesabında bir kez **7 gün ücretsiz**. En fazla 3 seçili grup, 200 AI çağrısı ve 1.000.000 birim ihtiyatlı metin rezervi içerir. Business ve sistem Baron hesabı bu pilot kapsamına dahil değildir. Eski 300 Stars ek hafta ürünü yeni satışa kapatılmıştır; açık eski faturalar ödeme öncesi reddedilir, daha önce gerçekleşmiş ödemelerin kayıtları korunur.
- Bot lisansı: 30 gün için **2990 Telegram Stars** veya **2990 ücretsiz platform kredisi**.
- Grok AI Eklentisi: 30 gün için **14990 Telegram Stars** veya **14990 ücretsiz platform kredisi**. Gelen özel mesajlarda Grok kullanılabilir; ChatGPT entegrasyonuna hazır olmakla birlikte şu anda etkin değildir. Bu aylık eklentiye henüz AI kullanım kotası uygulanmaz; gerçek kullanım ölçümü ve alt fiyatlı kotalı paket ayrı bir çalışmadır.
- Platform kredisi Telegram Stars değildir; MiniApp'te satın alınmaz, transfer edilmez veya nakde çevrilmez. Yalnızca veritabanında `super_admin` rolü olan yönetici gerekçe yazarak ücretsiz tanımlayabilir.
- Lisans uzatması `max(şimdi, mevcut bitiş tarihi) + süre` formülüyle yapılır; mevcut kalan günler kaybolmaz. Krediyle kullanım daima 30 gündür. Manuel yönetici uzatması 1–365 gün olabilir.
- Her kredi ve manuel lisans işlemi ayrı deftere yazılır. İşlem kimliği (`request_id`) tekildir; tekrar gönderim ikinci kez kredi eklemez veya lisans uzatmaz.
- Kredi bakiyesi tenant bazında kredi hareketlerinin toplamıdır. Kredi kullanımı ve lisans uzatması tek veritabanı işlemi içinde yapılır; yetersiz bakiye reddedilir.
- Stars ödemeleri yalnızca Telegram `successful_payment` bildirimi, `XTR` tutarı, fatura ve ödeme yapan kimliği eşleşince lisansı etkinleştirir. Platform kredisi defterine Stars ödemesi yazılmaz.
- Otomatik tahsilat veya yenileme yoktur. Bitişten önce yeni ödeme/kredi kullanımı kalan süreye eklenir; süre bittikten sonra yeni dönem o andan başlar.
