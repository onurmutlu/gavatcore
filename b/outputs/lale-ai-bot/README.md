# Lale AI — Telegram sohbet botu

Bu prototip, incelenen sohbetin güçlü taraflarını alır: kısa mesajlar, 2–3 balonluk ritim, gündelik Türkçe ve önceki ayrıntılara dönüş. Karşı tarafın insan olduğunu düşündürmez; para, yıldız, reklam, hediye veya “özel içerik” karşılığı istemez.

## Gerekenler

- Node.js 20 veya üzeri
- Telegram’da BotFather’dan alınmış bot anahtarı
- OpenAI API anahtarı

## Çalıştırma

Terminalde bu klasöre girin ve anahtarları yalnızca o terminal oturumu için tanımlayın:

```bash
export TELEGRAM_BOT_TOKEN="telegram_anahtariniz"
export OPENAI_API_KEY="openai_anahtariniz"
export OPENAI_MODEL="gpt-5.4-mini"
npm start
```

Telegram’da botunuza `/start` gönderin. Kurulum paketi gerektirmez; Node’un yerleşik ağ özelliklerini kullanır.

Anahtarları koda veya Git deposuna koymayın. `.env.example` yalnızca alan adlarını gösterir; gerçek anahtar içermez.

## Davranış

- İlk mesajda yapay zekâ olduğunu açıklar.
- Flört modu için 18+ doğrulaması ister.
- Cevapları `|||` işaretinden 1–3 Telegram balonuna böler.
- Her sohbetin bağlamını OpenAI Responses API’de önceki yanıt kimliğiyle sürdürür.
- Girdi ve çıktıyı moderasyondan geçirir; reşit olmayanlarla ilgili cinsel içeriği ayrıca yerelde engeller.
- `/reset` konuşma hafızasını sıfırlar; `/privacy` veri davranışını açıklar.
- Oturumlar yalnızca uygulama belleğindedir; yeniden başlatmada silinir.

## Kişiliği değiştirme

Üslup kuralları `src/persona.mjs` dosyasındadır. Botun adını, sıcaklık derecesini ve mesaj uzunluğunu buradan değiştirebilirsiniz. Şeffaflık, 18+ kontrolü, para istememe ve insanmış gibi davranmama kurallarını koruyun.

## Üretime geçmeden önce

Bu sürüm çalışan bir prototiptir. Gerçek kullanımda uzun yoklama yerine webhook, kalıcı ama süreli/şifreli oturum saklama, oran sınırlama, kullanıcı engelleme/şikâyet akışı, gizlilik metni ve silme talebi ekleyin. Telegram bot profilinde de “AI sohbet botu” ifadesini görünür tutun.
