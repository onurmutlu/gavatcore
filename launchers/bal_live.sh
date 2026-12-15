#!/bin/sh
# 🍯 Bal — Mac'i sunucu gibi kullanmak için servis betiği
# Kullanım: launchers/bal_live.sh {auth|groups|shop|run|start|stop|restart|status|logs|follow|install-service|uninstall-service}
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PYTHON="$ROOT/.venv/bin/python"
LAUNCHER="$ROOT/launchers/bal_launcher.py"
PID_FILE="$ROOT/data/bal_live.pid"
LOG_FILE="$ROOT/logs/bal_live.log"
LABEL="com.siyahkare.gavatcore.bal"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

mkdir -p "$ROOT/logs" "$ROOT/data"
cd "$ROOT"

is_running() {
  [ -s "$PID_FILE" ] || return 1
  kill -0 "$(cat "$PID_FILE")" 2>/dev/null
}

case "${1:-help}" in
  auth)    exec "$PYTHON" "$LAUNCHER" auth ;;
  run)     exec "$PYTHON" "$LAUNCHER" start ;;
  groups)  exec "$PYTHON" "$LAUNCHER" groups ;;
  shop)    exec "$PYTHON" "$ROOT/launchers/bal_stars_shop.py" ;;
  start)
    if is_running; then echo "Bal zaten çalışıyor (PID $(cat "$PID_FILE"))."; exit 0; fi
    "$PYTHON" "$LAUNCHER" check || exit 1
    # caffeinate: Mac prize takılıyken uykuya geçmesin
    nohup /usr/bin/caffeinate -is "$PYTHON" "$LAUNCHER" start >> "$LOG_FILE" 2>&1 &
    echo $! > "$PID_FILE"; sleep 3
    if is_running; then echo "🍯 Bal başladı (PID $(cat "$PID_FILE")). Log: $LOG_FILE"
    else echo "Bal başlatılamadı:"; tail -n 30 "$LOG_FILE"; exit 1; fi ;;
  stop)
    if is_running; then kill "$(cat "$PID_FILE")"; echo "Bal durduruldu."; else echo "Bal çalışmıyor."; fi
    : > "$PID_FILE" ;;
  restart) "$0" stop; sleep 2; "$0" start ;;
  status)
    if is_running; then echo "🍯 Bal çalışıyor (PID $(cat "$PID_FILE"))."; else echo "Bal çalışmıyor (nohup modu)."; fi
    launchctl list 2>/dev/null | grep "$LABEL" && echo "(launchd servisi yüklü)" || true ;;
  logs)    tail -n "${2:-80}" "$LOG_FILE" ;;
  follow)  tail -f "$LOG_FILE" ;;
  install-service)
    "$PYTHON" "$LAUNCHER" check || { echo "Önce: $0 auth"; exit 1; }
    "$0" stop >/dev/null 2>&1 || true
    mkdir -p "$HOME/Library/LaunchAgents"
    cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/caffeinate</string><string>-is</string>
    <string>$PYTHON</string><string>$LAUNCHER</string><string>start</string>
  </array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$LOG_FILE</string>
  <key>StandardErrorPath</key><string>$LOG_FILE</string>
</dict></plist>
PL
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "✅ Servis kuruldu: açılışta başlar, çökerse yeniden başlar. Log: $LOG_FILE" ;;
  uninstall-service)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"; echo "Servis kaldırıldı." ;;
  *) echo "Kullanım: $0 {auth|groups|shop|run|start|stop|restart|status|logs [n]|follow|install-service|uninstall-service}"; exit 1 ;;
esac
