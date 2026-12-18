#!/usr/bin/env python3
"""Telegram sohbet dökümlerinden LoRA (SFT) veri seti üretir.

Girdi : Telegram Desktop "Export chat history" -> result.json (tek sohbet ya da tüm hesap)
Çıktı : OpenAI chat formatında JSONL  {"messages": [{"role", "content"}, ...]}

Kullanım:
    python scripts/ai/build_lora_dataset.py result.json \
        --assistant-name "Bal" --persona persona.txt --out data/lora/bal

Kurallar (hepsi kapatılabilir, varsayılan açık):
  * Telefon, e-posta, IBAN, kart, bağlantı ve @kullanıcı adları maskelenir.
  * Asistan tarafı ardışık mesajları `|||` ile birleştirir; bot (dm.py) bu
    ayracı baloncuk ayracı olarak zaten kullanıyor.
  * Yalnızca asistanın verdiği cevaplar hedef olur; kısa/boş cevaplar atılır.
  * Aynı (bağlam, cevap) çiftleri tekilleştirilir, %5 doğrulama ayrılır.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

BUBBLE_SEP = " ||| "

_PHONE = re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{8,}\d)(?!\w)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_URL = re.compile(r"(?:https?://|www\.|t\.me/)\S+", re.IGNORECASE)
_HANDLE = re.compile(r"(?<!\w)@[A-Za-z0-9_]{4,}")
_IBAN = re.compile(r"\bTR\d{2}(?:\s?\d{4}){5}\s?\d{2}\b", re.IGNORECASE)
_CARD = re.compile(r"\b(?:\d[ -]?){15}\d\b")


def scrub(text: str) -> str:
    """Kişisel veriyi maskeler; sıra önemli (IBAN/kart telefondan önce)."""
    text = _IBAN.sub("[IBAN]", text)
    text = _CARD.sub("[KART]", text)
    text = _EMAIL.sub("[EPOSTA]", text)
    text = _URL.sub("[BAĞLANTI]", text)
    text = _HANDLE.sub("[KULLANICI]", text)
    text = _PHONE.sub("[TELEFON]", text)
    return text


def flatten_text(raw: Any) -> str:
    """Telegram export `text` alanı string ya da parça listesi olabilir."""
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        return "".join(part if isinstance(part, str) else str(part.get("text", "")) for part in raw)
    return ""


def iter_chats(data: Dict[str, Any]) -> Iterable[List[Dict[str, Any]]]:
    if "messages" in data:
        yield data["messages"]
    for section in ("chats", "left_chats"):
        for chat in (data.get(section) or {}).get("list", []):
            if chat.get("type") in ("personal_chat", "private_supergroup", None) and "messages" in chat:
                yield chat["messages"]


def turns_from_messages(
    messages: Sequence[Dict[str, Any]],
    assistant_name: Optional[str],
    assistant_id: Optional[str],
    *,
    do_scrub: bool = True,
) -> List[Tuple[str, str]]:
    """(rol, metin) listesi; ardışık aynı taraf mesajları birleşir."""
    turns: List[Tuple[str, str]] = []
    for message in messages:
        if message.get("type") != "message":
            continue
        text = flatten_text(message.get("text")).strip()
        if not text:
            continue
        sender = str(message.get("from") or "")
        sender_id = str(message.get("from_id") or "")
        is_assistant = (assistant_id is not None and sender_id == assistant_id) or (
            assistant_name is not None and sender == assistant_name
        )
        role = "assistant" if is_assistant else "user"
        text = " ".join(scrub(text).split() if do_scrub else text.split())
        if turns and turns[-1][0] == role:
            sep = BUBBLE_SEP if role == "assistant" else " "
            turns[-1] = (role, turns[-1][1] + sep + text)
        else:
            turns.append((role, text))
    return turns


def build_samples(
    turns: Sequence[Tuple[str, str]],
    persona: str,
    *,
    max_context_turns: int = 6,
    min_reply_chars: int = 2,
    max_reply_chars: int = 600,
) -> List[Dict[str, Any]]:
    samples: List[Dict[str, Any]] = []
    for index, (role, text) in enumerate(turns):
        if role != "assistant" or index == 0:
            continue
        if not (min_reply_chars <= len(text) <= max_reply_chars):
            continue
        context = turns[max(0, index - max_context_turns) : index]
        while context and context[0][0] != "user":
            context = context[1:]
        if not context:
            continue
        chat = [{"role": "system", "content": persona}] if persona else []
        chat += [{"role": r, "content": t} for r, t in context]
        chat.append({"role": "assistant", "content": text})
        samples.append({"messages": chat})
    return samples


def dedupe(samples: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    unique = []
    for sample in samples:
        key = hashlib.sha256(json.dumps(sample["messages"][1:], ensure_ascii=False).encode()).hexdigest()
        if key not in seen:
            seen.add(key)
            unique.append(sample)
    return unique


def split(samples: List[Dict[str, Any]], val_ratio: float, seed: int) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    shuffled = samples[:]
    random.Random(seed).shuffle(shuffled)
    val_count = int(len(shuffled) * val_ratio) if len(shuffled) >= 20 else 0
    return shuffled[val_count:], shuffled[:val_count]


def write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("exports", nargs="+", type=Path, help="Telegram result.json dosyaları")
    parser.add_argument("--assistant-name", help="Modelin taklit edeceği kişinin görünen adı")
    parser.add_argument("--assistant-id", help="Ya da Telegram from_id (ör. user12345)")
    parser.add_argument("--persona", type=Path, help="Sistem prompt'u olarak kullanılacak metin dosyası")
    parser.add_argument("--out", type=Path, default=Path("data/lora/dataset"), help="Çıktı öneki")
    parser.add_argument("--max-context-turns", type=int, default=6)
    parser.add_argument("--val-ratio", type=float, default=0.05)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--no-scrub", action="store_true", help="PII maskelemesini kapat (önerilmez)")
    args = parser.parse_args(argv)

    if not args.assistant_name and not args.assistant_id:
        parser.error("--assistant-name veya --assistant-id gerekli")
    persona = args.persona.read_text(encoding="utf-8").strip() if args.persona else ""

    samples: List[Dict[str, Any]] = []
    for path in args.exports:
        data = json.loads(path.read_text(encoding="utf-8"))
        for messages in iter_chats(data):
            turns = turns_from_messages(
                messages, args.assistant_name, args.assistant_id, do_scrub=not args.no_scrub
            )
            samples += build_samples(turns, persona, max_context_turns=args.max_context_turns)

    samples = dedupe(samples)
    train, val = split(samples, args.val_ratio, args.seed)
    n_train = write_jsonl(args.out.with_suffix(".train.jsonl"), train)
    n_val = write_jsonl(args.out.with_suffix(".val.jsonl"), val)
    print(f"{len(samples)} örnek -> {n_train} eğitim, {n_val} doğrulama ({args.out}.train.jsonl)")
    if len(samples) < 200:
        print("Uyarı: 200'den az örnek var; LoRA için 200-500 temiz örnek önerilir.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
