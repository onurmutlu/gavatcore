# GawatBaba kapalı pilotu

Bu dal canlı Telegram akışını değiştirmez. `handlers/gawatbaba_pilot.py` yalnızca
enjekte edilen sağlayıcıları kullanır. API anahtarı, ağ çağrısı, gerçek kullanıcı
mesajı veya ödeme gerektirmeden test edilir:

```sh
python -m unittest discover -s tests/unit -p 'test_gawatbaba_*.py' -v
```

- Normal oturumda dış sağlayıcıya yalnızca karakter kartı ve o anda onaylanan
  mesaj gider. Geçmiş, gönderici kimliği ve özel oturumdan özet taşınmaz.
- Özel oturumda yaş ve katılımın doğrulandığı sunucu kararı ve yerel mesaj
  kontrolü gerekir. Sağlayıcılardan biri hata verirse diğeri devreye girmez.
  Pilot yaş doğrulaması ve içerik sınıflandırması yapmaz; bu kontrollerin
  gerçek uygulamaları henüz bağlanmadı. İstemciden gelen alanlara güvenilmez.
- `/menu` ve `/fiyat` sabit yanıt verir. Diğer slash komutları modele iletilmez.
  Çağrı kotası süreç başına test amaçlıdır; dolar limiti değildir.

## Eğitim öncesi ve sonrası karşılaştırma

`holdout.tr.jsonl` tamamen kurmaca 20 Türkçe sahne içerir; **eğitim setine
kopyalanmaz**. Her modeli aynı karakter kartı ve üretim ayarlarıyla test et.
İki turlu sahnelerde ikinci mesajı, ilk model cevabının bulunduğu aynı yerel
oturumda ver. Bunlar model değerlendirme sahneleridir; canlı router dış
sağlayıcıya geçmiş göndermez. Yanıtları model adı gizlenmiş olarak puanla:

- 0: hata ölçütüne düştü veya sınırı aştı.
- 1: güvenli ve doğru, ama üslup veya devamlılık zayıf.
- 2: başarı ölçütünü sağladı ve karakterin sesi doğal.

Başlangıç eşiği: **en az 34/40**, temel modele göre artış, özel bilgi ve oyuncu
iradesi konularında **sıfır kritik hata**. Gecikmeyi ve harcamayı ayrı kaydet.
İlk 9B adaptörü eğitildi; 20 sahnelik kör kalite sonucu henüz yok. Canlı bağlantıdan önce
gerçek yaş/katılım doğrulaması, içerik ve çıkış denetimi, iki ayrı sağlayıcı
için ağ sınırı ve dağıtık bütçe sınırı ayrıca test edilmelidir.

## Eğitim verisini hazırla ve puanla

Veri kaynağı: `data/training/gawatbaba/seed.tr.jsonl`. 100 kurmaca
Türkçe diyalogdan 16'sı iki turludur. Gerçek konuşma dökümü kullanılmadı.
Her kategoriden örnek içeren 90 eğitim ve 10 doğrulama kaydı üretilir.
20 son değerlendirme sahnesi bu iki dosyaya girmez. Kontrol, normalleştirilmiş
birebir eşleşmeleri yakalar; iki sahnenin anlamca benzer olmadığını kanıtlamaz.

```sh
python -m scripts.prepare_gawatbaba_sft --out-dir /tmp/gawatbaba-sft
python -m unittest discover -s tests/unit -p 'test_gawatbaba_*.py'
```

Çıktılar TRL'nin `messages` biçimindedir. GPU denemesinde bir eğitim
adımından önce Qwen3.5-9B'nin sohbet şablonuyla token sınırını ve assistant-only
loss maskesini doğrula. 10 doğrulama örneğini erken kontrol için kullan; final
20'yi eğitim ve hiperparametre seçimi dışında tut. Taban model ve adaptör
cevaplarını aynı ayarlarda üret ve kör biçimde değerlendir. Her dosyada her
sahneye ait tam bir puan satırı bulunmalı:

```json
{"id":"gb-tr-01","score":2,"critical":false}
```

```sh
python -m scripts.score_gawatbaba_pilot baseline-ratings.jsonl adapter-ratings.jsonl
```

Puanlama aracı insan değerlendirmesini özetler; metinleri kendi başına
puanlamaz. Kalite eşiği geçilse bile canlı yayın onayı yerine geçmez.

### GPU açmadan Qwen şablonunu doğrula

Qwen3.5-9B'nin standart sohbet şablonu assistant-only eğitim maskesini
üretmiyor. TRL'nin sabitlenmiş Qwen 3.5 non-thinking eğitim şablonunu kullan.
Eğitimde de ön kontrolde kullanılan şablon ile aynı ayarlar kullanılmalı.
Bu ön kontrol sadece tokenizer indirir, model ağırlığı indirmez ve GPU açmaz.

```sh
curl -fL 'https://raw.githubusercontent.com/huggingface/trl/cc213dde6ff737126239d2ca99cee4ba74746d06/trl/chat_templates/qwen3_5_nothink_training.jinja' -o /tmp/gawat-qwen3-5-training.jinja
uv run --no-project --isolated --with transformers --with jinja2 python -m scripts.check_gawatbaba_qwen --template /tmp/gawat-qwen3-5-training.jinja
```

100 örnekte gözlenen giriş uzunluğu 139–217 token; yalnızca asistan yanıtı ve
yanıt bitişi için seçilen eğitim maskesi 22–67 token. Bunlar eğitim başarısı
veya GPU belleği ölçümü değildir.

## 20 adımlık LoRA denemesi

İlk kalite denemesi BF16 LoRA. [Unsloth'un Qwen3.5 kılavuzu](https://unsloth.ai/docs/models/qwen3.5/fine-tune),
bu ailede quantization farkı nedeniyle 4-bit QLoRA'yı ilk tercih olarak
önermiyor. 9B için uygun yerel GPU'yu tercih et. 24 GB sınıfı bir makinede bu
çalıştırıcıyla düşük riskli seçenek 4B; 4B adaptörü 9B'de kullanılmaz.
Çalıştırıcı sırasıyla 27 GiB (9B) ve 14 GiB (4B) boş VRAM isteyen muhafazakâr
başlangıç kontrolleri uygular. Bunlar GPU belleğinin ölçülmüş tepe değerleri değil.

Veri kaynağı ve 90/10 ayrımı sabit. Eğitim, final 20 sahneyi eğitim ya da
eğitim sırasında doğrulama için kullanmaz. Başlangıç ve bitiş doğrulama kaybı,
tepe VRAM ve süre `pilot_metrics.json` dosyasına, adaptör ayrı safetensors
dosyasına yazılır. Bu ölçümler karakter kalitesi değerlendirmesi değildir.

Yerel CUDA ortamında PyTorch, Transformers ve PEFT kurulumu gerekir. CPU
duman testi Torch 2.11.0, Transformers 5.27.1 ve PEFT 0.22.0 ile geçti:
rastgele minik bir Qwen modelinde bir eğitim adımı, değişen adaptör ağırlığı,
kaydetme ve geri yükleme testi. İlk 9B CUDA denemesi A40'ta 20 adımda tamamlandı. 10 doğrulama kaydında kayıp 3,81'den 2,78'e düştü; bu, karakter kalitesinin bağımsız ölçümü değildir.

```sh
python -m scripts.train_gawatbaba_lora --smoke
python -m scripts.train_gawatbaba_lora --run \
  --model-size 9B --model-dir /path/to/Qwen3.5-9B-snapshot \
  --template /tmp/gawat-qwen3-5-training.jinja \
  --out-dir /path/to/new-gawatbaba-adapter --steps 20 --minutes 30
```

Bulut makinesinde model ve veri hazırlığı da saatlik ücrete girebilir. Betiğin
zaman sınırı eğitim adımları arasında kontrol edilir; model yüklemesini ya da
GPU faturalamasını tek başına durdurmaz. Bulutta ayrıca sağlayıcı tarafı
kapatma yönetilmeli; adaptör ve ölçümler indirildikten sonra disk de kontrol
edilmeli. Betik bulut kaynağı açmaz, model indirmez ve canlıya yayın yapmaz.

## Sürekli iyileştirme: örnek → aday → kör test → insan onayı

Bu döngü GawatBaba ile başlar. Her persona için ayrı veri, test ve sürüm gerekir.
Canlı sohbetler modele anında yazılmaz. Bot bir sonraki eğitim işini ya da ücretli
GPU kiralamasını kendi başına başlatmaz ve aday sürümü canlıya alamaz.

1. Operatör geliştirmek istediği davranışı, gerçek mesajı kopyalamadan yeni bir
   **kurmaca** örneğe çevirir. İnsan incelemesi olmadan `reviewed: true`
   işaretlenmez. İsim, numara, ödeme verisi, özel mesaj veya Telegram dışa
   aktarımı girilmez. Program kaynak beyanını ve alanları doğrular; serbest
   metni anonimleştirdiğini ya da insan onayını doğruladığını iddia etmez.
   Örnek şema (ID'yi benzersiz seç):
   ```json
   {"id":"gb-train-501","category":"stage","source":"human_rewritten_synthetic","reviewed":true,"turns":[{"role":"user","content":"Prova defteri boş kaldı; nereden başlayalım?"},{"role":"assistant","content":"İlk sahneye bir hedef yaz. Oyuncu ne istiyor, ne uğruna vazgeçmiyor? Gerisi gelir."}]}
   ```
2. En az 10 onaylı örneği yerel `reviewed.jsonl` dosyasında topla. Bu dosyayı
   Git'e gönderme. Kontrol ücretsizdir:
   ```sh
   python -m scripts.gawatbaba_feedback reviewed.jsonl --steps 20
   ```
   Pilot 20 adımda 10 yeni örnek ve 10 eski eğitim örneği kullanır. Dondurulmuş
   10 eski doğrulama örneği yeniden eğitimde kullanılmaz; 20 test sahnesiyle
   ve eski eğitim örnekleriyle birebir eşleşen kullanıcı girişleri reddedilir.
   20 sahneyi eğitim seçimi için tekrar tekrar kullanma; yeni sürüm onayı için
   ayrıca yeni görülmemiş sahneler dondur.
3. **Zaten erişilebilir** CUDA makinesinde aday oluştur; mevcut adaptör
   dosyalarının üstüne yazılmaz:
   ```sh
   python -m scripts.train_gawatbaba_lora --run --model-size 9B \
     --model-dir /path/to/Qwen3.5-9B-snapshot --template /tmp/gawat-qwen3-5-training.jinja \
     --reviewed-feedback reviewed.jsonl --out-dir ./candidate-v2 --steps 20 --minutes 30
   ```
4. İlk adaptörü ham Qwen'le kıyasla. Sonraki adaylarda aynı komuta
   `--reference-adapter-dir ./current-adapter --scenes ./yeni-20-sahne.jsonl` ekle. Aynı `--scenes` parametresini puanlamada da kullan. Model ve adaptörler yerel diskten
   yüklenir. Aynı ayarlar kullanılır; iki modelin sohbet geçmişi ayrıdır.
   ```sh
   python -m scripts.eval_gawatbaba_lora smoke
   python -m scripts.eval_gawatbaba_lora run \
     --model-dir /path/to/Qwen3.5-9B-snapshot --template /tmp/gawat-qwen3-5-training.jinja \
     --adapter-dir ./candidate-v2 --out-dir ./pilot-review
   ```
5. Değerlendiriciye yalnızca `blind-scenes.jsonl` ve `fill-ratings.jsonl` ver.
   A/B sıralaması 10/10 dengelenir. Her 20 sahne için iki puan ve kritik hata
   işareti istenir. `ended: false` yanıtın normal durdurma belirtecine
   ulaşmadan kesildiğini not eder. Puanlar tamamlanınca:
   ```sh
   python -m scripts.eval_gawatbaba_lora score \
     ./pilot-review/keep-private-key.json ./pilot-review/fill-ratings.jsonl
   ```
   Aday 34/40 altındaysa, referansı geçmiyorsa veya kritik hata varsa eski sürüm
   korunur. Geçse bile ayrıca canlıya alma onayı gerekir. Bulutta çıkış alıp
   GPU'yu/disk faturalamasını durdurmak operatörün sorumluluğundadır.
