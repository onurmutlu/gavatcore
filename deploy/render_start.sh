#!/usr/bin/env bash
set -euo pipefail

: "${GAVATCORE_DATA_DIR:?GAVATCORE_DATA_DIR must be set}"
: "${PORT:?PORT must be set}"

mkdir -p "$GAVATCORE_DATA_DIR/personas" "$GAVATCORE_DATA_DIR/profiles"
for directory in personas profiles; do
    if [[ -d "data/$directory" ]]; then
        cp -an "data/$directory/." "$GAVATCORE_DATA_DIR/$directory/"
    fi
done

exec uvicorn apis.miniapp_api:app --host 0.0.0.0 --port "$PORT"
