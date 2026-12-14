#!/usr/bin/env bash
# Downloads local models used by the AI runtime and the Phase 0 benchmarks.
# Models are stored outside the repository; nothing here is uploaded anywhere.
#
# Usage:
#   scripts/download_models.sh [asr|llm|all]
#
# Environment:
#   TELEPROMPTER_MODELS_DIR  target directory
#                            (default: ~/Library/Application Support/AITeleprompter/models)
set -euo pipefail

MODELS_DIR="${TELEPROMPTER_MODELS_DIR:-$HOME/Library/Application Support/AITeleprompter/models}"
WHAT="${1:-all}"
PYTHON_BIN="${TELEPROMPTER_PYTHON:-python3}"
SHERPA_BASE="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

ASR_ARCHIVES=(
  # English
  sherpa-onnx-streaming-zipformer-en-2023-06-26
  sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8
  sherpa-onnx-moonshine-base-en-quantized-2026-02-27
  # Multilingual (EN + RU)
  sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8
  sherpa-onnx-nemo-transducer-punct-giga-am-v4-ru-en-2026-11-28
  # Russian
  sherpa-onnx-nemo-transducer-punct-giga-am-v3-russian-2025-12-16
  sherpa-onnx-streaming-zipformer-small-ru-vosk-2025-08-16
)

LLM_REPOS=(
  mlx-community/Qwen3-4B-4bit
  mlx-community/Qwen3-1.7B-4bit
  mlx-community/Qwen3-4B-Instruct-2507-4bit
)

mkdir -p "$MODELS_DIR/asr" "$MODELS_DIR/vad" "$MODELS_DIR/llm"

# Resumable download with retries; partial files are continued on rerun.
fetch() {
  local url="$1" out="$2"
  local attempt
  for attempt in 1 2 3 4 5 6; do
    if curl -fL --retry 5 --retry-all-errors --retry-delay 5 -sS -C - -o "$out" "$url"; then
      return 0
    fi
    echo "   retry $attempt for $url" >&2
    sleep $((attempt * 5))
  done
  return 1
}

download_asr() {
  if [[ ! -f "$MODELS_DIR/vad/silero_vad.onnx" ]]; then
    echo "==> silero_vad.onnx"
    fetch "$SHERPA_BASE/silero_vad.onnx" "$MODELS_DIR/vad/silero_vad.onnx.part"
    mv "$MODELS_DIR/vad/silero_vad.onnx.part" "$MODELS_DIR/vad/silero_vad.onnx"
  fi
  for name in "${ASR_ARCHIVES[@]}"; do
    if [[ -d "$MODELS_DIR/asr/$name" ]]; then
      echo "==> $name (already present)"
      continue
    fi
    echo "==> $name"
    fetch "$SHERPA_BASE/$name.tar.bz2" "$MODELS_DIR/asr/$name.tar.bz2"
    mkdir -p "$MODELS_DIR/asr.tmp.$$"
    tar -xjf "$MODELS_DIR/asr/$name.tar.bz2" -C "$MODELS_DIR/asr.tmp.$$"
    mv "$MODELS_DIR/asr.tmp.$$/$name" "$MODELS_DIR/asr/$name"
    rm -rf "$MODELS_DIR/asr.tmp.$$" "$MODELS_DIR/asr/$name.tar.bz2"
  done
}

# Hugging Face files are fetched via plain `resolve/` URLs pinned to a revision,
# which avoids the rate-limited tree-listing API used by `hf download`.
download_llm() {
  for repo in "${LLM_REPOS[@]}"; do
    local target="$MODELS_DIR/llm/${repo#*/}"
    if [[ -f "$target/.complete" ]]; then
      echo "==> $repo (already present)"
      continue
    fi
    echo "==> $repo -> $target"
    mkdir -p "$target"
    local listing sha
    listing="$(curl -fsSL --retry 5 --retry-all-errors "https://huggingface.co/api/models/$repo")"
    sha="$("$PYTHON_BIN" -c 'import json,sys; print(json.load(sys.stdin)["sha"])' <<<"$listing")"
    "$PYTHON_BIN" -c 'import json,sys; [print(s["rfilename"]) for s in json.load(sys.stdin)["siblings"]]' <<<"$listing" |
      while read -r file; do
        [[ "$file" == "README.md" || "$file" == ".gitattributes" ]] && continue
        [[ -f "$target/$file" ]] && continue
        fetch "https://huggingface.co/$repo/resolve/$sha/$file" "$target/$file.part"
        mv "$target/$file.part" "$target/$file"
      done
    echo "$sha" > "$target/.complete"
  done
}

case "$WHAT" in
  asr) download_asr ;;
  llm) download_llm ;;
  all) download_asr; download_llm ;;
  app)
    ASR_ARCHIVES=(
      sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8
      sherpa-onnx-nemo-transducer-punct-giga-am-v3-russian-2025-12-16
    )
    LLM_REPOS=(mlx-community/Qwen3-4B-4bit)
    download_asr
    download_llm
    ;;
  *) echo "usage: $0 [asr|llm|all|app]" >&2; exit 2 ;;
esac

echo "Models are in: $MODELS_DIR"
