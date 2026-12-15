#!/usr/bin/env python3
"""
🧩 GavatCore Bot Supervisor — tüm botlar tek launcher'dan, birbirinden izole
=========================================================================

Her bot kendi süreç grubunda, kendi "bekçi" (keeper) süreciyle çalışır:
  • Bir bot çökerse yalnızca o bot yeniden başlatılır (artan bekleme ile).
  • Bir botu durdurmak/yeniden başlatmak diğerlerine dokunmaz.
  • Her Telegram oturumu dosya kilidiyle korunur: aynı oturumu iki süreç
    (iki bot ya da bot + tarama aracı) asla aynı anda açamaz.
  • Her botun ayrı logu vardır: logs/bots/<bot>.log

Botlar config/bots.json içinde tanımlanır.

Komutlar:
    bot_supervisor.py up                 # enabled olan tüm botları başlat (çalışanlara dokunmaz)
    bot_supervisor.py up --wait          # başlat ve bekçileri izle (launchd servisi bunu kullanır)
    bot_supervisor.py start <bot>        # tek botu başlat (enabled=false olsa da)
    bot_supervisor.py stop <bot>|all     # tek botu ya da hepsini durdur
    bot_supervisor.py restart <bot>
    bot_supervisor.py status
    bot_supervisor.py check              # yapılandırmayı doğrula (çakışan oturum vb.)
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/bots.json"
STATE = ROOT / "data/runtime/bots"
LOGS = ROOT / "logs/bots"
BACKOFF = [5, 10, 30, 60, 120, 300]
STABLE_AFTER = 600  # bu kadar saniye ayakta kalan bot için bekleme sıfırlanır


# ---------------- yapılandırma ----------------
def load_registry(path: Path = CONFIG) -> Dict[str, Dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    bots = data["bots"]
    validate_registry(bots)
    return bots


def validate_registry(bots: Dict[str, Dict[str, Any]], root: Path = ROOT) -> None:
    seen: Dict[str, str] = {}
    for name, bot in bots.items():
        if not name.replace("_", "").isalnum():
            raise ValueError(f"Geçersiz bot adı: {name}")
        cmd = bot.get("command")
        if not cmd or not isinstance(cmd, list):
            raise ValueError(f"{name}: command listesi gerekli")
        if not (root / cmd[0]).exists():
            raise ValueError(f"{name}: betik bulunamadı: {cmd[0]}")
        session = bot.get("session")
        if session:
            key = session_key(session)
            if key in seen:
                raise ValueError(f"Oturum çakışması: '{name}' ve '{seen[key]}' aynı oturumu kullanıyor ({session})")
            seen[key] = name


def session_key(session: str) -> str:
    s = session[:-8] if session.endswith(".session") else session
    return Path(s).name


# ---------------- durum dosyaları ----------------
def pid_file(name: str) -> Path:
    return STATE / f"{name}.keeper.pid"


def stop_flag(name: str) -> Path:
    return STATE / f"{name}.stopped"


def session_lock_path(session: str) -> Path:
    return STATE / f"session_{session_key(session)}.lock"


def read_pid(path: Path) -> Optional[int]:
    try:
        pid = int(path.read_text().strip())
    except (OSError, ValueError):
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        pass
    return pid


def keeper_running(name: str) -> Optional[int]:
    return read_pid(pid_file(name))


class SessionLock:
    """Oturum başına özel kilit. Başka bir süreç tutuyorsa hemen hata verir."""

    def __init__(self, session: Optional[str]) -> None:
        self.session = session
        self.handle = None

    def acquire(self) -> bool:
        if not self.session:
            return True
        STATE.mkdir(parents=True, exist_ok=True)
        self.handle = open(session_lock_path(self.session), "a+")
        try:
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.handle.close()
            self.handle = None
            return False
        self.handle.seek(0)
        self.handle.truncate()
        self.handle.write(str(os.getpid()))
        self.handle.flush()
        return True

    def release(self) -> None:
        if self.handle:
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            self.handle.close()
            self.handle = None


def log(name: str, msg: str) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [supervisor] {msg}\n"
    with open(LOGS / f"{name}.log", "a", encoding="utf-8") as f:
        f.write(line)


def next_backoff(failures: int) -> int:
    return BACKOFF[min(failures, len(BACKOFF) - 1)]


# ---------------- bekçi (her bot için ayrı süreç) ----------------
def run_keeper(name: str, bot: Dict[str, Any], python: str = sys.executable) -> int:
    STATE.mkdir(parents=True, exist_ok=True)
    pid_file(name).write_text(str(os.getpid()))
    lock = SessionLock(bot.get("session"))
    if not lock.acquire():
        log(name, f"❌ Oturum başka bir süreçte açık ({bot.get('session')}). Bot başlatılmadı.")
        pid_file(name).unlink(missing_ok=True)
        return 3
    child: Optional[subprocess.Popen] = None
    stopping = False

    def on_term(signum: int, frame: Any) -> None:
        nonlocal stopping
        stopping = True
        if child and child.poll() is None:
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)
    no_restart = set(bot.get("no_restart_exit_codes", []))
    failures = 0
    try:
        while not stopping and not stop_flag(name).exists():
            started = time.time()
            log(name, f"▶️ Başlatılıyor: {' '.join(bot['command'])}")
            with open(LOGS / f"{name}.log", "a", encoding="utf-8") as out:
                child = subprocess.Popen(
                    [python, *bot["command"]], cwd=ROOT, stdout=out, stderr=subprocess.STDOUT,
                    start_new_session=True, env={**os.environ, "PYTHONUNBUFFERED": "1", "GAVATCORE_SESSION_LOCK_HELD": "1"},
                )
                code = child.wait()
            if stopping or stop_flag(name).exists():
                break
            if code in no_restart:
                log(name, f"⛔ Çıkış kodu {code}: yeniden başlatılmayacak (ör. oturum yetkili değil).")
                break
            failures = 0 if time.time() - started > STABLE_AFTER else failures + 1
            wait = next_backoff(failures - 1 if failures else 0)
            log(name, f"⚠️ Bot kapandı (kod {code}). {wait} sn sonra yeniden başlatılacak.")
            for _ in range(wait):
                if stopping or stop_flag(name).exists():
                    break
                time.sleep(1)
    finally:
        if child and child.poll() is None:
            try:
                os.killpg(child.pid, signal.SIGTERM)
                child.wait(timeout=20)
            except Exception:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except Exception:
                    pass
        lock.release()
        pid_file(name).unlink(missing_ok=True)
        log(name, "⏹️ Bekçi durdu.")
    return 0


# ---------------- yönetim komutları ----------------
def spawn_keeper(name: str) -> int:
    if (pid := keeper_running(name)):
        print(f"• {name}: zaten çalışıyor (bekçi PID {pid})")
        return pid
    stop_flag(name).unlink(missing_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "_keeper", name], cwd=ROOT,
        stdout=subprocess.DEVNULL, stderr=open(LOGS / f"{name}.log", "a"), start_new_session=True,
    )
    time.sleep(1.5)
    if proc.poll() is not None:
        print(f"✗ {name}: başlatılamadı (kod {proc.returncode}) — logs/bots/{name}.log")
    else:
        print(f"✓ {name}: başlatıldı (bekçi PID {proc.pid})")
    return proc.pid


def stop_keeper(name: str, timeout: int = 30) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    stop_flag(name).write_text(str(time.time()))
    pid = keeper_running(name)
    if not pid:
        print(f"• {name}: çalışmıyor")
        return
    os.kill(pid, signal.SIGTERM)
    for _ in range(timeout):
        if not keeper_running(name):
            print(f"✓ {name}: durduruldu")
            return
        time.sleep(1)
    print(f"✗ {name}: {timeout} sn içinde durmadı (PID {pid})")


def status(bots: Dict[str, Dict[str, Any]]) -> None:
    print(f"{'BOT':12} {'DURUM':12} {'BEKÇİ':>7}  {'OTURUM':28} AÇIK")
    for name, bot in bots.items():
        pid = keeper_running(name)
        state = "çalışıyor" if pid else ("durduruldu" if stop_flag(name).exists() else "kapalı")
        print(f"{name:12} {state:12} {pid or '-':>7}  {str(bot.get('session') or '-'):28} {'evet' if bot.get('enabled') else 'hayır'}")


def up(bots: Dict[str, Dict[str, Any]], wait: bool) -> None:
    targets = [n for n, b in bots.items() if b.get("enabled")]
    for name in targets:
        if stop_flag(name).exists() and wait:
            continue  # kullanıcı elle durdurduysa servis yeniden açmaz
        spawn_keeper(name)
    if not wait:
        return
    print("👀 Bekçiler izleniyor (Ctrl+C ile çık; botlar çalışmaya devam eder).")
    while True:
        time.sleep(30)
        for name in targets:
            if not keeper_running(name) and not stop_flag(name).exists():
                spawn_keeper(name)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["up", "start", "stop", "restart", "status", "check", "_keeper"])
    ap.add_argument("bot", nargs="?")
    ap.add_argument("--wait", action="store_true")
    args = ap.parse_args(argv)
    bots = load_registry()
    if args.command == "check":
        print(f"✓ {len(bots)} bot tanımlı, oturum çakışması yok.")
        return 0
    if args.command == "status":
        status(bots)
        return 0
    if args.command == "up":
        up(bots, args.wait)
        return 0
    if args.command == "stop" and args.bot == "all":
        for name in bots:
            stop_keeper(name)
        return 0
    if not args.bot or args.bot not in bots:
        print(f"Bot adı gerekli: {', '.join(bots)}")
        return 1
    if args.command == "_keeper":
        return run_keeper(args.bot, bots[args.bot])
    if args.command == "start":
        spawn_keeper(args.bot)
    elif args.command == "stop":
        stop_keeper(args.bot)
    elif args.command == "restart":
        stop_keeper(args.bot)
        spawn_keeper(args.bot)
    return 0


if __name__ == "__main__":
    sys.exit(main())
