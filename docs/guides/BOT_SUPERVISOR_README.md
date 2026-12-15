# 🧩 Bot Supervisor — tüm botlar tek launcher'dan, izole

Her bot kendi süreç grubunda ve kendi bekçi (keeper) süreciyle çalışır. Bir botun çökmesi, durdurulması ya da yeniden başlatılması diğerlerini etkilemez. Her Telegram oturumu dosya kilidiyle korunur; aynı oturumu iki süreç aynı anda açamaz.

## Dosyalar

| Dosya | Görevi |
| --- | --- |
| `config/bots.json` | Bot listesi: komut, oturum, açık/kapalı, yeniden başlatılmayacak çıkış kodları |
| `launchers/bot_supervisor.py` | Bekçiler, oturum kilitleri, yeniden başlatma |
| `launchers/bots.sh` | Kısa komutlar ve macOS servisi |
| `logs/bots/<bot>.log` | Her botun ayrı logu |
| `data/runtime/bots/` | Bekçi PID'leri, durdurma işaretleri, oturum kilitleri |

## Komutlar

```bash
launchers/bots.sh check              # yapılandırmayı doğrula (çakışan oturum, eksik betik)
launchers/bots.sh up                 # açık (enabled) tüm botları başlat
launchers/bots.sh status
launchers/bots.sh stop lara          # yalnızca Lara durur
launchers/bots.sh start lara
launchers/bots.sh restart bal
launchers/bots.sh stop all
launchers/bots.sh follow baron       # canlı log
launchers/bots.sh install-service    # açılışta otomatik, 7/24
launchers/bots.sh uninstall-service
```

Servis kuruluyken elle durdurulan bot, servis tarafından yeniden açılmaz; `start` ile açılır.

## Yeniden başlatma kuralları

- Çöken bot 5 → 10 → 30 → 60 → 120 → 300 sn bekleyip yeniden başlar; 10 dakika ayakta kalırsa bekleme sıfırlanır.
- `no_restart_exit_codes` içindeki kodlarla çıkan bot yeniden başlatılmaz (Bal: 2 = oturum yetkili değil).

## Eski başlatıcılardan geçiş

Supervisor'a geçmeden önce eski yöntemleri kapatın, yoksa aynı hesaba iki süreç bağlanır:

```bash
launchers/baron_live.sh stop
launchers/bal_live.sh uninstall-service ; launchers/bal_live.sh stop
```

Baron artık `--with-lara` olmadan çalışır; Lara ayrı bot olarak (`lara`) başlar.

## Yeni bot eklemek

`config/bots.json` içine `komut`, `session` ve `enabled` ile bir giriş ekleyip `launchers/bots.sh check` çalıştırın. Aynı oturumu kullanan iki giriş reddedilir.

## Botları durdurmadan tarama

Tarama aracı da oturum kilidine uyar. Botları durdurmamak için aynı hesaba ikinci bir giriş (ayrı oturum) açılır:

```bash
.venv/bin/python tools/arayis_market_scan.py --session sessions/_905325566496_scan --phone +905325566496
```

İlk seferde kod sorulur; sonraki taramalarda gerekmez.
