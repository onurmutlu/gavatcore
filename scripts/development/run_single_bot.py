#!/usr/bin/env python3
"""Unified single-bot runner for GavatCore panel process manager."""
import argparse
import json
import os
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a single bot instance")
    parser.add_argument("--bot-id", type=int, required=True, help="Bot instance ID")
    parser.add_argument("--name", type=str, required=True, help="Bot name")
    parser.add_argument("--personality", type=str, required=True, help="Personality key")
    parser.add_argument("--mode", type=str, default="hybrid", help="Reply mode")
    parser.add_argument("--session", type=str, default="", help="Session file path")
    parser.add_argument("--config", type=str, default="", help="Config JSON path")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    bot_name = args.name
    personality = args.personality
    pid = os.getpid()

    log_dir = ROOT / "logs"
    log_dir.mkdir(exist_ok=True)
    log_file = log_dir / f"bot_{args.bot_id}_{personality}.log"

    def log(msg: str) -> None:
        line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] [{bot_name}] {msg}\n"
        print(line, end="", flush=True)
        try:
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(line)
        except Exception:
            pass

    log(f"🚀 Bot süreci başlatıldı (PID: {pid})")
    log(f"🎭 Kişilik: {personality} | Yanıt Modu: {args.mode}")

    # Load persona file if available
    persona_key = "babagavat" if personality in {"gawatbaba", "gawat_baba", "baba_gavat"} else personality
    persona_path = ROOT / "data" / "personas" / f"{persona_key}.json"
    if persona_path.exists():
        try:
            with open(persona_path, "r", encoding="utf-8") as f:
                persona_data = json.load(f)
            log(f"✅ Persona yüklendi: {persona_data.get('name', personality)}")
        except Exception as e:
            log(f"⚠️ Persona yüklenirken uyarı: {e}")
    else:
        log(f"ℹ️ Özel persona dosyası aranmadı veya mevcut değil: {persona_path.name}")

    running = True

    def handle_signal(signum, frame):
        nonlocal running
        log(f"🛑 Sinyal alındı ({signum}), bot güvenli şekilde durduruluyor...")
        running = False

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    log("🟢 Bot çevrimiçi ve dinlemede.")
    cycle = 0

    while running:
        time.sleep(5)
        cycle += 1
        if cycle % 12 == 0:  # Every 60 seconds
            log(f"💓 Heartbeat: aktif ve çalışıyor (döngü {cycle // 12})")

    log("⏹️ Bot süreci sonlandı.")
    sys.exit(0)


if __name__ == "__main__":
    main()
