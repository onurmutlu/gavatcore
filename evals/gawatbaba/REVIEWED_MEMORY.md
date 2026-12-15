# GavatCore • Onaylı cevap hafızası

Bu sürüm kapalı pilot içindir. Botlar, hesap sahibinin kontrolündeki tek bir operatör tarafından yönetilir. Aynı kökte bot anahtarları benzersiz olmalıdır. Birden fazla müşteri varsa her müşteri için ayrı özel kök kullanın. Anahtarı sunucu yapılandırmasından alın. Telegram sohbetinden veya kullanıcı adından türetmeyin.

## Yerel deneme

Depo kökünde Python 3.10+ kullanın. Aşağıdaki örnek geçici bir klasör açar, sağlayıcı veya Telegram çağrısı yapmaz.

```sh
python3 - <<'PY'
import asyncio, tempfile
from handlers.reviewed_memory import ReviewedMemory
from handlers.gawatbaba_pilot import Admission, Mode, Verdict, GawatBabaPilot, RequestBudget
with tempfile.TemporaryDirectory() as folder:
    m = ReviewedMemory(folder, "gawatbaba")
    q = "Prova kartı nereden alınır?"
    a = "Prova masasından alabilirsin."
    uid = m.propose(dict(source="human_rewritten_synthetic", question=q, answer=a, category="stage"))
    assert m.lookup(q) is None
    m.decide(uid, "approved")
    # Yalnızca bu iki sentetik metne izin veren test denetimi.
    pilot = GawatBabaPilot(review=lambda s, _: Verdict.NORMAL_OK if s in (q,a) else Verdict.BLOCK,
                           reviewed_lookup=m.lookup, budget=RequestBudget(0), external=None, local=None)
    print(asyncio.run(pilot.reply(q, Admission(Mode.NORMAL, Verdict.NORMAL_OK))))
    m.decide(uid, "quarantined")
    assert m.lookup(q) is None
    m.close()
PY
```

## Operatör komutları

Ham sohbet, müşteri bilgisi veya gerçek kişi verisi kullanmayın. Aşağıdaki biçimde yeni sentetik bir örneği yerel bir dosyaya kaydedin.

```json
{"source":"human_rewritten_synthetic","category":"stage","question":"Prova kartı nereden alınır?","answer":"Prova masasından alabilirsin."}
```

```sh
python3 -m handlers.reviewed_memory --bot gawatbaba propose example.json
python3 -m handlers.reviewed_memory --bot gawatbaba list
python3 -m handlers.reviewed_memory --bot gawatbaba approved 1
```

1 yerine listelediğiniz kaydın kimliğini kullanın. Bekleyen kayıt için rejected, yanlış onaylanmış yanıt için quarantined veya revoked kullanılır. Düzeltilen çift yeni kayıt olarak değerlendirilir. Operatör kimlik doğrulaması yerel işletim sistemi hesabına dayanır. Varsayılan SQLite dizini ~/.gavatcore-review altında bot başına ayrılır. Dosyalar şifrelenmez. Metin filtreleri tüm kişisel verileri tespit edemez.

## Entegrasyon ve maliyet

Her botun kendi ReviewedMemory nesnesini açın. Normal pilot oluşturucusuna reviewed_lookup=memory.lookup geçin. Var olan sunucu tarafı kabul ve içerik denetimlerini koruyun. Her nesneyi oluşturulduğu iş parçacığında kullanın ve kapatın. Özel mod ve komutlar hafızaya uğramaz. Onaylı eşleşme yoksa pilotun mevcut rotası çalışır. Büyük küçük harf ve noktalama korunur, yalnızca NFC ve boşluklar normalleştirilir. Engellenen veya hata veren kayıt sağlayıcıya gönderilmez. Geri çekme mevcut model ağırlıklarını ve eski dosyaları değiştirmez.

Her operatör kararından sonra GawatBaba için hazırlık kontrol edilir. En az 10, en çok 500 onaylı çift ve mevcut doğrulamalar gereklidir. İlk 10 çiftte 20 adımlık plan 10 yeni ve 10 eski örneği karıştırır. Daha fazla kayıtta tamamı aynı deneye girmeyebilir. Başka botlar GawatBaba eğitimine aktarılmaz. Yeniden deneme öncesi veri özetini tekrar kontrol edin.

```sh
python3 -m handlers.reviewed_memory --bot gawatbaba export reviewed-v1.jsonl
python3 -m scripts.gawatbaba_feedback reviewed-v1.jsonl --steps 20
```

Bu işlemler eğitimi başlatmaz. Adayı pilotun kör değerlendirmesinden geçirin. Canlı dağıtım ve harcama ayrıdır. Özelliği kapatmak için reviewed_lookup parametresini kaldırın. Telegram servisinde etkinleştirilmemiştir.
