# Business DM: satıcı personası ve yetişkin sohbeti

Lara ve Geisha'nın Business/sekreter bağlantıları ayrı `account_id` taşır.
GawatBaba yönetim, lisans ve yönlendirme botu olarak kalır; satıcı kimliğini
taklit etmez. Panelde **AI/DM → Sekreter Botu · Hesaba Özel DM** bölümünden her
hesabın otomasyon, Grok, ilk menü, hizmetler, persona ve tonu ayrı kaydedilir.
Eski userbot DM ayarları ayrı ekranda kalır.

Gelen mesaj 30 saniyelik mevcut bekleme işine alınır. Gönderimden önce hesap,
Business bağlantısı, lisans, duraklatma, insan devralma ve AI anahtarları tekrar
kontrol edilir. İlk menü yalnızca aynı hesaba ait teklifleri gösterir ve AI
asistanı açıklaması ekler. Sonraki Grok yanıtlarında o hesabın persona metni
kullanılır; görüşme bağlamı `(account_id, chat_id)` anahtarıyla işçi belleğinde
en fazla 10 ileti/1 saat tutulur, bu özellik için mesaj gövdeleri veritabanına
yazılmaz. İşçi yeniden başlarsa bağlam sıfırlanır.

Yetişkin sohbeti varsayılan olarak kapalıdır. Etkin olması için üç koşul gerekir:

1. Hesabın panelinde yetişkin modu açık olmalı.
2. Yönetici, ilgili görüşmede harici 18+ doğrulamanın yapıldığını notla
   işaretlemeli. Kimlik görseli veya hassas kanıt panele yüklenmez.
3. Görüşmedeki kişi `/adult_on` yazarak açıkça katılmalı. `/adult_off` anında
   bu tercihi geri alır. Hesap modu kapatılırsa tüm görüşmelerin katılımı silinir.

Yalnızca mesajdan yaş tahmini yapmak doğrulama sayılmaz. xAI'nin model
korumaları aşılmaya çalışılmaz; modelin her yetişkin içerik isteğini
yanıtlayacağı garanti edilmez. Yasal/rıza sınırları dışındaki talepler için
hesap sahibinin kendi süreçleri gerekir. Bu değişiklik canlı Grok veya gerçek
Telegram kullanıcısına otomatik test mesajı göndermez.
