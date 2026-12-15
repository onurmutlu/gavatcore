#!/bin/sh
# 🧩 Tüm botlar tek launcher'dan, birbirinden izole.
# Kullanım: launchers/bots.sh {up|start <bot>|stop <bot>|stop all|restart <bot>|status|logs <bot> [n]|follow <bot>|check|install-service|uninstall-service}
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PYTHON="$ROOT/.venv/bin/python"
SUP="$ROOT/launchers/bot_supervisor.py"
LABEL="com.siyahkare.gavatcore.bots"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
cd "$ROOT"

case "${1:-help}" in
  up|start|stop|restart|status|check) exec "$PYTHON" "$SUP" "$@" ;;
  logs)   tail -n "${3:-80}" "$ROOT/logs/bots/${2:?bot adı}.log" ;;
  follow) tail -f "$ROOT/logs/bots/${2:?bot adı}.log" ;;
  install-service)
    "$PYTHON" "$SUP" check
    mkdir -p "$HOME/Library/LaunchAgents" "$ROOT/logs/bots"
    cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/caffeinate</string><string>-is</string>
    <string>$PYTHON</string><string>$SUP</string><string>up</string><string>--wait</string>
  </array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$ROOT/logs/bots/_supervisor.log</string>
  <key>StandardErrorPath</key><string>$ROOT/logs/bots/_supervisor.log</string>
</dict></plist>
PL
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "✅ Servis kuruldu: açılışta tüm açık botlar başlar; çöken bot tek başına yeniden başlar." ;;
  uninstall-service)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    "$PYTHON" "$SUP" stop all
    echo "Servis kaldırıldı, botlar durduruldu." ;;
  *) sed -n 2,3p "$0"; exit 1 ;;
esac
