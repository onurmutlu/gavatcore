#!/bin/sh
# Start Baron bot using the official baron_live launcher
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
ACTION="${1:-start}"
if [ "$#" -gt 0 ]; then
    shift
fi
exec "$ROOT/launchers/baron_live.sh" "$ACTION" "$@"
