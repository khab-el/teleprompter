#!/usr/bin/env bash
# Builds an Apple Silicon beta app that installs its Python runtime and models on first launch.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
[[ "$(uname -m)" == "arm64" ]] || {
  echo "Build this beta on Apple Silicon (arm64)." >&2
  exit 1
}
UV="$(command -v uv)" || {
  echo "uv is required. Install it from https://docs.astral.sh/uv/" >&2
  exit 1
}

export TELEPROMPTER_ADHOC_SIGN=1
"$ROOT/scripts/build_app.sh"

DIST="$ROOT/dist"
STAGE="$DIST/AITeleprompter-beta"
APP="$STAGE/AITeleprompter.app"
RESOURCES="$APP/Contents/Resources"
rm -rf "$STAGE"
mkdir -p "$STAGE"
ditto "$DIST/AITeleprompter.app" "$APP"
mkdir -p "$RESOURCES/runtime-src" "$RESOURCES/prompts" "$RESOURCES/scripts"
cp -L "$UV" "$RESOURCES/uv"
chmod 755 "$RESOURCES/uv"
cp "$ROOT/services/ai-runtime/pyproject.toml" "$ROOT/services/ai-runtime/uv.lock" "$RESOURCES/runtime-src/"
rsync -a --exclude='__pycache__/' --exclude='*.pyc' \
  "$ROOT/services/ai-runtime/src/" "$RESOURCES/runtime-src/src/"
ditto "$ROOT/prompts" "$RESOURCES/prompts"
cp "$ROOT/scripts/download_models.sh" "$RESOURCES/scripts/download_models.sh"
chmod 755 "$RESOURCES/scripts/download_models.sh"
cp "$ROOT/docs/distribution-beta.txt" "$STAGE/README.txt"
cp "$ROOT/third_party/licenses/uv/LICENSE-MIT" "$STAGE/LICENSE-uv-MIT.txt"
cp "$ROOT/third_party/licenses/uv/LICENSE-APACHE" "$STAGE/LICENSE-uv-Apache-2.0.txt"

# Adding the packaged bootstrap files invalidates the dev app's existing ad-hoc signature.
codesign --force --deep --sign - --timestamp=none "$APP"

ZIP="$DIST/AITeleprompter-beta-apple-silicon.zip"
rm -f "$ZIP"
ditto -c -k --sequesterRsrc --keepParent "$STAGE" "$ZIP"
echo "Built $ZIP"
