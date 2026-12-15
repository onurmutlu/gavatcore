# GawatBaba hibrit pilot

Canlı Telegram'a bağlanmaz. Ücretli iş, ilan yayını, profil tarama veya adaylara
mesaj göndermez. `main` değişmez. İşe kabul otomasyona bırakılmaz.

- İlk temasta otomatik destek ve yetkili ekibin gerekirse görüşmeyi devralabileceği
  belirtilir. Normal sohbet bu bildirimi durmadan tekrar etmez. Kimlik sorusunda
  açık yanıt gelir, ama bir operatörün adı/hesabı ya da ekrana bakıp bakmadığı
  ifşa edilmez. Bekleyen istek, gerçek insan devri olarak sunulmaz.
- `/ekip` insanı bekleme durumuna alır; yetkili ekip devralınca model susar. Devri
  alan yetkili geri bırakabilir. SQLite durumu süreç yeniden başlayınca korur.
  Canlı adapter'da göndermeden önce son durum kontrolü ve aynı oturuma ait
  olay sıralaması gerekir; aksi halde eşzamanlı iletim yarışı kalır.
- `/basvuru` bilgilendirmedir. Servis yalnızca yetişkinliği güvenilir biçimde
  doğrulanmış ve doğrudan başvuru izni vermiş üreticileri kuyruğa alır. Operatör
  görüşme isteyebilir veya kapatabilir. İşe alma, ücret ve sözleşme kararları insanda
  kalır. Aday vazgeçebilir. Veritabanında telefon, profil, kimlik belgesi ve görüşme
  metni yoktur. Yaş/izin doğrulamasını ve ekibi gerçekten bilgilendirmeyi
  sağlamak gelecekteki yetkilendirilmiş host adaptörünün görevi.
- Açık çağrı için metin taslağı (yayınlanmadı): “Seferverse sahne ve içerik ekibine
  18+ üreticiler arıyoruz. İşin kapsamı, ücret/pay ve yayın şartlarını ekip yazarak
  paylaşır. Başvuru ücretsiz ve gönüllüdür. İlgileniyorsan kendi isteğinle
  başvuru kanalından bize ulaş.” Bağlantı ancak gerçek başvuru yüzeyi açıldığında eklenir.
- SmolBiz'deki gibi iki hızda iyileşme: yetkilinin etkinleştirdiği, önceden
  gözden geçirilmiş düzeltme aynı niyette **hemen** uygulanır ve geri alınabilir.
  İlk set: doğrulanmamış söylenti, taslak tarih, belirsiz fiyat, vazgeçme hakkı.
  Pilot, hata türlerini günlük sayı olarak tutar; gerçek sohbeti kaydetmez.
  Tekrar eden hatadan elle kurmaca örnek yazılır; mevcut `gawatbaba_feedback`
  aracı gözden geçirilmiş örneklerden aday eğitim seti hazırlar. Yeni 9B sürümü
  GPU denemesi + bağımsız karşılaştırma + insan onayı olmadan canlıya çıkmaz.
  Bu dal model ağırlıklarını kendiliğinden değiştirmez.
- V1 test dosyası ve önceki 23/40 sonucu değişmedi. `holdout-hybrid-v2.tr.jsonl`
  ayrı 20 sahnelik yeni ölçüm setidir. Eğitime katma. Eğitimde sızıntı kontrolü
  için `--extra-holdout`, test çalıştırırken `--scenes` kullan. Aday eğitimi ve
  karşılaştırmada `--hybrid-persona` kullan; eski koşuyu yeniden üretirken bu
  bayrağı ekleme. Hibrit eğitim bağlamı 384 token ile sınırlıdır.
- `Eligibility`, `Operator` ve `Admission` güvenilir sunucu katmanında oluşturulur,
  istemciden alınmaz. Henüz canlı kimlik sağlayıcısı, operatör paneli, aday iletişim
  kanalı ve saklama süresi işi yoktur; bu yüzden pilot canlıya alınmaz.

```sh
python -m unittest discover -s tests/unit -p 'test_gawatbaba_*.py'
```
