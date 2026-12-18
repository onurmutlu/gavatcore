# LoRA veri seti ve yayın rehberi

1. Telegram Desktop → ilgili sohbet → ⋮ → *Export chat history* → Format: **JSON**, medya kapalı.
2. `persona.txt` dosyasına karakterin sistem prompt'unu yaz (panelden kopyalayabilirsin).
3. `python scripts/ai/build_lora_dataset.py result.json --assistant-name "Bal" --persona persona.txt --out data/lora/bal`
4. Çıkan `bal.train.jsonl` / `bal.val.jsonl` dosyalarını gözle kontrol et (telefon, isim vb. sızdı mı?).
   Gizli veri taşıyan dosyaları repoya commit etme; `data/lora/` yerelde kalsın.
5. Eğitim (RunPod/Vast, QLoRA) ve vLLM ile OpenAI uyumlu uç nokta açıldıktan sonra `.env`:
   `GROK_BASE_URL=<uç nokta>/openai/v1`, `GROK_API_KEY=<anahtar>`, `GROK_MODEL=<model adı>`
   (`services/ai/grok_client.py` OpenAI uyumlu istemcidir; kod değişikliği gerekmez.)

Not: Veri setindeki kişiler (müşteriler) adına konuşmuyoruz; yalnızca asistan cevapları hedef alınır,
müşteri mesajları bağlam olarak kalır ve kişisel veriler maskelenir. Sohbet sahibi kişilerin
dökümünü kullanma izni (ör. Bal'ın onayı) kayıt altında olmalı.
