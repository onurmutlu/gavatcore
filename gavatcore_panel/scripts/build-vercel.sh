#!/usr/bin/env bash
set -euo pipefail
: "${FLUTTER_VERSION:?Set reviewed Flutter release tag}"
if [[ ! "$FLUTTER_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "Flutter version must be an exact release tag" >&2
  exit 1
fi
if ! command -v flutter >/dev/null; then
  git clone --depth 1 --branch "$FLUTTER_VERSION" https://github.com/flutter/flutter.git "$PWD/.flutter-sdk"
  export PATH="$PWD/.flutter-sdk/bin:$PATH"
fi
flutter --version
flutter pub get
flutter build web --release --dart-define=API_BASE_URL=/api --dart-define=WS_URL=wss://api-gavatcore.siyahkare.com/ws --dart-define=DEBUG_API=false --dart-define=ADAPTIVE_API_ENABLED=false
