# 🍯 Bal Bot (@balkutusuu)

Tatlı dilli, neşeli ve hafif flörtöz Telegram persona botu. DM'lere GPT destekli kısa cevaplar verir, seçilen gruplara saate göre sohbet başlatıcı mesajlar atar. Baskı, manipülasyon ve müstehcenlik içermez; ödeme yalnızca Telegram Stars (ayrı mağaza botu).

## Dosyalar

| Dosya | Görevi |
| --- | --- |
| `data/personas/bal.json` | Kimlik, menü, grup mesajları, saat dilimleri, limitler |
| `config/bal_shop.json` | Stars mağazası: ürünler, Stars fiyatları, teslim mesajları, satış açık/kapalı |
| `launchers/bal_stars_shop.py` | Stars mağaza botu (Baron'un `StarsShop` altyapısını kullanır) |
| `character_engine/character_config/balkutusuu.json` | Character engine karakter kaydı (ton, şablon cevaplar, GPT ve humanizer ayarları) |
| `gpt/prompts/balbot_prompt.py` | Sistem promptu, devam promptu, hizmet listesi (`BalPromptUtils`) |
| `launchers/bal_launcher.py` | Bot: `auth`, `start`, `check`, `groups` komutları |
| `launchers/bal_live.sh` | Başlat/durdur/log ve macOS launchd servisi |
| `tests/test_bal_bot.py` | Persona, karakter, prompt ve launcher mantığı testleri (Telegram'a bağlanmaz) |

Kayıtlar: `services/telegram/bot_manager/bot_config.py` ve `bot_system.py` içinde `bal`; `character_engine/character_manager.py` içinde `ALLOWED_CHARACTERS` listesinde `balkutusuu`.

## Kurulum ve çalıştırma

```bash
cd ~/code/gavatcore
launchers/bal_live.sh auth             # Telegram kodu (+ varsa 2FA)
launchers/bal_live.sh groups           # grupları listele → bal.json "spam_groups"
launchers/bal_live.sh run              # ön planda dene (Ctrl+C)
launchers/bal_live.sh install-service  # 7/24 servis
launchers/bal_live.sh follow           # canlı log
```

Diğer komutlar: `start`, `stop`, `restart`, `status`, `logs [n]`, `uninstall-service`.
`bal.json` değişince: servis kuruluysa `install-service`, değilse `restart`.

## Stars ile ödeme

Stars ödemesi yalnızca BotFather botlarıyla alınabilir; @balkutusuu hesabı fatura kesemez. Akış: kullanıcı Bal'dan menüyü alır → mağaza botuna `/shop` yazar → `/buy bal_dm` gibi ürünü seçer → Telegram Stars faturası → ödeme doğrulanınca teslim mesajı otomatik gider.

1. BotFather'da mağaza botu aç, token'ı `.env` → `BAL_SHOP_BOT_TOKEN=...`
2. `config/bal_shop.json`: `shop_username`, her ürünün `stars` fiyatı, VIP davet bağlantısı, sonra `"sales_enabled": true`
3. `bal.json` menüsündeki `BAL_SHOP_BOT` yazısını mağaza botunun kullanıcı adıyla değiştir
4. `launchers/bal_live.sh shop` (ön planda) — fiyatsız ürünle satış açılmaya çalışılırsa başlamaz

Siparişler `data/bal_shop.sqlite3` içinde tutulur. Mağaza botunda: `/shop`, `/buy <ürün>`, `/orders`, `/paysupport`.

## Grup mesajları

| Saat | Havuz |
| --- | --- |
| 09:00–12:00 | genel + sabah |
| 12:00–18:00 | genel |
| 18:00–23:00 | genel + akşam |
| 23:00–02:00 | genel + gece |
| 02:00–09:00 | gönderim yok (`spam_quiet_hours`) |

Turlar arası 5–10 dk (`spam_interval_min/max`), gruplar arası 8–20 sn. Yakın zamanda kullanılan mesaj tekrar seçilmez. Yalnızca `spam_groups` listesindeki gruplara yazar.

## Limitler

- Dakikada en fazla 5 DM yanıtı, aynı kişiye en az 4 sn arayla
- FloodWait'te istenen süre kadar bekler; yazma izni olmayan/banlı grubu listeden çıkarır
- Session yetkili değilse çalışmaz

## Testler

```bash
.venv/bin/python -m pytest tests/test_bal_bot.py -v
```

## Yapılacaklar

- [ ] BotFather mağaza botu + `BAL_SHOP_BOT_TOKEN`
- [ ] `config/bal_shop.json` → Stars fiyatları, VIP davet bağlantısı, `sales_enabled`
- [ ] `bal.json` menüsünde `BAL_SHOP_BOT` yerine bot kullanıcı adı
- [ ] İlk Telegram girişi (`auth`) ve `spam_groups` listesi
- [ ] İlk haftalarda `dm_invite_enabled` kapatılması önerilir
