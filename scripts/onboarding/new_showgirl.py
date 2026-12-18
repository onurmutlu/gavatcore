#!/usr/bin/env python3
"""Yeni pilot showgirl için GavatCore kurulum dosyalarını üretir (Bal şablonundan).

    python scripts/onboarding/new_showgirl.py lara_x --display "🌙 Lara X" --username larax_official

Üretilenler (var olan dosya ezilmez):
  data/personas/<slug>.json   persona + güvenli varsayılanlar (spam kapalı, gerçek metinler TODO)
  config/<slug>_shop.json     Stars mağaza ayarı (satış kapalı, fiyatlar boş)
  reports/<slug>_kurulum_raporu.md  müşteriye gösterilecek kurulum raporu

Telefon numarası komut satırından verilir (--phone) ve yalnızca persona dosyasına yazılır;
`data/personas/` içindeki dosyaları herkese açık bir repoya commit etme.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{2,30}$")
USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{4,31}$")
TODO = "TODO"

TEMPLATE_KEYS_TO_RESET = (
    "persona", "services_menu", "engaging_messages", "engaging_messages_by_time",
    "reply_messages", "flirt_templates", "bot_config", "spam_groups",
)


def build_persona(template: Dict[str, Any], slug: str, display: str, username: str, phone: Optional[str]) -> Dict[str, Any]:
    persona = dict(template)
    persona.update(
        username=username,
        telegram_handle=f"@{username}",
        telegram_username=username,
        display_name=display,
        telegram_first_name=display,
        telegram_last_name="",
        phone=phone or "",
        user_id=None,
        created_at=datetime.now().replace(microsecond=0).isoformat(),
        # Güvenli varsayılanlar: spam ve otomatik grup mesajı yeni pilotta kapalı başlar.
        autospam=False,
        group_spam_enabled=False,
        group_spam_aggressive=False,
        spam_groups=[],
        reply_mode="hybrid",
        safe_mode=True,
        needs_review=True,
        stars_shop={"bot_username": "", "config": f"config/{slug}_shop.json"},
    )
    persona["persona"] = {
        "age": TODO,
        "style": TODO,
        "role": TODO,
        "gpt_prompt": (
            f"{TODO}: {display} karakterinin üslubunu, sınırlarını ve neleri asla yapmayacağını yaz. "
            "Reşit olmayanlarla ilgili hiçbir içerik üretme. Kullanıcı gerçek kişi olup olmadığını sorarsa "
            "dürüstçe yapay zekâ destekli bir hesap olduğunu söyle."
        ),
    }
    persona["services_menu"] = TODO
    persona["engaging_messages"] = []
    persona["engaging_messages_by_time"] = {}
    persona["reply_messages"] = [f"Selam! {TODO}"]
    persona["flirt_templates"] = []
    return persona


def build_shop(template: Dict[str, Any], display: str, username: str) -> Dict[str, Any]:
    shop = {
        "shop_username": "",
        "shop_title": f"{display} mağazası",
        "sales_enabled": False,
        "support": "@SiyahKare",
        "products": {},
    }
    for key, product in template.get("products", {}).items():
        new_key = key.split("_", 1)[-1] if "_" in key else key
        shop["products"][f"{new_key}"] = {
            "title": product["title"].replace("Bal", display)[:32],
            "description": product["description"].replace("Bal", display)[:255],
            "stars": None,
            "content": f"Ödemen alındı, teşekkürler. @{username} hesabından kısa süre içinde yazılacak. Sorun olursa: @SiyahKare",
        }
    return shop


def build_report(slug: str, display: str, username: str) -> str:
    return f"""# {display} — GavatCore kurulum raporu

Tarih: {datetime.now():%d.%m.%Y}

## Kurulan
- Telegram hesabı: @{username} (GavatCore panelinden izlenir)
- Karakter ve üslup dosyası hazır; metinleri birlikte netleştireceğiz
- Telegram Stars satış botu için ayar dosyası hazır (satış, fiyatlar belirlenene kadar kapalı)
- Hesap güvenliği: toplu grup mesajı varsayılan olarak kapalı, yalnızca gelen mesajlara cevap verilir

## Senin yapacakların
1. Hesaba ilk girişte Telegram'dan gelen doğrulama kodunu paylaşman (ve varsa iki adımlı şifre).
2. Profil biyografisinde hesabın yapay zekâ destekli olduğunu belirten satırın kalması.
3. Satışa açılacak içeriklerin (fotoğraf/video/ses) senin kendi içeriğin olduğunu ve paylaşım iznini onaylaman.
4. Ürün listesi ve Stars fiyatlarını onaylaman.

## Çalışma şekli
- Bot gelen mesajlara karakterin üslubuyla cevap verir; bir kullanıcı gerçek kişi olup olmadığını sorarsa dürüstçe cevaplar.
- Takıldığı ya da senin devreye girmen gereken konuşmalarda sana devreder (hibrit mod).
- Ödemeler Telegram Stars ile ayrı mağaza botundan alınır; iadeler ve sorunlu ödemeler için destek: @SiyahKare.
- İstediğin an botu durdurabilir ya da içerik kısıtlayabilirsin.

## Kar paylaşımı
- Oran ve ödeme takvimi: {TODO} (yazılı olarak netleştirilecek)

## Açık maddeler
- [ ] Karakter metinleri ({TODO} alanları)
- [ ] Stars fiyatları ve satışın açılması
- [ ] 18+ içerik için yaş doğrulama ve içerik sınırları
"""


def write_new(path: Path, content: str) -> bool:
    if path.exists():
        print(f"  atlandı (zaten var): {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    print(f"  oluşturuldu: {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    return True


def main(argv: Optional[Sequence[str]] = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("slug", help="küçük harf kimlik (ör. lara_x)")
    parser.add_argument("--display", required=True, help="Telegram'da görünen ad")
    parser.add_argument("--username", required=True, help="Telegram kullanıcı adı (@ olmadan)")
    parser.add_argument("--phone", help="giriş numarası (+90...); yalnızca persona dosyasına yazılır")
    args = parser.parse_args(argv)

    if not SLUG_RE.match(args.slug):
        parser.error("slug küçük harfle başlamalı; küçük harf, rakam ve _ içermeli (3-31 karakter)")
    username = args.username.lstrip("@")
    if not USERNAME_RE.match(username):
        parser.error("geçersiz Telegram kullanıcı adı")

    persona_template = json.loads((root / "data/personas/bal.json").read_text(encoding="utf-8"))
    shop_template = json.loads((root / "config/bal_shop.json").read_text(encoding="utf-8"))

    persona = build_persona(persona_template, args.slug, args.display, username, args.phone)
    shop = build_shop(shop_template, args.display, username)
    print(f"{args.slug} için dosyalar:")
    write_new(root / f"data/personas/{args.slug}.json", json.dumps(persona, ensure_ascii=False, indent=2) + "\n")
    write_new(root / f"config/{args.slug}_shop.json", json.dumps(shop, ensure_ascii=False, indent=2) + "\n")
    write_new(root / f"reports/{args.slug}_kurulum_raporu.md", build_report(args.slug, args.display, username))

    print(
        f"""
Sonraki adımlar:
  1. {args.slug}.json içindeki TODO alanlarını doldur (persona, menü, mesajlar).
  2. python launchers/bal_launcher.py auth --slug {args.slug}     # ilk giriş (kod)
  3. config/bots.json içine ekle:
       "{args.slug}": {{"command": ["launchers/bal_launcher.py", "start", "--slug", "{args.slug}"],
                       "session": "sessions/_<telefon>", "enabled": true, "no_restart_exit_codes": [2]}}
  4. BotFather'dan mağaza botu aç; .env'ye {args.slug.upper()}_SHOP_BOT_TOKEN yaz, {args.slug}_shop.json'da
     shop_username ve Stars fiyatlarını gir, sonra: python launchers/bal_stars_shop.py --slug {args.slug}
"""
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
