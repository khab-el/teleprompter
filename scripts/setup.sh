#!/usr/bin/env bash
# Development setup: Python runtime environment + Swift build check.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

command -v uv >/dev/null || { echo "uv is required: https://docs.astral.sh/uv/" >&2; exit 1; }
echo "==> Python runtime (uv, Python 3.12, all extras)"
(cd "$ROOT/services/ai-runtime" && uv sync --all-extras)

echo "==> Swift package (Command Line Tools are sufficient)"
(cd "$ROOT/apps/macos" && make build)

echo "Next: scripts/download_models.sh   # ~5 GB, local models only"
