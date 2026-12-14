#!/usr/bin/env bash
# Runs the Phase 0 benchmarks. Reports go to benchmarks/reports/.
#   scripts/benchmark.sh asr|asr-soak|llm|suggestions|ipc|all
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WHAT="${1:-all}"
RUN=(uv run -q --project "$ROOT/services/ai-runtime")
DATE="$(date +%Y-%m-%d)"

asr() {
  python3 "$ROOT/benchmarks/asr/generate_audio.py"
  "${RUN[@]}" --extra asr python "$ROOT/benchmarks/asr/run_asr_benchmark.py"
}
asr_soak() {
  "${RUN[@]}" --extra asr python "$ROOT/benchmarks/asr/run_asr_benchmark.py" --soak-minutes 60 --models parakeet-tdt-0.6b-v2
}
llm() {
  "${RUN[@]}" --extra llm python "$ROOT/benchmarks/llm/run_llm_benchmark.py"
}
suggestions() {
  "${RUN[@]}" --extra llm python "$ROOT/benchmarks/llm/run_suggestion_pipeline.py"
}
ipc() {
  (cd "$ROOT/apps/macos" && make build >/dev/null)
  local bin="$ROOT/apps/macos/.build/debug/ipc-spike"
  (cd "$ROOT/apps/macos" && caffeinate -i "$bin" --seconds 1800 --report "$ROOT/benchmarks/reports/ipc-30min-$DATE.json")
  (cd "$ROOT/apps/macos" && "$bin" --seconds 60 --kill-after 20 --report "$ROOT/benchmarks/reports/ipc-crash-$DATE.json")
  (cd "$ROOT/apps/macos" && "$bin" --seconds 120 --asr \
     --wav-dir "$ROOT/benchmarks/audio/generated/english/Rishi-200" --report "$ROOT/benchmarks/reports/ipc-asr-$DATE.json")
}

case "$WHAT" in
  asr) asr ;;
  asr-soak) asr_soak ;;
  llm) llm ;;
  suggestions) suggestions ;;
  ipc) ipc ;;
  all) asr; asr_soak; llm; ipc ;;
  *) echo "usage: $0 asr|asr-soak|llm|suggestions|ipc|all" >&2; exit 2 ;;
esac
