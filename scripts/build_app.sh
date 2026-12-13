#!/usr/bin/env bash
# Assembles a development .app bundle (ad-hoc signed) in dist/.
# A bundle with a stable identifier is required for macOS privacy prompts
# (microphone, Screen & System Audio Recording) to be attributed to the app.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export DEVELOPER_DIR="${DEVELOPER_DIR:-/Library/Developer/CommandLineTools}"
(cd "$ROOT/apps/macos" && swift build -c release --product AITeleprompter)
APP="$ROOT/dist/AITeleprompter.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS"
cp "$ROOT/apps/macos/.build/release/AITeleprompter" "$APP/Contents/MacOS/"
cp "$ROOT/apps/macos/Resources/Info.plist" "$APP/Contents/"
codesign --force --sign - --timestamp=none "$APP"
echo "Built $APP"
echo "Run: open \"$APP\"   (the Python runtime is started from services/ai-runtime/.venv)"
