#!/usr/bin/env bash
# Assembles a development .app bundle in dist/.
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
# macOS ties privacy grants to the code signature. An ad-hoc signature is a hash of this exact
# build, so every rebuild loses Screen & System Audio Recording access; a certificate keeps it.
IDENTITY="${TELEPROMPTER_SIGN_IDENTITY:-$(security find-identity -v -p codesigning 2>/dev/null \
  | sed -n 's/.*"\(Apple Development: [^"]*\)".*/\1/p' | head -n 1)}"
if [ "${TELEPROMPTER_ADHOC_SIGN:-0}" = "1" ]; then
  codesign --force --sign - --timestamp=none "$APP"
  echo "Ad-hoc signed beta build (Gatekeeper will require a manual first open)"
elif [ -n "$IDENTITY" ]; then
  codesign --force --sign "$IDENTITY" --timestamp=none "$APP"
  echo "Signed with \"$IDENTITY\" (permissions survive rebuilds)"
else
  codesign --force --sign - --timestamp=none "$APP"
  echo "Ad-hoc signed: macOS asks for permissions again after every rebuild" \
    "(set TELEPROMPTER_SIGN_IDENTITY or add an Apple Development certificate)"
fi
echo "Built $APP"
echo "Run: open \"$APP\"   (the Python runtime is started from services/ai-runtime/.venv)"
